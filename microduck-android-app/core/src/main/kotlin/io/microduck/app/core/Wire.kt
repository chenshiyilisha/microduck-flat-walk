package io.microduck.app.core

/**
 * NDJSON JSON-RPC 2.0 wire 模型。
 *
 * App 仍声明 [API_VERSION]=40（历史 fanhao 血缘握手值）。当前板上目标是 fanhao 血缘
 * control.69 `API_VERSION=73`（`.workbuddy/evidence/b-control69-65d-20261223/duck-ipc-proto/src/lib.rs:730`）。
 * 官方只指 pollen-robotics；control.69 不是官方固件。
 * 版本 skew **不硬拒**：daemon 记录差异后照常服务；缺方法走 -32601 降级。
 *
 * 一手依据：
 *  - fanhao API40 lib.rs：JSON-RPC 2.0 NDJSON；BLE 须 `system.authenticate`
 *  - control.69 lib.rs:2949-2953 `HelloParams{api_version, client?}`：`client` 是 v60 可选键。
 *    旧固件 `deny_unknown_fields` 可能把多出来的 `client` 判 INVALID_PARAMS，
 *    故握手仍只发 `{api_version}`，等活体确认 API≥60 后再考虑带 client。
 *  - `robot.state` 是 `robot.subscribe` 之后的通知，不是一次性 RPC（当 RPC 会 -32601）
 *  - 错误码：METHOD_NOT_FOUND=-32601、PERMISSION_DENIED=14、INVALID_PARAMS=-32602
 *  - `#[serde(deny_unknown_fields)]` 遍布所有 params ⇒ 我们发出的 JSON **不能多键**
 *
 * 这一层是纯数据 + 常量，不依赖 Android，能在 JVM 上真编译真测。
 */
object Wire {
    /** App 发出的 hello 版本。保持 40，兼容旧板与自检夹具；不代表板上 daemon 版本。 */
    const val API_VERSION = 40
    /** 当前本板 control.69 自报 API。只作注释/展示对照，握手不改发这个值。 */
    const val BOARD_TARGET_API_VERSION = 73
    const val JSONRPC = "2.0"

    // BLE GATT UUID —— 一手 fanhao duck-ble/src/gatt.rs:35/44。冻结契约，App 发出后不可改。
    // 单一 characteristic 双向：client 写 RPC_UUID、也订阅 RPC_UUID 收响应/通知。
    const val BLE_SERVICE_UUID = "6f5d2a10-3b47-4c8e-9a1f-2d7e8c4b6019"
    const val BLE_RPC_UUID = "6f5d2a11-3b47-4c8e-9a1f-2d7e8c4b6019"
    /** 工厂 PIN，公开在仓库（route.rs:638 / mobile-app.md:229）；App 静默发送，无 PIN 屏幕。 */
    const val BLE_DEFAULT_PIN = "000000"
}

