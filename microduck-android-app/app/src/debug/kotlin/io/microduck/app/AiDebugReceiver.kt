package io.microduck.app

import android.annotation.SuppressLint
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.Manifest
import android.location.LocationManager
import android.net.ConnectivityManager
import android.net.wifi.WifiInfo
import android.net.wifi.WifiManager
import android.os.Build
import android.util.Log
import com.google.gson.Gson
import com.google.gson.JsonNull
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import com.google.gson.JsonPrimitive
import io.microduck.app.ble.AndroidBleGattLink
import io.microduck.app.ble.BlePairingStore
import io.microduck.app.ble.DuckBleService
import io.microduck.app.core.AiDebugPolicy
import io.microduck.app.core.AiWriteGovernance
import io.microduck.app.core.BleForegroundPolicy
import io.microduck.app.core.BleTransport
import io.microduck.app.core.ConnectTarget
import io.microduck.app.core.SerialGattLink
import io.microduck.app.core.Wire
import java.util.Collections
import java.util.concurrent.CountDownLatch
import java.util.concurrent.FutureTask
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference

/**
 * **debug-only 的 AI 可控调试通道**（本文件只在 `app/src/debug/` 编译，release 包无此组件）。
 *
 * 目的：2026-11-14 真机排障时抓到的真问题 —— App 里没有任何 `Log.*`，点 BLE 连接失败后
 * 真实 `IOException` 被 `RobotSession` 吞掉、再被 `SessionHolder` 换成通用文案，UI 和
 * logcat 都看不到是 GATT 超时还是 status 133，AI 只能靠 uiautomator 猜。
 * 这里补一条「AI 用 adb 发指令 → App 结构化回 JSON」的只读/受限通道，
 * 让下一次真机联调可以直接机器读状态、扫设备、发起连接、读失败原因，而不用人工看图。
 *
 * ── 契约（PC 侧 `tools/ai_debug_bridge.py` 是唯一配套发送方）──
 *   发送：`adb shell am broadcast -f 32 -n io.microduck.app/.AiDebugReceiver \
 *            --es rid <12hex> --es cmd status|scan|connect|mock|rpc|disconnect|help \
 *            [--es arg <MAC>] [--es method <只读方法>] [--es params_json <JSON 对象>]`
 *   接收：`adb logcat -s MicroDuckAiDebug` 里一条**单行 JSON**，含 `v/rid/cmd/ok/ts_ms/build`。
 *   `rid` 必须回填，PC 侧靠它把结果和指令对上；长命令（connect）会先回 `phase=accepted`，
 *   再回 `phase=result`（或超时回 `phase=timeout`，让调用方轮询 `status`）。
 *
 * ── 边界（写死，别扩权）──
 *  · 不建 socket / 不监听端口 / 不申请新权限；唯一出口是 Logcat。
 *  · `rpc` 只发 `AiDebugPolicy.READ_ONLY_METHODS`，一切写类/运动类方法拒绝。
 *  · **不启动前台服务**：Google FGS 平台文档规定 API31+ 后台起 FGS 会抛
 *    `ForegroundServiceStartNotAllowedException`，Receiver 没有可见 Activity ⇒ 不具备前置。
 *    需要后台保活请走设置页的 BLE 面板（那里在 Activity 可见回调里 `DuckBleService.start`）。
 *  · 所有返回值都是 `COLLECTED_ONLY_NOT_PASS` 级观测，**不产出 PASS/验收结论**。
 *
 * 一手依据见 `core/AiDebugPolicy.kt` 类注释（Android 8 显式广播、stopped package flag、
 * goAsync 10 s 预算、`android:exported` 与 manifest receiver 的关系）。
 */
class AiDebugReceiver : BroadcastReceiver() {

    private val gson = Gson()
    private val macRe = Regex("^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
    @Volatile private var appCtx: Context? = null

    private data class Command(
        val rid: String,
        val cmd: String?,
        val arg: String?,
        val method: String?,
        val paramsJson: String?,
        val action: String?,
        val evidenceJson: String?,
    )

    /**
     * human override：会话级急停闸门。只在 debug 进程内存里，默认 false。
     * 唯一写入点是 arm_estop / disarm_estop 两个命令；write 命令无论如何不能改它。
     */
    @Volatile
    private var estopArmed = false

    /** 每租约写请求计数（含被拒），实现 OWASP rate limiting。 */
    private val leaseWrites = java.util.concurrent.ConcurrentHashMap<String, Int>()

    override fun onReceive(context: Context, intent: Intent) {
        // Intent 不在线程间共享：把所有 extras 一次读出来再交给后台线程。
        val c = Command(
            rid = intent.getStringExtra(AiDebugPolicy.EXTRA_RID) ?: "missing-rid",
            cmd = intent.getStringExtra(AiDebugPolicy.EXTRA_CMD),
            arg = intent.getStringExtra(AiDebugPolicy.EXTRA_ARG),
            method = intent.getStringExtra(AiDebugPolicy.EXTRA_METHOD),
            paramsJson = intent.getStringExtra(AiDebugPolicy.EXTRA_PARAMS_JSON),
            action = intent.action,
            evidenceJson = intent.getStringExtra(AiDebugPolicy.EXTRA_EVIDENCE_JSON),
        )
        appCtx = context.applicationContext
        val pending = goAsync()
        Thread({
            try {
                dispatch(context.applicationContext, c)
            } catch (t: Throwable) {
                val o = base(c)
                o.fail("RECEIVER_EXCEPTION: ${t.javaClass.simpleName}: ${clip(t.message, 200)}")
                emit(o)
            } finally {
                // goAsync 的硬契约：无论成功/异常/超时都必须 finish，否则广播 ANR。
                pending.finish()
            }
        }, "microduck-ai-debug").start()
    }

    private fun dispatch(ctx: Context, c: Command) {
        val o = base(c)
        when {
            c.action != null && c.action != AiDebugPolicy.ACTION -> {
                o.fail("ACTION_NOT_ALLOWED", "只接受空 action 或 ${AiDebugPolicy.ACTION} 的显式广播")
                emit(o); return
            }
            !AiDebugPolicy.isCommandAllowed(c.cmd) -> {
                o.fail("CMD_NOT_ALLOWED", "cmd 必须在白名单 ${AiDebugPolicy.COMMANDS}")
                emit(o); return
            }
        }
        when (c.cmd) {
            "help" -> doHelp(o)
            "status" -> doStatus(o)
            "scan" -> doScan(ctx, o, c.arg)
            "connect" -> doConnect(ctx, c, c.arg)
            "mock" -> doMock(c)
            "rpc" -> doRpc(c, c.method, c.paramsJson)
            "disconnect" -> doDisconnect(o)
            "monitor" -> doMonitor(o)
            "gatttrace" -> doGattTrace(o)
            "rootcause" -> doRootCause(o)
            "wifidiag" -> doWifiDiag(ctx, o)
            "snapshot" -> doSnapshot(ctx, c)
            "ui" -> doUiDump(o)
            "page" -> doPage(o, c.arg)
            "tap" -> doTap(o, c.arg)
            "scroll" -> doScroll(o, c.arg)
            "arm_estop" -> doEstop(o, true)
            "disarm_estop" -> doEstop(o, false)
            "write" -> doWrite(c)
            else -> { o.fail("UNREACHABLE_BRANCH"); emit(o) }
        }
    }

    // ---------------------------------------------------------------- 命令实现

    private fun doHelp(o: JsonObject) {
        o.add("commands", gson.toJsonTree(AiDebugPolicy.COMMANDS.toList()))
        o.add("read_only_methods", gson.toJsonTree(AiDebugPolicy.READ_ONLY_METHODS.toList()))
        o.add("forbidden_methods", gson.toJsonTree(AiDebugPolicy.FORBIDDEN_METHODS.toList()))
        o.addProperty("component", AiDebugPolicy.COMPONENT)
        o.addProperty("tag", AiDebugPolicy.TAG)
        o.addProperty("usage", "adb shell am broadcast -n ${AiDebugPolicy.COMPONENT} " +
            "--es rid <id> --es cmd <cmd> [--es arg <MAC|窗口ms>] [--es method <method>] " +
            "[--es params_json <JSON>]")
        o.addProperty("scan_window_tip", "scan 可传 --es arg <ms>（≤${AiDebugPolicy.SCAN_WINDOW_MAX_MS}）加长抓间歇广播")
        o.addProperty("note", "release 不含本组件；本通道只回观测值，不写 PASS；App 前台时广播最稳")
        o.addProperty(
            "ui_usage",
            "cmd=ui 读当前页；cmd=page --es arg 健康；cmd=tap --es arg <clicks 名>；cmd=scroll --es arg down|up。不用截图。",
        )
        emit(o)
    }

    /** UI 观测/操控：结果来自 AiUiBridge，恒 COLLECTED，不写 PASS。 */
    private fun doUiDump(o: JsonObject) = emitUi(o, AiUiBridge.snapshot())
    private fun doPage(o: JsonObject, arg: String?) = emitUiAfterSettle(o, AiUiBridge.page(arg))
    private fun doTap(o: JsonObject, arg: String?) = emitUiAfterSettle(o, AiUiBridge.tap(arg))
    private fun doScroll(o: JsonObject, arg: String?) = emitUiAfterSettle(o, AiUiBridge.scroll(arg))

    private fun emitUi(o: JsonObject, result: AiUiBridge.Result) {
        result.fields.forEach { (k, v) -> o.putNullable(k, v) }
        if (!result.ok) o.fail(result.reason ?: "UI_FAILED", result.next)
        emit(o)
    }

    /** 切页/点击/滚动后等一帧再 dump，避免读到切换前的旧控件。 */
    private fun emitUiAfterSettle(o: JsonObject, action: AiUiBridge.Result) {
        if (!action.ok) {
            emitUi(o, action)
            return
        }
        Thread.sleep(280)
        val snap = AiUiBridge.snapshot()
        val merged = snap.fields + action.fields.filterKeys { it in setOf("requested_page", "tapped", "click_handled", "scrolled") }
        emitUi(o, snap.copy(fields = merged, ok = snap.ok, reason = snap.reason, next = snap.next))
    }

    /**
     * 状态快照。特意把**板端自报 API_VERSION** 和 App 声明值并排放出来：
     * 2026-11-14 真机 PC 侧单次 read 稳定拿到 `0x25`=37，而 App `Wire.API_VERSION=40`，
     * 这个 skew 以前完全不可见（读到的值被丢掉）。`api_version_skew=true` 是观测事实，
     * 不是失败判决 —— 上游 `duck-ipc-proto` 明写版本差异「logged and served」。
     */
    private fun doStatus(o: JsonObject) {
        val s = SessionHolder.session
        val sess = JsonObject()
        sess.addProperty("state", SessionHolder.sessionState())
        sess.addProperty("kind", SessionHolder.kind)
        sess.addProperty("note", clip(SessionHolder.note, 240))
        sess.addProperty("mode", SessionHolder.mode.name)
        sess.addProperty("link_status", clip(SessionHolder.linkStatus, 240))
        sess.addProperty("link_level", SessionHolder.linkLevel)
        sess.addProperty("connect_error", clip(SessionHolder.connectError, 200))
        sess.addProperty("last_connect_error", clip(s?.lastConnectError, 240))
        sess.putNullable("peer_api_version", SessionHolder.peerApiVersion)
        sess.addProperty("app_api_version", Wire.API_VERSION)
        sess.addProperty("api_version_skew",
            SessionHolder.peerApiVersion?.let { it != Wire.API_VERSION } ?: false)
        sess.putNullable("remote_session_active", SessionHolder.remoteSessionActive)
        sess.addProperty("model_api_text", clip(SessionHolder.modelApiText, 60))
        sess.addProperty("state_frame_count", SessionHolder.stateFrameCount)
        sess.addProperty("state_hz", (SessionHolder.stateHz * 100).toLong() / 100.0)
        sess.addProperty("state_age_ms", SessionHolder.stateAgeMs())
        sess.addProperty("battery_text", clip(SessionHolder.batteryText, 60))
        sess.addProperty("heartbeat_running", SessionHolder.heartbeatRunning)
        sess.addProperty("sent_count", SessionHolder.sentCount.get())
        sess.addProperty("ui_tick_count", SessionHolder.uiTickCount.get())
        sess.addProperty("last_state", clip(SessionHolder.lastState?.toString(), 400))
        o.add("session", sess)
        o.addProperty("ble_service_uuid", Wire.BLE_SERVICE_UUID)
        o.addProperty("ble_rpc_uuid", Wire.BLE_RPC_UUID)
        o.addProperty("next", "status 只回报观测值；判 PASS 走既有 board_acceptance 证据链")
        emit(o)
    }

    /**
     * 只读硬件监控报告。与 MainActivity 健康页调的是**同一个** `SessionHolder.monitorReport()`
     * ⇒ AI 读到的 verdict / 部位严重度与 UI 完全一致，不会出现「两条链各自算」的漂移。
     * 明确不输出 PASS：`MonitorVerdict` 只有 NO_DATA/DEMO_ONLY/NOMINAL/WARNING/CRITICAL。
     */
    private fun doMonitor(o: JsonObject) {
        val r = SessionHolder.monitorReport()
        o.add("monitor", r.toJson())
        o.add("summary_lines", gson.toJsonTree(r.summaryLines()))
        o.addProperty("flagged_parts", r.flaggedParts().joinToString(",") { it.name })
        o.addProperty("next", "monitor 只回报观测值；MOCK 源 verdict=DEMO_ONLY，不得当真机告警")
        emit(o)
    }

    /**
     * GATT 环形轨迹（只读）。直读当前持有 link 的 diagnostics()，无需发 RPC、不改状态。
     * 定位「连不上/掉线」：看 lastConnectFailure（TIMEOUT/STATUS=n/NO_CHAR）与 RELEASE/STRAY 时间线。
     */
    private fun doGattTrace(o: JsonObject) {
        val diag = io.microduck.app.ble.DuckBleService.heldLinkDiagnostics()
        if (diag.isEmpty()) {
            o.addProperty("gatt_trace", "")
            o.addProperty("note", "当前无持有中的 GATT link；先跑 connect，或链路已 close")
        } else {
            o.addProperty("gatt_trace", clip(diag, AiDebugPolicy.MAX_RESULT_CHARS - 400))
        }
        o.addProperty("session_state", SessionHolder.sessionState())
        o.addProperty("link_status", clip(SessionHolder.linkStatus, 200))
        o.addProperty("next", "轨迹是观测时间线，不产出 PASS；判据仍走 board_acceptance 链")
        emit(o)
    }

    /**
     * 连接失败聚合诊断（只读）：把会话态、lastConnectError、GATT 轨迹、板端可读日志入口
     * 一次摆齐。AI 不用再横跳多条命令猜「是 GATT 超时、握手失败、还是权限」。
     */
    private fun doRootCause(o: JsonObject) {
        val s = SessionHolder.session
        o.addProperty("session_state", SessionHolder.sessionState())
        o.addProperty("transport_kind", SessionHolder.kind)
        o.addProperty("note", clip(SessionHolder.note, 240))
        o.addProperty("link_status", clip(SessionHolder.linkStatus, 240))
        o.addProperty("connect_error", clip(SessionHolder.connectError, 200))
        o.addProperty("last_connect_error", clip(s?.lastConnectError, 240))
        o.putNullable("peer_api_version", SessionHolder.peerApiVersion)
        o.addProperty("app_api_version", Wire.API_VERSION)
        o.addProperty("gatt_trace", clip(
            io.microduck.app.ble.DuckBleService.heldLinkDiagnostics(),
            AiDebugPolicy.MAX_RESULT_CHARS - 700))
        // unit 是 systemd 单元名（上游真实存在 btd.service / robotd.service），但一手
        // LogsParams{unit,lines,boot} 只约束**键名**（deny_unknown_fields），没有「unit 固定
        // 白名单」这种约束 —— 旧提示是臆造的，会误导 AI 以为只能传那两个值。如实给出可用 unit
        // 来源（system.services 回报的真实单元名），不编造限制。
        o.addProperty("board_logs_hint",
            "板侧连接/握手日志：rpc --method system.logs --params_json {\"unit\":\"btd.service\",\"lines\":80}" +
            "（只读；需先连真板。unit 填 system.services 回报的真实 systemd 单元名，无白名单）")
        o.addProperty("verdict", when {
            SessionHolder.sessionState() == "READY" -> "LINK_READY"
            SessionHolder.connectError.isNotEmpty() -> "CONNECT_ERROR_OBSERVED"
            s?.lastConnectError?.isNotEmpty() == true -> "LAST_ERROR_OBSERVED"
            SessionHolder.sessionState() == "NONE" -> "NO_SESSION"
            else -> "INCONCLUSIVE_OBSERVED"
        })
        o.addProperty("next", "rootcause 只汇聚观测值；真机 PASS 走 board_acceptance 证据链")
        emit(o)
    }

    /**
     * 本机 Wi-Fi SSID/定位/权限诊断（只读）。复刻设置页 loadPhoneSsid 的两条读取路径，
     * 但 AI 可直接调用、不依赖 UI 坐标。定位「取手机网络读不到」：
     * Android 10+ getConnectionInfo 需 FINE_LOCATION；Android 9+ 还需定位开关打开。
     */
    @SuppressLint("MissingPermission")
    private fun doWifiDiag(ctx: Context, o: JsonObject) {
        val fine = Manifest.permission.ACCESS_FINE_LOCATION
        val coarse = Manifest.permission.ACCESS_COARSE_LOCATION
        val fineGranted = ctx.checkSelfPermission(fine) == PackageManager.PERMISSION_GRANTED
        val coarseGranted = ctx.checkSelfPermission(coarse) == PackageManager.PERMISSION_GRANTED
        val locMgr = ctx.getSystemService(Context.LOCATION_SERVICE) as? LocationManager
        // isLocationEnabled 是 API 28+；低版本该字段未知（不影响 SSID 读取本身，如实回 null）。
        val locEnabled = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            try { locMgr?.isLocationEnabled } catch (_: Throwable) { null }
        } else null

        // 🔴 2026-12-03 真机：Android 16 / targetSdk 35、FINE 已授权 + 定位开，
        // 系统层 `dumpsys wifi` 明写 SSID "chinags_5G"，但 App 两路 API 均回 "<unknown ssid>"。
        // 这是占位符（WifiManager.UNKNOWN_SSID），**不是有效 SSID**：旧版只判 isNullOrBlank，
        // 把它当真实值输出 verdict=SSID_OBSERVED，是假绿。必须三路独立观测 + 占位符单独判。
        fun norm(s: String?): String? {
            val v = s?.trim()?.trim('"')?.takeIf { it.isNotEmpty() } ?: return null
            return if (v.equals(WifiManager.UNKNOWN_SSID, ignoreCase = true) ||
                       v == "<unknown ssid>" || v == "\"\"") null else v
        }
        val wifiMgr = ctx.getSystemService(WifiManager::class.java)
        // 路 1：API31+ 官方 ConnectivityManager.transportInfo（与设置页 readConnectedSsid 同源）。
        val s1raw = try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                val cm = ctx.getSystemService(ConnectivityManager::class.java)
                val t = cm?.activeNetwork?.let { cm.getNetworkCapabilities(it)?.transportInfo }
                (t as? WifiInfo)?.ssid
            } else null
        } catch (_: Throwable) { null }
        // 路 2：deprecated WifiManager.connectionInfo（设置页回退路径）。
        val s2raw = try {
            @Suppress("DEPRECATION")
            wifiMgr?.connectionInfo?.ssid
        } catch (_: SecurityException) { null }
        catch (_: Throwable) { null }
        // 路 3（交叉验证）：当前连接 BSSID → getScanResults() 中同 BSSID 的 SSID。
        // 只读扫描缓存、不主动 startScan；系统层 SSID 与 App 层脱敏互相矛盾时，
        // 本路能给出「同 BSSID 是否有可读名字」的独立观测，仍读不到就如实 null。
        val bssid = try {
            @Suppress("DEPRECATION")
            wifiMgr?.connectionInfo?.bssid?.trim()?.ifEmpty { null }
        } catch (_: Throwable) { null }
        val s3raw = try {
            @Suppress("DEPRECATION")
            if (bssid == null) null
            else wifiMgr?.scanResults?.firstOrNull { it.BSSID == bssid }?.SSID
        } catch (_: SecurityException) { null }
        catch (_: Throwable) { null }
        val s1 = norm(s1raw); val s2 = norm(s2raw); val s3 = norm(s3raw)
        val ssid = s1 ?: s2 ?: s3
        val allMasked = s1 == null && s2 == null && s3 == null &&
            (s1raw != null || s2raw != null || s3raw != null)
        o.addProperty("fine_location_granted", fineGranted)
        o.addProperty("coarse_location_granted", coarseGranted)
        o.putNullable("location_service_enabled", locEnabled)
        // 三路原始值原样回传（不清洗），便于区分「占位符」与「真没读到」。
        o.putNullable("path_transport_info_raw", s1raw)
        o.putNullable("path_wifi_manager_raw", s2raw)
        o.putNullable("path_scan_bssid_raw", s3raw)
        o.putNullable("connected_bssid", bssid)
        o.putNullable("connected_ssid", ssid)
        o.addProperty("verdict", when {
            ssid != null -> "SSID_OBSERVED"
            !fineGranted && !coarseGranted -> "PERMISSION_MISSING"
            locEnabled == false -> "LOCATION_OFF"
            allMasked -> "SSID_MASKED_BY_SYSTEM"
            else -> "SSID_UNAVAILABLE"
        })
        o.addProperty("note", "只读本机网络名，不采集位置、不上传；SSID_MASKED_BY_SYSTEM=权限/定位齐全但 API 回占位符，属只读观测不产出 PASS")
        emit(o)
    }

    /**
     * 聚合快照（只读）：session + monitor + 网络/更新只读 RPC 结果一次拿全，减少 AI 往返。
     * 单次 goAsync 预算有限，RPC 逐条有界（各 6 s），失败逐条记录不中断整体。
     */
    private fun doSnapshot(ctx: Context, c: Command) {
        val o = base(c)
        // session 段（与 doStatus 同源字段，取子集避免超长）
        val s = SessionHolder.session
        val sess = JsonObject()
        sess.addProperty("state", SessionHolder.sessionState())
        sess.addProperty("kind", SessionHolder.kind)
        sess.addProperty("note", clip(SessionHolder.note, 160))
        sess.addProperty("last_connect_error", clip(s?.lastConnectError, 200))
        sess.putNullable("peer_api_version", SessionHolder.peerApiVersion)
        sess.addProperty("state_frame_count", SessionHolder.stateFrameCount)
        o.add("session", sess)
        // monitor 段
        val mr = SessionHolder.monitorReport()
        o.add("monitor", mr.toJson())
        // 本机 Wi-Fi 段（复用 doWifiDiag 的观测，但内联取关键字段）
        val fineGranted = ctx.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) ==
            PackageManager.PERMISSION_GRANTED
        o.addProperty("wifi_fine_granted", fineGranted)
        // 只读 RPC 段：仅板端可达时有意义；MOCK 下会拿到夹具值，明确标注来源。
        // 🔴 方法名从 AiDebugPolicy.SNAPSHOT_METHODS 单一权威派生（元素已是 Method 常量），
        // 不再手写字符串列表 —— 否则白名单改名/增删时 snapshot 会 drifting。
        // 刻意用**子集**而非 READ_ONLY_METHODS 全集：后者有 9 个，逐个 6s 有界 RPC 会撑爆
        // goAsync ~10s 预算；门禁锁 SNAPSHOT_METHODS ⊆ READ_ONLY_METHODS 保证不放宽权限。
        val rpcResults = JsonObject()
        val s2 = SessionHolder.session
        if (s2 != null) {
            for (m in AiDebugPolicy.SNAPSHOT_METHODS) {
                // 双保险：即便权威集合被改坏混入非只读方法，这里也再挡一次（判据独立于被测值）。
                if (!AiDebugPolicy.isRpcAllowed(m)) continue
                val task = FutureTask { s2.call(m, emptyMap()) }
                Thread(task, "microduck-snap-${m.replace('.', '-')}").apply { isDaemon = true }.start()
                val text = try {
                    val r = task.get(6, TimeUnit.SECONDS)
                    if (r.isSuccess) clip(r.getOrNull()?.toString(), 500) else "ERR:" + clip(r.exceptionOrNull()?.message, 120)
                } catch (_: TimeoutException) {
                    task.cancel(true); "TIMEOUT"
                } catch (t: Throwable) {
                    "EXC:" + t.javaClass.simpleName
                }
                rpcResults.addProperty(m, text)
            }
        } else {
            rpcResults.addProperty("note", "无 session；先跑 mock 或 connect")
        }
        o.add("board_rpc", rpcResults)
        o.addProperty("source", if (SessionHolder.kind.equals("MOCK", true)) "MOCK_NOT_HARDWARE" else "SESSION")
        o.addProperty("next", "聚合快照只回报观测值；任一字段都不能单独当 PASS")
        emit(o)
    }

    /**
     * 有界 BLE 扫描。沿用设置页的**无硬件 UUID 过滤 + 软件判别**（Pollen 原厂
     * `app-path-design.md` §3.3：bonded peripheral 常以空 service list 广播，硬件过滤会漏）。
     *
     * 🔴 前提逐条机械核对，任一不成立回 `PRECONDITION_FAIL` 而不是「空列表」：
     * 项目 SOP 里踩过「空卡当已烧卡」「netsh 只读缓存当主动扫描」的坑，零应答必须先问
     * 「接收方听不听得懂 / 蓝牙开没开 / 权限有没有 / 扫描器拿没拿到」，再谈设备。
     */
    @SuppressLint("MissingPermission")
    private fun doScan(ctx: Context, o: JsonObject, arg: String?) {
        // 可选：--es arg <窗口ms> 加长扫描以抓间歇广播；有界 ≤ SCAN_WINDOW_MAX_MS，不无限等。
        val windowMs = if (arg.isNullOrBlank()) AiDebugPolicy.SCAN_WINDOW_MS else {
            val parsed = arg.toLongOrNull()
            if (parsed == null || parsed <= 0 || parsed > AiDebugPolicy.SCAN_WINDOW_MAX_MS) {
                o.fail("INVALID_ARGUMENT",
                    "arg 留空用默认 ${AiDebugPolicy.SCAN_WINDOW_MS}ms，或传 1..${AiDebugPolicy.SCAN_WINDOW_MAX_MS} 的窗口毫秒")
                emit(o); return
            }
            parsed
        }
        if (!ctx.packageManager.hasSystemFeature(PackageManager.FEATURE_BLUETOOTH_LE)) {
            o.fail("PRECONDITION_FAIL: NO_BLE_FEATURE", "本机无 BLE 硬件"); emit(o); return
        }
        val mgr = ctx.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
        val adapter = mgr?.adapter
        if (adapter == null || !adapter.isEnabled) {
            o.fail("PRECONDITION_FAIL: BT_OFF", "先在系统设置打开蓝牙"); emit(o); return
        }
        val missing = BleForegroundPolicy.bleRuntimePermissions(Build.VERSION.SDK_INT)
            .filter { ctx.checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isNotEmpty()) {
            o.fail("PRECONDITION_FAIL: PERMISSION_MISSING ${missing.joinToString(",")}",
                "在系统设置授予「附近的设备」，或在设置页点「去授权」")
            emit(o); return
        }
        val scanner = adapter.bluetoothLeScanner
        if (scanner == null) {
            o.fail("PRECONDITION_FAIL: NO_SCANNER", "蓝牙已开但拿不到 bluetoothLeScanner"); emit(o); return
        }

        val found = Collections.synchronizedMap(LinkedHashMap<String, JsonObject>())
        val broadcasts = AtomicInteger(0)
        val scanError = AtomicReference<String?>(null)
        val stop = CountDownLatch(1)

        val cb = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                broadcasts.incrementAndGet()
                record(result)
            }
            override fun onBatchScanResults(results: MutableList<ScanResult>) {
                broadcasts.addAndGet(results.size)
                results.forEach { record(it) }
            }
            override fun onScanFailed(errorCode: Int) {
                scanError.set(io.microduck.app.ble.BleScanCoordinator.explain(errorCode))
                stop.countDown()
            }

            private fun record(r: ScanResult) {
                val dev = r.device
                val addr = dev.address ?: return
                val name = try { r.scanRecord?.deviceName ?: dev.name ?: "" } catch (_: Throwable) { "" }
                val uuidHit = r.scanRecord?.serviceUuids?.any {
                    it.uuid.toString().equals(Wire.BLE_SERVICE_UUID, ignoreCase = true)
                } == true
                val nameHit = name.contains("duck", ignoreCase = true)
                val bonded = try {
                    adapter.bondedDevices?.any { it.address == addr } == true
                } catch (_: Throwable) { false }
                val why = when {
                    uuidHit -> "服务 UUID"
                    nameHit -> "广播名"
                    bonded -> "已绑定"
                    else -> "附近设备"
                }
                val item = JsonObject()
                item.addProperty("name", clip(name, 60))
                item.addProperty("address", addr)
                item.addProperty("rssi", r.rssi)
                item.addProperty("matched_by", why)
                found[addr] = item
            }
        }

        try {
            io.microduck.app.ble.BleScanCoordinator.begin(adapter, cb)
            scanner.startScan(null,
                ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), cb)
        } catch (t: Throwable) {
            // begin 已登记本 callback；start 抛异常必须归还闸位，否则残留 current
            // 会卡住设置页下一次扫描（进程唯一闸），这是「连不上」的一类隐性根因。
            io.microduck.app.ble.BleScanCoordinator.end(cb)
            o.fail("SCAN_START_FAILED: ${t.javaClass.simpleName}: ${clip(t.message, 160)}")
            emit(o); return
        }
        stop.await(windowMs, TimeUnit.MILLISECONDS)
        io.microduck.app.ble.BleScanCoordinator.end(cb)

        val snapshot = synchronized(found) { found.values.toList() }
        val candidates = snapshot.count { it.get("matched_by")?.asString != "附近设备" }
        o.addProperty("window_ms", windowMs)
        o.addProperty("broadcasts", broadcasts.get())
        o.addProperty("devices_seen", snapshot.size)
        o.addProperty("candidates", candidates)
        o.addProperty("scan_error", scanError.get() ?: "")
        o.add("devices", gson.toJsonTree(snapshot))
        // 🔴 扫描命中 ≠ 连接成功 ≠ 握手成功；verdict 绝不出现 PASS。
        o.addProperty("verdict", when {
            scanError.get() != null -> "SCAN_FAILED"
            broadcasts.get() == 0 -> "INCONCLUSIVE_NO_ADVERTISEMENTS"
            snapshot.isEmpty() -> "INCONCLUSIVE_NO_DEVICES_WITH_ADDRESS"
            candidates == 0 -> "NO_CANDIDATE_OBSERVED"
            else -> "CANDIDATES_OBSERVED"
        })
        o.addProperty("next", "命中后用 connect --es arg <MAC> 发起连接；扫描结果不作验收结论")
        emit(o)
    }

    /**
     * 按 MAC 连真板。与设置页 [io.microduck.app.ble.BleConnectPanel.connect] 走**同一条**
     * `SerialGattLink → BleTransport → SessionHolder.connectWith → RobotSession` 链，
     * 不另写一份握手，避免「AI 通道连得上、UI 连不上」的假绿。
     *
     * ⚠️ 刻意不 `DuckBleService.start(...)`（Receiver 没有可见 Activity，见类注释）；
     *    只 `attach(link)` 保住强引用，避免调试期间 GATT 被 GC。
     */
    @SuppressLint("MissingPermission")
    private fun doConnect(ctx: Context, c: Command, address: String?) {
        val addr = address?.trim()
        val first = base(c)
        if (addr == null || !macRe.matches(addr)) {
            first.fail("INVALID_ARGUMENT", "arg 必须是 MAC（如 CC:C8:37:E3:7C:90）；先跑 scan 取地址")
            emit(first); return
        }
        val missing = BleForegroundPolicy.bleRuntimePermissions(Build.VERSION.SDK_INT)
            .filter { ctx.checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isNotEmpty()) {
            first.fail("PRECONDITION_FAIL: PERMISSION_MISSING ${missing.joinToString(",")}")
            emit(first); return
        }
        val adapter = (ctx.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)?.adapter
        if (adapter == null || !adapter.isEnabled) {
            first.fail("PRECONDITION_FAIL: BT_OFF", "先打开蓝牙再 connect"); emit(first); return
        }
        val device = try {
            adapter.getRemoteDevice(addr)
        } catch (t: Throwable) {
            first.fail("GET_REMOTE_DEVICE_FAILED: ${clip(t.message, 160)}"); emit(first); return
        }
        val pairing = try {
            BlePairingStore.findByAdvertisementName(ctx, device.name.orEmpty())
        } catch (_: Exception) {
            first.fail("PRECONDITION_FAIL: BLE_PAIRING_NAME_AMBIGUOUS")
            emit(first); return
        } ?: run {
            first.fail("PRECONDITION_FAIL: BLE_PAIRING_REQUIRED")
            emit(first); return
        }

        val raw = AndroidBleGattLink(ctx, device, AiDebugPolicy.CONNECT_GATT_TIMEOUT_MS)
        val link = SerialGattLink(raw)
        DuckBleService.attach(link)
        val transport = try {
            BleTransport(link, pairing.psk, expectedSerial = pairing.serial, requestTimeoutMs = 4_000)
        } finally {
            pairing.psk.fill(0)
        }

        first.addProperty(AiDebugPolicy.Field.PHASE, "accepted")
        first.addProperty("address", addr)
        first.addProperty("next", "等 phase=result；超时会回 phase=timeout，可跑 status 轮询。本通道不启动前台服务")
        emit(first)

        val done = CountDownLatch(1)
        SessionHolder.connectWith(transport, ConnectTarget.Ble(pairing.serial)) { ok ->
            val late = base(c)
            late.addProperty(AiDebugPolicy.Field.PHASE, "result")
            late.addProperty(AiDebugPolicy.Field.OK, ok)
            late.addProperty("address", addr)
            late.addProperty("session_state", SessionHolder.sessionState())
            late.addProperty("note", clip(SessionHolder.note, 240))
            late.addProperty("last_connect_error", clip(SessionHolder.session?.lastConnectError, 240))
            late.putNullable("peer_api_version", SessionHolder.peerApiVersion)
            late.addProperty("api_version_skew",
                SessionHolder.peerApiVersion?.let { it != Wire.API_VERSION } ?: false)
            if (!ok) {
                DuckBleService.detach(link)
                try { link.close() } catch (_: Throwable) { }
            }
            emit(late)
            done.countDown()
        }
        if (!done.await(AiDebugPolicy.CONNECT_WAIT_MS, TimeUnit.MILLISECONDS)) {
            val t = base(c)
            t.addProperty(AiDebugPolicy.Field.PHASE, "timeout")
            t.addProperty(AiDebugPolicy.Field.OK, false)
            t.addProperty(AiDebugPolicy.Field.REASON, "ASYNC_PENDING")
            t.addProperty(AiDebugPolicy.Field.NEXT,
                "跑 status 轮询；回调若晚到会另发一条 phase=result（rid 相同）")
            emit(t)
        }
    }

    /** 一键接 Mock 夹具，让 AI 在没有真板时也能检查会话层是否活着。Mock 绝不冒充实机。 */
    private fun doMock(c: Command) {
        val o = base(c)
        val done = CountDownLatch(1)
        val result = AtomicReference<Boolean?>(null)
        SessionHolder.connect("mock") { ok -> result.set(ok); done.countDown() }
        if (!done.await(AiDebugPolicy.MOCK_WAIT_MS, TimeUnit.MILLISECONDS)) {
            o.fail("MOCK_TIMEOUT"); emit(o); return
        }
        o.addProperty(AiDebugPolicy.Field.OK, result.get() == true)
        o.addProperty("session_state", SessionHolder.sessionState())
        o.addProperty("note", clip(SessionHolder.note, 160))
        o.addProperty("warning", "Mock 夹具不是实机读数，不能充当任何验收结论")
        emit(o)
    }

    /**
     * human override 开关：唯一能置 estopArmed 的入口。
     * 无参、不读 evidence、不驱动机器人；human 在场时显式 arm，离开时 disarm。
     */
    private fun doEstop(o: JsonObject, arm: Boolean) {
        estopArmed = arm
        if (!arm) leaseWrites.clear()
        o.addProperty(AiDebugPolicy.Field.ESTOP_ARMED, estopArmed)
        o.addProperty("warning", if (arm)
            "仅表示有人在旁且急停可达；不构成任何写操作放行，写仍须过客观证据门禁"
        else "已撤下 human override；所有写类命令将被拒绝")
        emit(o)
    }

    /**
     * 受治理层控制的写 RPC。
     *
     * 🔑 complete mediation：`sessionReady` 与 `estopArmed` **不采信** evidence JSON 的同名字段，
     * 由本 Receiver 用真实 SessionHolder / 内存开关强制覆盖 —— AI 无法通过伪造证据自授权。
     * 其余客观证据（five_pass / zero_recalibrated / feedback_fresh / board_reachable）
     * 来自 PC 侧独立判据报告，Receiver 只校验结构与时效，最终由治理层判定。
     */
    private fun doWrite(c: Command) {
        val o = base(c)
        val ev = parseEvidence(c.evidenceJson)
        if (ev == null) {
            o.fail("EVIDENCE_JSON_INVALID",
                "evidence_json 必须是含 lease_id/lease_issued_ms 等字段的 JSON 对象")
            emit(o); return
        }
        val session = SessionHolder.session
        val sessionReady = session != null && session.state.name == "READY"
        // 强制覆盖：外部 evidence 同名布尔一律作废（防 AI 自报 PASS）。
        val trusted = ev.copy(sessionReady = sessionReady, estopArmed = estopArmed)

        val writes = synchronized(leaseWrites) {
            val n = (leaseWrites[trusted.leaseId] ?: 0) + 1
            leaseWrites[trusted.leaseId] = n
            // 只保留本租约计数，避免长期内存增长。
            if (leaseWrites.size > 64) leaseWrites.keys.removeIf { it != trusted.leaseId }
            n
        }

        val d = AiWriteGovernance.decide(c.method, trusted, System.currentTimeMillis(), writes)
        o.addProperty(AiDebugPolicy.Field.TIER, d.tier?.name ?: "")
        o.addProperty(AiDebugPolicy.Field.WRITE_DECISION, if (d.allow) "ALLOW" else "DENY")
        o.addProperty(AiDebugPolicy.Field.REASON, d.reason)
        o.add(AiDebugPolicy.Field.AUDIT, gson.toJsonTree(d.audit))
        if (!d.allow) {
            // MCP Tools spec：拒绝要给 actionable feedback，让调用方 self-correct。
            o.addProperty(AiDebugPolicy.Field.NEXT,
                if (d.missing.isNotEmpty())
                    "补齐客观证据 " + d.missing.joinToString(",") + "：五项用 md_verify_five，零位用 md_rezero_fold，急停用 arm_estop（须人在场）"
                else d.audit["next"] ?: "检查方法是否在写目录内")
            emit(o); return
        }

        if (session == null) {
            o.fail("SESSION_NOT_READY", "写判定已过但会话已断，拒绝执行")
            emit(o); return
        }
        val params = parseParams(c.paramsJson)
        if (params == null) {
            o.fail("INVALID_PARAMS_JSON", "params_json 必须是 JSON 对象（或留空）")
            emit(o); return
        }
        o.addProperty("method", c.method)
        o.addProperty("params_json", clip(c.paramsJson, 200))

        // 与只读 RPC 同构的 6 s 兜底，防止 goAsync ANR。
        val task = FutureTask { session.call(c.method!!, params) }
        val worker = Thread(task, "microduck-ai-debug-write").apply { isDaemon = true }
        worker.start()
        val r = try {
            task.get(6, TimeUnit.SECONDS)
        } catch (_: TimeoutException) {
            task.cancel(true)
            o.fail("WRITE_RPC_TIMEOUT", "6 s 内未返回；不能判定成功，先回读再重试")
            emit(o); return
        } catch (t: Throwable) {
            o.fail("WRITE_RPC_EXCEPTION: ${t.javaClass.simpleName}")
            emit(o); return
        }
        if (r.isSuccess) {
            o.addProperty("result_text", clip(r.getOrNull()?.toString(), 900))
        } else {
            o.addProperty(AiDebugPolicy.Field.OK, false)
            o.addProperty(AiDebugPolicy.Field.REASON, clip(r.exceptionOrNull()?.message, 240))
        }
        // 铁律：ALLOW 只是准入，写成功≠生效。必须回读，否则 UNVERIFIED。
        o.addProperty(AiDebugPolicy.Field.READBACK_METHOD, d.readbackMethod ?: "")
        o.addProperty("verification", "WRITE_SENT_READBACK_REQUIRED")
        o.addProperty(AiDebugPolicy.Field.EVIDENCE, "WRITE_ALLOWED_UNVERIFIED_UNTIL_READBACK")
        emit(o)
    }

    /** 解析客观证据 JSON。缺字段一律降级为 false/0（fail-closed，不猜 PASS）。 */
    private fun parseEvidence(text: String?): AiWriteGovernance.Evidence? {
        if (text.isNullOrBlank()) return null
        return try {
            val obj = JsonParser.parseString(text).asJsonObject
            fun bool(k: String) = obj.has(k) && obj.get(k).isJsonPrimitive &&
                obj.get(k).asJsonPrimitive.isBoolean && obj.get(k).asBoolean
            fun str(k: String) = obj.get(k)?.takeIf { it.isJsonPrimitive }?.asString ?: ""
            fun num(k: String) = obj.get(k)?.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isNumber }
                ?.asLong ?: 0L
            AiWriteGovernance.Evidence(
                // 这两个值会在 doWrite 里被真实状态覆盖；这里给解析值只为结构完整。
                sessionReady = bool("session_ready"),
                estopArmed = bool("estop_armed"),
                boardReachable = bool("board_reachable"),
                zeroRecalibrated = bool("zero_recalibrated"),
                fivePass = bool("five_pass"),
                feedbackFresh = bool("feedback_fresh"),
                leaseId = str("lease_id"),
                leaseIssuedMs = num("lease_issued_ms"),
            )
        } catch (_: Throwable) { null }
    }

    /** 只读 RPC。`FutureTask.get(6s)` 兜住阻塞式 transport.request，不让 goAsync 超时 ANR。 */
    private fun doRpc(c: Command, method: String?, paramsJson: String?) {
        val o = base(c)
        if (!AiDebugPolicy.isRpcAllowed(method)) {
            o.fail("RPC_METHOD_DENIED",
                "只允许 ${AiDebugPolicy.READ_ONLY_METHODS}；明确禁止 ${AiDebugPolicy.FORBIDDEN_METHODS.take(5)}")
            emit(o); return
        }
        val params = parseParams(paramsJson)
        if (params == null) {
            o.fail("INVALID_PARAMS_JSON", "params_json 必须是 JSON 对象（或留空）"); emit(o); return
        }
        val s = SessionHolder.session
        if (s == null) {
            o.fail("SESSION_NOT_READY: no session", "先跑 mock 或 connect"); emit(o); return
        }
        o.addProperty("method", method)
        o.addProperty("params_json", clip(paramsJson, 200))
        val task = FutureTask { s.call(method!!, params) }
        val worker = Thread(task, "microduck-ai-debug-rpc").apply { isDaemon = true }
        worker.start()
        val r = try {
            task.get(6, TimeUnit.SECONDS)
        } catch (_: TimeoutException) {
            task.cancel(true)
            o.fail("RPC_TIMEOUT", "6 s 内 transport.request 未返回；跑 status 看链路状态")
            emit(o); return
        } catch (t: Throwable) {
            o.fail("RPC_EXCEPTION: ${t.javaClass.simpleName}: ${clip(t.message, 160)}")
            emit(o); return
        }
        if (r.isSuccess) {
            o.addProperty("result_text", clip(r.getOrNull()?.toString(), 900))
        } else {
            o.addProperty(AiDebugPolicy.Field.OK, false)
            o.addProperty(AiDebugPolicy.Field.REASON,
                clip(r.exceptionOrNull()?.message, 240))
        }
        o.addProperty("session_state", s.state.name)
        emit(o)
    }

    private fun doDisconnect(o: JsonObject) {
        val s = SessionHolder.session
        if (s == null) {
            o.addProperty("already", true)
            o.addProperty("session_state", "NONE")
            emit(o); return
        }
        try { s.close() } catch (t: Throwable) {
            o.addProperty("close_exception", t.javaClass.simpleName)
        }
        SessionHolder.note = "已断开（AI 调试通道）"
        SessionHolder.linkStatus = ""
        SessionHolder.linkLevel = 0
        SessionHolder.peerApiVersion = null
        o.addProperty("session_state", SessionHolder.sessionState())
        emit(o)
    }

    // ---------------------------------------------------------------- 工具

    private fun base(c: Command): JsonObject = JsonObject().apply {
        addProperty(AiDebugPolicy.Field.SCHEMA, AiDebugPolicy.RESULT_SCHEMA)
        addProperty(AiDebugPolicy.Field.RID, c.rid)
        addProperty(AiDebugPolicy.Field.CMD, c.cmd ?: "")
        addProperty(AiDebugPolicy.Field.TS_MS, System.currentTimeMillis())
        addProperty(AiDebugPolicy.Field.BUILD, "debug")
        addProperty(AiDebugPolicy.Field.OK, true)
        addProperty(AiDebugPolicy.Field.EVIDENCE, "COLLECTED_ONLY_NOT_PASS")
    }

    private fun JsonObject.fail(reason: String, next: String? = null) {
        addProperty(AiDebugPolicy.Field.OK, false)
        addProperty(AiDebugPolicy.Field.REASON, clip(reason, 320))
        if (next != null) addProperty(AiDebugPolicy.Field.NEXT, clip(next, 320))
    }

    private fun JsonObject.putNullable(k: String, v: Any?) {
        when (v) {
            null -> add(k, JsonNull.INSTANCE)
            is Number -> addProperty(k, v)
            is Boolean -> addProperty(k, v)
            is String -> addProperty(k, v)
            is JsonPrimitive -> add(k, v)
            else -> add(k, gson.toJsonTree(v))
        }
    }

    /** 结果只写 Logcat 固定 TAG 的**单行 JSON**；过长则回退成一条小错误行，绝不切坏 JSON。 */
    private fun emit(o: JsonObject) {
        val line = gson.toJson(o)
        val out = if (line.length <= AiDebugPolicy.MAX_RESULT_CHARS) {
            line
        } else {
            val small = JsonObject()
            small.addProperty(AiDebugPolicy.Field.SCHEMA, AiDebugPolicy.RESULT_SCHEMA)
            small.addProperty(AiDebugPolicy.Field.RID, o.get(AiDebugPolicy.Field.RID)?.asString ?: "")
            small.addProperty(AiDebugPolicy.Field.CMD, o.get(AiDebugPolicy.Field.CMD)?.asString ?: "")
            small.addProperty(AiDebugPolicy.Field.OK, false)
            small.addProperty(AiDebugPolicy.Field.REASON, "RESULT_TOO_LARGE")
            gson.toJson(small)
        }
        Log.i(AiDebugPolicy.TAG, out)
        writeLastResult(out)
    }

    /**
     * 同步落一份到应用私有文件，给 logcat 被机型过滤时的 adb 读回。
     * 路径：`run-as io.microduck.app cat files/ai_debug_last.json`。仍是 COLLECTED，不是 PASS。
     */
    private fun writeLastResult(line: String) {
        val ctx = appCtx ?: return
        try {
            java.io.File(ctx.filesDir, "ai_debug_last.json").writeText(line)
        } catch (_: Throwable) {
            // 文件失败不影响 Logcat 主出口
        }
    }

    /** 参数只允许 JSON 对象；标量/null/嵌套对象原样交给 Gson，绝不拼字符串。 */
    private fun parseParams(text: String?): Map<String, Any?>? {
        if (text.isNullOrBlank()) return emptyMap()
        return try {
            val obj = JsonParser.parseString(text).asJsonObject
            obj.entrySet().associate { (k, v) ->
                k to when {
                    v.isJsonNull -> null
                    v.isJsonPrimitive && v.asJsonPrimitive.isBoolean -> v.asBoolean
                    v.isJsonPrimitive && v.asJsonPrimitive.isNumber -> v.asNumber
                    v.isJsonPrimitive -> v.asString
                    else -> v
                }
            }
        } catch (_: Throwable) { null }
    }

    private fun clip(s: String?, n: Int): String = when {
        s == null -> ""
        s.length <= n -> s
        else -> s.take(n) + "…(clipped)"
    }
}