/** 方法名常量。字符串照抄 `duck-ipc-proto` 的 `pub mod method`，别自创。 */
object Method {
    const val HELLO = "hello"
    const val SYSTEM_AUTHENTICATE = "system.authenticate"
    /** 系统信息（名字 / serial / uptime / simulated）。一手：fanhao 副本 lib.rs:829。只读。 */
    const val SYSTEM_INFO = "system.info"
    /** 各守护单元状态（systemd state + 运行中的 release）。一手：lib.rs:831。只读。 */
    const val SYSTEM_SERVICES = "system.services"
    /**
     * 日志尾部。params 是 `LogsParams{unit, lines, boot}`，`#[serde(deny_unknown_fields)]`
     * ⇒ 键名必须精确、不可多带。一手：lib.rs:833 / 4261-4287。只读。
     */
    const val SYSTEM_LOGS = "system.logs"
    const val ROBOT_HEALTH = "robot.health"
    const val ROBOT_STATE = "robot.state"
    const val ROBOT_SUBSCRIBE = "robot.subscribe"
    const val ROBOT_INIT = "robot.init"
    const val ROBOT_ENABLE = "robot.enable"
    const val ROBOT_DO = "robot.do"
    /**
     * 一键休息：坐下 → 缓入休息姿态 → 卸力 + 舵机重启，结束 limp。
     * 一手：ft1910 `duck-ipc-proto/src/lib.rs:676` `ROBOT_REST = "robot.rest"`，
     * `Call::RobotRest` 是**无参**单元变体（`deny_unknown_fields` ⇒ 多带参数会被
     * INVALID_PARAMS=-32602 拒），离散请求，响应 `IntentResult{accepted, reason}`。
     * robotd `main.rs:5350` 从不拒绝。逆操作是 [ROBOT_INIT]（上电 + 回 home）。
     * ⚠️ BLE 不可达：`btd/src/route.rs:565-609` 的 BLE 放行白名单不含本方法
     * ⇒ BLE 通道返回 PERMISSION_DENIED=14，UI 必须如实回显失败原因。
     */
    const val ROBOT_REST = "robot.rest"
    const val ROBOT_MOVE = "robot.move"
    /** 头部关节目标，弧度。连续意图，发 notification。一手：fanhao lib.rs:610。 */
    const val ROBOT_HEAD = "robot.head"
    /** 凝视点（trunk 坐标系，米），离散请求，daemon 跑 IK。一手：fanhao lib.rs:613。本版 UI 不用。 */
    const val ROBOT_LOOK = "robot.look"
    const val ROBOT_POLICIES = "robot.policies"
    /**
     * 只读模式查询：`ModeResult{mode, autonomous?, ...}`。
     * 一手 control.69 lib.rs:1171 `ROBOT_MODE`、`:3979 ModeResult`；
     * `autonomous` 用 `skip_serializing_if="not"`，**缺键 = 关或未上报，不是解析失败**。
     * BLE 放行：btd/src/route.rs `RobotMode => true`。本 App 只读展示，绝不发
     * `robot.autonomous` / `robot.setMode`。
     */
    const val ROBOT_MODE = "robot.mode"
    /**
     * 只读技能表（名字 + 内建动作），一手原厂快照 `duck-ipc-proto/src/lib.rs:845`
     * `ROBOT_SKILLS = "robot.skills"`、`:4378 SkillsResult{skills, built_in}`；
     * `robotd/src/main.rs:4509` 无参返回，`btd/src/route.rs:344` 明确 BLE 放行。
     * 写类同族 setSkill/removeSkill 不接。
     */
    const val ROBOT_SKILLS = "robot.skills"
    const val ROBOT_LOAD_POLICY = "robot.loadPolicy"
    const val ROBOT_MODEL = "robot.model"
    /** 是否有遥在场会话（A4 控制者归属显示）。一手：fanhao 副本 lib.rs:589
     *  `pub const ROBOT_SESSION_ACTIVE: &str = "robot.remoteSessionActive";`
     *  路由 `Call::RobotRemoteSessionActive -> (Robot, Prompt)`（lib.rs:1367）。只读。 */
    const val ROBOT_REMOTE_SESSION_ACTIVE = "robot.remoteSessionActive"
    /** 该固件实现的 model API 版本；仅供只读展示，不用于硬拒（A9 维持不做）。
     *  一手：lib.rs:587 `ROBOT_MODEL_API`。 */
    const val ROBOT_MODEL_API = "robot.modelApi"
    /**
     * 只读手柄状态。一手 control.69 lib.rs:1367 `PAD_STATUS`、`:6431 PadStatusResult`；
     * BLE 放行 route.rs `PadStatus => true`。本 App 只读展示，不发 pad.pair/forget/bind。
     * 本板手柄走 fanhao `padd`，不按官方 NFC/激光玩法适配。
     */
    const val PAD_STATUS = "pad.status"
    /**
     * 只读手柄键位。一手 control.69 lib.rs `PAD_BINDINGS`、`PadBindingsResult{bindings}`；
     * BLE 放行 route.rs `PadBindings => true`。写类 `pad.bind` 不接。
     * `skill` 空字符串 = 该键关闭，不是缺键。
     */
    const val PAD_BINDINGS = "pad.bindings"
    /**
     * 只读扬声器音量。一手 control.69 lib.rs:1200 `ROBOT_VOLUME`、`:6564 VolumeResult{volume,applies}`。
     * 本板 HAT codec 是 TLV320AIC3104（`docs/hardware/microduck-HAT-BOM-ASE01187-D1.csv` U2）；
     * `applies=false` 表示电平被记住但板端混音器不吃这个值，不当成已生效。
     * 写类 `robot.setVolume` 不接。
     */
    const val ROBOT_VOLUME = "robot.volume"
    /**
     * 头部 ToF 8×8 深度流。一手：ft1910 `duck-ipc-proto/src/lib.rs:917` `TOF_STREAM`、
     * 帧通知 `:934` `TOF_FRAME`。
     * ⚠️ **BLE 不可达**：`btd/src/route.rs:489-494` 明确拒绝（64 格×15Hz 塞不进 20B 管道），
     * 唯一真机路径是 `mediad` 的 WebRTC datachannel（`mediad/src/route.rs:210-215`）。
     * UI 不得把 Mock 帧当实机读数。
     */
    const val TOF_STREAM = "tof.stream"
    /** 一帧 ToF 深度的通知 method（无 id）。一手：lib.rs:934 / :1949-1965。 */
    const val TOF_FRAME = "tof.frame"
    const val NET_STATUS = "net.status"
    const val NET_SCAN = "net.scan"
    const val NET_CONNECT = "net.connect"
    /** 忘记已存 Wi-Fi。一手：fanhao 副本 lib.rs `NET_FORGET`；BLE 白名单放行。写类，不自动重放。 */
    const val NET_FORGET = "net.forget"
    const val UPDATE_CHECK = "update.check"
    const val UPDATE_STATUS = "update.status"
    /** 已安装组件清单。一手：lib.rs `UPDATE_LIST_INSTALLED`。只读。 */
    const val UPDATE_LIST_INSTALLED = "update.listInstalled"
    /** 更新日志尾部。一手：lib.rs `UPDATE_LOG`；route.rs:99 标注 read-only 且 BLE 放行。只读。 */
    const val UPDATE_LOG = "update.log"
    // ── 固件 OTA（写操作 + 进度流）──
    // 一手：kissqy v167 `duck-ipc-proto/src/lib.rs` method 常量：
    //  APPLY="update.apply" / ROLLBACK="update.rollback" / SELECT="update.select" /
    //  SUBSCRIBE="update.subscribe" / PROGRESS="update.progress"（通知 method，无 id）/
    //  SHOW="update.show"。BLE 白名单（btd/src/route.rs）放行 apply/rollback/select/
    //  subscribe/check/status/log/show/listInstalled，但拒绝 update.pin / resetToGolden。
    /** 触发安装（写操作，绝不自动重放）。params=ApplyParams{component,target,options}。 */
    const val UPDATE_APPLY = "update.apply"
    /** 回滚到上一 release（写操作）。params=ComponentParams{component}。 */
    const val UPDATE_ROLLBACK = "update.rollback"
    /** 指向某个已装版本，不下载（写操作）。params=SelectParams{component,version}。 */
    const val UPDATE_SELECT = "update.select"
    /** 进度订阅动作：独占整条连接，只推通知不回 reply。需在独立 Stream lane 使用。 */
    const val UPDATE_SUBSCRIBE = "update.subscribe"
    /** 进度通知 method（无 id）。params=Progress{component,phase,percent,detail}。 */
    const val UPDATE_PROGRESS = "update.progress"
    /** 单次更新完整 transcript。params={run:u64|null}。只读。 */
    const val UPDATE_SHOW = "update.show"
}

/** JSON-RPC 错误码（lib.rs `pub mod code`）。会话层按这三类做不同处理。 */
object RpcCode {
    const val METHOD_NOT_FOUND = -32601     // 版本 skew：该方法此固件不支持 → 能力降级、UI 灰化
    const val INVALID_PARAMS = -32602       // 契约 skew：我们多发/少发/类型错的字段 → 报 bug
    const val PERMISSION_DENIED = 14        // BLE 路由拒绝（低频白名单外，如 robot.move）→ 走别的传输
    /** 上游服务不可达（lib.rs:546 `code::INTERNAL_ERROR`）。btd session.rs:221 用它包
     *  「{Upstream:?} is not answering: {io error}」——updaterd 默认关闭的首启板上 hello 命中此码。 */
    const val INTERNAL_ERROR = -32603
}

/**
 * 一条出站 JSON-RPC 请求。序列化成单行 NDJSON（换行即帧界）。
 * [id] 用于把响应对回 pending 请求；通知类（订阅后服务器推的 robot.state）没有 id。
 */
data class RpcRequest(
    val id: Long,
    val method: String,
    val params: Map<String, Any?> = emptyMap(),
) {
    /** deny_unknown_fields：params 为空时不写该键（hook/subscribe 期望无 params 或 {}）。 */
    fun toJsonLine(gson: com.google.gson.Gson): String = buildString {
        append("{\"jsonrpc\":\"").append(Wire.JSONRPC).append("\"")
        append(",\"id\":").append(id)
        append(",\"method\":\"").append(method).append("\"")
        if (params.isNotEmpty()) {
            append(",\"params\":").append(gson.toJson(params))
        }
        append("}")
    }
}

/**
 * 一条出站 JSON-RPC **notification**：与 [RpcRequest] 的唯一区别是**没有 id**。
 *
 * 一手依据：B 代 `robotd/src/main.rs:3483-3489`
 *   "Notifications get no reply, per the spec. Continuous intents arrive this way —
 *    at 50 Hz a response per message would be pure overhead, and there is nothing
 *    useful to say about a velocity that is superseded 20 ms later."
 *   无 id 时服务端直接 `apply_intent(...)` 并 `continue`（不写任何响应行）。
 * `robot.move` 契约注释（lib.rs:307 / fanhao :608）明写 "Continuous; send as a notification"。
 *
 * 🔴 少了 id 就是 notification，多了 id 就变成 request —— 二者语义不同，别用 RpcRequest 凑。
 */
data class RpcNotification(
    val method: String,
    val params: Map<String, Any?> = emptyMap(),
) {
    fun toJsonLine(gson: com.google.gson.Gson): String = buildString {
        append("{\"jsonrpc\":\"").append(Wire.JSONRPC).append("\"")
        append(",\"method\":\"").append(method).append("\"")
        if (params.isNotEmpty()) {
            append(",\"params\":").append(gson.toJson(params))
        }
        append("}")
    }
}

/** JSON-RPC 错误对象。会话层按 code 分类处理（14 / -32601 / -32602）。 */
data class RpcError(
    val code: Int,
    val message: String,
)

// 说明：入站响应/通知刻意用 Gson 的 JsonObject + null-safe 取值（见 RobotSession 的
// str/bool/int 辅助），而非声明一堆 typed data class。原因：响应字段多为可选且各 daemon
// 版本不一（lib.rs 明说版本 skew 靠 METHOD_NOT_FOUND 降级），typed class 的反序列化适配器
// 会把「缺字段」变成异常，反而不如 JsonObject 稳。曾声明 HelloResult/AuthResult/RpcMessage
// 三个未使用的 data class，已删，避免「看着像协议实现其实是死代码」误导。
