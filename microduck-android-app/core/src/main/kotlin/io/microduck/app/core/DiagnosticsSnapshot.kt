package io.microduck.app.core

import com.google.gson.JsonArray
import com.google.gson.JsonElement
import com.google.gson.JsonObject

/**
 * 系统只读诊断快照（A3 系统信息/服务/日志 + A6 策略/模型 + A7 更新状态）。
 *
 * ── 单一真源与缺数据语义 ──
 * 所有字段用 nullable / 空集合表示「未读到」，**绝不填 0、绝不给默认假值**
 * （项目铁律：缺数据≠零）。固件经 -32601 报不支持时，由会话层标 unsupported，
 * 这里对应字段保持 null，UI 显示「未读到 / 该固件不支持」，不伪造。
 *
 * ── 一手依据（fanhao 副本 API40，本 App 对接目标）──
 * · system.info → SystemInfoResult{name, serial:Option, uptime_seconds, simulated}
 *   lib.rs:4116；system.services → ServiceUnit{unit, state, identity?}:List lib.rs:4249；
 * · system.logs → LogsParams{unit, lines, boot}（deny_unknown_fields）/ LogsResult{unit, lines}
 *   lib.rs:4261/4298；robot.policies / robot.model 见 lib.rs:726-745；
 * · update.status / update.listInstalled / update.log 见 lib.rs updaterd 段。
 * 字段名可能因固件版本略有差异，解析器对每个量取「候选键第一个存在且类型正确」，
 * 全都不匹配就是 null —— 与 RobotRepository.refreshSessionInfo 的做法一致。
 *
 * 纯 JVM、零 Android 依赖 ⇒ 自检可真跑解析逻辑，不靠文本门禁猜。
 */
data class DiagnosticsSnapshot(
    // A3 系统信息
    val robotName: String? = null,
    val serial: String? = null,
    val uptimeSeconds: Long? = null,
    val simulated: Boolean? = null,
    // A3 服务（unit -> state 文本）；顺序保留固件返回序
    val services: List<ServiceState> = emptyList(),
    // A3 日志尾部（按 unit 分组的纯文本行）
    val logs: List<String> = emptyList(),
    val logsUnit: String? = null,
    // A6 策略 / 模型 / 技能表（robot.skills 一手 SkillsResult{skills,built_in}）
    val policies: List<String> = emptyList(),
    val skills: List<String> = emptyList(),
    val builtInSkills: List<String> = emptyList(),
    val model: String? = null,
    // A7 更新状态 / 已装清单
    val updateStatus: String? = null,
    val installed: List<String> = emptyList(),
    // 每个来源的读取错误（null=成功读到；非 null=失败原因，UI 如实回显）
    val infoError: String? = null,
    val servicesError: String? = null,
    val logsError: String? = null,
    val policiesError: String? = null,
    val skillsError: String? = null,
    val modelError: String? = null,
    val updateError: String? = null,
    // control.69 只读增量：policies.sitting/homed/enabled/mode + robot.mode
    val policyMode: String? = null,
    val policiesEnabled: Boolean? = null,
    val homed: Boolean? = null,
    val sitting: Boolean? = null,
    val robotMode: String? = null,
    /**
     * `ModeResult.autonomous`。null = 键缺席或未查询。
     * v60+ 关时 `skip_serializing_if="not"` 会省略该键，故缺席 ≠ 开，也 ≠ 已确认关。
     */
    val autonomous: Boolean? = null,
    val autonomousKeyPresent: Boolean = false,
    val modeError: String? = null,
    // 本板只读：pad.status / robot.volume。写类 pad.pair、robot.setVolume 不进。
    val padCount: Int? = null,
    val padConnected: Int? = null,
    val padDriver: String? = null,
    val padError: String? = null,
    val volume: Int? = null,
    val volumeApplies: Boolean? = null,
    val volumeError: String? = null,
    // control.69 PoliciesResult.slots / change_error。缺键 = 未读到，空槽 path 缺席 ≠ 故障。
    val policySlots: List<PolicySlotInfo> = emptyList(),
    val policySlotsPresent: Boolean = false,
    val policyChangeError: String? = null,
    // pad.status 逐只手柄；battery 缺席 = 未读到，不是 0。
    val pads: List<PadInfo> = emptyList(),
    // pad.bindings 只读。skill 空串 = 关闭。
    val padBindings: List<PadBindingInfo> = emptyList(),
    val padBindingsPresent: Boolean = false,
    val padBindingsError: String? = null,
) {
    data class PolicySlotInfo(
        val slot: String,
        val path: String?,
        val origin: String?,
        val overridden: Boolean?,
        val error: String?,
    )

    data class PadInfo(
        val mac: String?,
        val name: String?,
        val paired: Boolean?,
        val trusted: Boolean?,
        val connected: Boolean?,
        val batteryLevel: String?,
        val batteryCharging: Boolean?,
    )

    data class PadBindingInfo(
        val button: String,
        val skill: String?,
        val overridden: Boolean?,
        val error: String?,
    )
    data class ServiceState(val unit: String, val state: String, val identity: String?)

    /** 没有任何实机数据（全默认）时为 true —— UI 据此显示「点击刷新」，不假装已有数据。 */
    val isEmpty: Boolean
        get() = robotName == null && serial == null && uptimeSeconds == null &&
            simulated == null && services.isEmpty() && logs.isEmpty() &&
            policies.isEmpty() && skills.isEmpty() && builtInSkills.isEmpty() &&
            model == null && updateStatus == null && installed.isEmpty() &&
            policyMode == null && policiesEnabled == null && homed == null &&
            sitting == null && robotMode == null && autonomous == null && !autonomousKeyPresent &&
            padCount == null && padDriver == null && volume == null && volumeApplies == null &&
            !policySlotsPresent && policyChangeError == null && pads.isEmpty() &&
            !padBindingsPresent

    companion object {
        /** 取第一个「存在且是 primitive」的键，转字符串；全不匹配返回 null。 */
        private fun str(obj: JsonObject, vararg keys: String): String? = keys
            .firstOrNull { obj.has(it) && obj.get(it).isJsonPrimitive }
            ?.let { obj.get(it).asJsonPrimitive.asString }

        private fun long(obj: JsonObject, vararg keys: String): Long? = keys
            .firstOrNull { obj.has(it) && obj.get(it).isJsonPrimitive && obj.get(it).asJsonPrimitive.isNumber }
            ?.let { obj.get(it).asJsonPrimitive.asLong }

        private fun bool(obj: JsonObject, vararg keys: String): Boolean? = keys
            .firstOrNull { obj.has(it) && obj.get(it).isJsonPrimitive && obj.get(it).asJsonPrimitive.isBoolean }
            ?.let { obj.get(it).asJsonPrimitive.asBoolean }

        /** 从 JsonArray 的字符串元素取列表；非字符串元素跳过，不造假。 */
        private fun stringList(obj: JsonObject, vararg keys: String): List<String> {
            val key = keys.firstOrNull { obj.has(it) && obj.get(it).isJsonArray } ?: return emptyList()
            return obj.getAsJsonArray(key).mapNotNull { e ->
                if (e.isJsonPrimitive && e.asJsonPrimitive.isString) e.asString else null
            }
        }

        /** system.info 的解析结果；缺字段保持 null。 */
        data class Info(val name: String?, val serial: String?, val uptimeSeconds: Long?, val simulated: Boolean?)

        /** 解析 system.info 结果。名字/serial/uptime 三者全缺时返回 null（空对象不算读到）。 */
        fun fromInfo(o: JsonObject?): Info? {
            if (o == null) return null
            val name = str(o, "name")
            val serial = str(o, "serial")
            val uptime = long(o, "uptime_seconds")
            if (name == null && serial == null && uptime == null) return null
            return Info(name, serial, uptime, bool(o, "simulated"))
        }

        /**
         * 解析 system.services 结果。
         *
         * 🔴 一手 `configd/src/main.rs:472` 回 `Response::ok(Some(id), &units::all().await)`，
         * `units::all()` 是 `Vec<ServiceUnit>`（`configd/src/units.rs:57`）⇒ **result 顶层就是数组**。
         * 旧实现只认 `{services:[...]}` 包装，RPC 真收到了也会被判「未读到」——假绿。
         * 这里以顶层数组为主路径，同时兼容包装形态（历史夹具/旧守护版本）。
         */
        fun parseServices(result: JsonElement?): List<ServiceState> {
            if (result == null || result.isJsonNull) return emptyList()
            val arr: JsonArray = when {
                result.isJsonArray -> result.asJsonArray
                result.isJsonObject -> {
                    val o = result.asJsonObject
                    val key = listOf("services", "units").firstOrNull { o.has(it) && o.get(it).isJsonArray }
                        ?: return emptyList()
                    o.getAsJsonArray(key)
                }
                else -> return emptyList()
            }
            return arr.mapNotNull { e ->
                if (!e.isJsonObject) return@mapNotNull null
                val u = e.asJsonObject
                val unit = str(u, "unit", "name") ?: return@mapNotNull null
                val state = str(u, "state") ?: "未知"
                // 一手 Identity 是 object（lib.rs:5169），不是字符串；primitive 只兼容旧版本。
                val identity = u.get("identity")?.let { id ->
                    when {
                        id.isJsonNull -> null
                        id.isJsonPrimitive -> id.asJsonPrimitive.asString
                        id.isJsonObject -> {
                            val io = id.asJsonObject
                            val v = str(io, "version", "release", "name")
                            val rev = str(io, "revision", "commit", "source_revision")
                            listOfNotNull(v, rev?.let { "rev $it" }).joinToString(" · ").ifEmpty { null }
                        }
                        else -> null
                    }
                }
                ServiceState(unit, state, identity)
            }
        }

        /** 解析 system.logs 结果：unit + lines[]。 */
        fun parseLogs(o: JsonObject?): Pair<String?, List<String>> {
            if (o == null) return null to emptyList()
            return str(o, "unit") to stringList(o, "lines")
        }

        /**
         * 解析 robot.policies 的技能名。
         * 🔴 一手 `PoliciesResult`（lib.rs:2395）字段名是 `skills: Vec<String>`，
         * 不是 `policies`；旧候选键漏掉它 ⇒ 真机读到也恒为空。
         * 保留 policies/installed/names 兼容旧版本与历史夹具。
         */
        fun parsePolicies(o: JsonObject?): List<String> =
            o?.let { stringList(it, "skills", "policies", "installed", "names") } ?: emptyList()

        /**
         * control.69 `PoliciesResult` 增量。`sitting`/`homed` 是 Option：
         * 键缺席保持 null（旧固件太老说不出），**绝不填 false**。
         * `enabled` 缺席同样 null，不把「没读到」画成策略关闭。
         */
        data class PolicyStatus(
            val names: List<String>,
            val mode: String?,
            val enabled: Boolean?,
            val homed: Boolean?,
            val sitting: Boolean?,
            val slots: List<PolicySlotInfo> = emptyList(),
            val slotsPresent: Boolean = false,
            val changeError: String? = null,
        ) {
            val hasAny: Boolean
                get() = names.isNotEmpty() || mode != null || enabled != null ||
                    homed != null || sitting != null || slotsPresent || changeError != null
        }

        fun parsePolicyStatus(o: JsonObject?): PolicyStatus {
            if (o == null) return PolicyStatus(emptyList(), null, null, null, null)
            val slotsPresent = o.has("slots") && o.get("slots").isJsonArray
            val slots = if (!slotsPresent) emptyList() else o.getAsJsonArray("slots").mapNotNull { e ->
                if (!e.isJsonObject) return@mapNotNull null
                val s = e.asJsonObject
                val slot = str(s, "slot") ?: return@mapNotNull null
                PolicySlotInfo(
                    slot = slot,
                    path = str(s, "path"),
                    origin = str(s, "origin"),
                    overridden = bool(s, "overridden"),
                    error = str(s, "error"),
                )
            }
            return PolicyStatus(
                names = parsePolicies(o),
                mode = str(o, "mode"),
                enabled = bool(o, "enabled"),
                homed = bool(o, "homed"),
                sitting = bool(o, "sitting"),
                slots = slots,
                slotsPresent = slotsPresent,
                changeError = str(o, "change_error"),
            )
        }

        fun slotText(s: PolicySlotInfo): String {
            val path = s.path?.takeIf { it.isNotBlank() } ?: "空槽"
            val origin = s.origin ?: "来源未读到"
            val over = when (s.overridden) {
                true -> "已覆盖"
                false -> "默认"
                null -> "覆盖未读到"
            }
            val err = s.error?.let { " · ⚠ $it" } ?: ""
            return "${s.slot} · $path · $origin · $over$err"
        }

        /**
         * control.69 `ModeResult`。`autonomous` 缺键时 [ModeStatus.autonomous]=null
         * 且 [ModeStatus.autonomousKeyPresent]=false。
         */
        data class ModeStatus(
            val mode: String?,
            val autonomous: Boolean?,
            val autonomousKeyPresent: Boolean,
        )

        fun parseMode(o: JsonObject?): ModeStatus? {
            if (o == null) return null
            val mode = str(o, "mode")
            val present = o.has("autonomous") && o.get("autonomous").isJsonPrimitive &&
                o.get("autonomous").asJsonPrimitive.isBoolean
            val autonomous = if (present) o.get("autonomous").asBoolean else null
            if (mode == null && !present) return null
            return ModeStatus(mode, autonomous, present)
        }

        fun sittingText(sitting: Boolean?): String = when (sitting) {
            true -> "坐着"
            false -> "未坐"
            null -> "未读到"
        }

        fun homedText(homed: Boolean?): String = when (homed) {
            true -> "已回 home"
            false -> "未回 home"
            null -> "未读到"
        }

        fun autonomousText(mode: ModeStatus?): String = when {
            mode == null -> "未读到"
            mode.autonomous == true -> "开"
            mode.autonomous == false -> "关"
            else -> "未上报（关闭时固件可能省略该字段，不当成开）"
        }

        /** App 模块看不到 companion 内嵌类型，故给 UI 一条不构造 [ModeStatus] 的入口。 */
        fun autonomousText(robotMode: String?, autonomous: Boolean?, keyPresent: Boolean): String =
            if (robotMode == null && !keyPresent && autonomous == null) "未读到"
            else autonomousText(ModeStatus(robotMode, autonomous, keyPresent))

        /**
         * 解析 robot.skills：`SkillsResult{skills: Vec<SkillParams>, built_in: Vec<String>}`。
         * 一手 `robotd/src/main.rs:3869` skills_report / lib.rs:4378。只读展示，不写入。
         */
        data class Skills(val names: List<String>, val builtIn: List<String>)

        fun parseSkills(result: JsonElement?): Skills {
            if (result == null || result.isJsonNull || !result.isJsonObject) {
                return Skills(emptyList(), emptyList())
            }
            val o = result.asJsonObject
            val names = o.get("skills")?.takeIf { it.isJsonArray }?.asJsonArray?.mapNotNull { e ->
                when {
                    e.isJsonObject -> str(e.asJsonObject, "name")
                    e.isJsonPrimitive -> e.asJsonPrimitive.asString
                    else -> null
                }
            }.orEmpty()
            return Skills(names, stringList(o, "built_in", "builtIn"))
        }

        /** 解析 robot.model：模型信息取字符串字段（候选键 model / name / id）。 */
        fun parseModel(o: JsonObject?): String? = o?.let { str(it, "model", "name", "id") }

        /** 解析 update.status：状态文本（候选键 status / state / phase）。 */
        fun parseUpdateStatus(o: JsonObject?): String? = o?.let { str(it, "status", "state", "phase") }

        /** 解析 update.listInstalled：已装组件数组（候选键 installed / components / items）。 */
        fun parseInstalled(o: JsonObject?): List<String> =
            o?.let { stringList(it, "installed", "components", "items") } ?: emptyList()

        /**
         * control.69 `PadStatusResult{pads, driver}`。
         * `pads` 缺键 = 未读到；空数组 = 没有已绑定手柄，不是未读到。
         * `driver` 是 UnitState 字符串（active/inactive/...），不是 ServiceUnit 对象。
         */
        data class PadStatus(
            val padCount: Int?,
            val connectedCount: Int?,
            val driver: String?,
            val pads: List<PadInfo> = emptyList(),
        ) {
            val hasAny: Boolean get() = padCount != null || driver != null
        }

        fun parsePad(o: JsonObject?): PadStatus? {
            if (o == null) return null
            val padsEl = o.get("pads")
            val padCount: Int?
            val connected: Int?
            val pads: List<PadInfo>
            if (padsEl == null || padsEl.isJsonNull) {
                padCount = null
                connected = null
                pads = emptyList()
            } else if (padsEl.isJsonArray) {
                val arr = padsEl.asJsonArray
                padCount = arr.size()
                connected = arr.count { e ->
                    e.isJsonObject && bool(e.asJsonObject, "connected") == true
                }
                pads = arr.mapNotNull { e ->
                    if (!e.isJsonObject) return@mapNotNull null
                    val p = e.asJsonObject
                    val battery = p.get("battery")?.takeIf { it.isJsonObject }?.asJsonObject
                    PadInfo(
                        mac = str(p, "mac"),
                        name = str(p, "name"),
                        paired = bool(p, "paired"),
                        trusted = bool(p, "trusted"),
                        connected = bool(p, "connected"),
                        batteryLevel = battery?.let { str(it, "level") },
                        batteryCharging = battery?.let { bool(it, "charging") },
                    )
                }
            } else {
                return null
            }
            val driver = when {
                o.has("driver") && o.get("driver").isJsonPrimitive ->
                    o.get("driver").asJsonPrimitive.asString
                o.has("driver") && o.get("driver").isJsonObject ->
                    str(o.getAsJsonObject("driver"), "state")
                else -> null
            }
            if (padCount == null && driver == null) return null
            return PadStatus(padCount, connected, driver, pads)
        }

        fun padDetailText(p: PadInfo): String {
            val name = p.name?.takeIf { it.isNotBlank() } ?: "名称未读到"
            val mac = p.mac ?: "MAC 未读到"
            val conn = when (p.connected) {
                true -> "已连接"
                false -> "未连接"
                null -> "连接未读到"
            }
            val trust = when (p.trusted) {
                true -> "已信任"
                false -> "未信任"
                null -> "信任未读到"
            }
            val batt = when {
                p.batteryLevel == null && p.batteryCharging == null -> "电量未读到"
                else -> buildString {
                    // control.69 PadBattery.level 是档位 full/medium/low/critical/empty，不是百分比。
                    append("电量档 ").append(p.batteryLevel ?: "未读到")
                    if (p.batteryCharging == true) append(" · 充电中")
                    else if (p.batteryCharging == false) append(" · 未充电")
                }
            }
            return "$name · $mac · $conn · $trust · $batt"
        }

        /**
         * control.69 `PadBindingsResult{bindings}`。键缺席 = 未读到。
         * `skill` 空串 = 关闭；缺 skill 键保持未读到，不填空串。
         */
        fun parsePadBindings(o: JsonObject?): List<PadBindingInfo>? {
            if (o == null) return null
            val el = o.get("bindings") ?: return null
            if (!el.isJsonArray) return null
            return el.asJsonArray.mapNotNull { e ->
                if (!e.isJsonObject) return@mapNotNull null
                val b = e.asJsonObject
                val button = str(b, "button") ?: return@mapNotNull null
                val skill = if (b.has("skill") && b.get("skill").isJsonPrimitive) {
                    b.get("skill").asString
                } else null
                PadBindingInfo(
                    button = button,
                    skill = skill,
                    overridden = bool(b, "overridden"),
                    error = str(b, "error"),
                )
            }
        }

        fun padBindingText(b: PadBindingInfo): String {
            val skill = when {
                b.skill == null -> "技能未读到"
                b.skill.isEmpty() -> "关闭"
                else -> b.skill
            }
            val over = when (b.overridden) {
                true -> "已改"
                false -> "出厂"
                null -> "覆盖未读到"
            }
            val err = b.error?.let { " · ⚠ $it" } ?: ""
            return "${b.button} → $skill · $over$err"
        }

        fun padText(p: PadStatus?): String = when {
            p == null -> "未读到"
            p.padCount == null -> "手柄列表未读到 · padd ${p.driver ?: "未读到"}"
            p.padCount == 0 -> "没有已绑定手柄 · padd ${p.driver ?: "未读到"}"
            else -> "${p.padCount} 只已绑定 · 已连接 ${p.connectedCount ?: "未读到"} · padd ${p.driver ?: "未读到"}"
        }

        /** App 模块看不到 companion 内嵌类型，故给 UI 一条不构造 [PadStatus] 的入口。 */
        fun padText(padCount: Int?, connectedCount: Int?, driver: String?): String =
            if (padCount == null && driver == null) "未读到"
            else padText(PadStatus(padCount, connectedCount, driver))

        /**
         * control.69 `VolumeResult{volume, applies}`。
         * volume 缺键 = 未读到；0 是合法静音。
         * applies 缺键保持 null；false = 电平被记住但混音器不吃。
         * 本板 BOM U2 是 AIC3104，活体仍 UNVERIFIED。
         */
        data class VolumeStatus(val volume: Int?, val applies: Boolean?) {
            val hasAny: Boolean get() = volume != null || applies != null
        }

        fun parseVolume(o: JsonObject?): VolumeStatus? {
            if (o == null) return null
            val volume = long(o, "volume")?.toInt()
            val applies = bool(o, "applies")
            if (volume == null && applies == null) return null
            return VolumeStatus(volume, applies)
        }

        /** App 模块看不到 companion 内嵌类型，故给 UI 一条不构造 [VolumeStatus] 的入口。 */
        fun volumeText(volume: Int?, applies: Boolean?): String =
            if (volume == null && applies == null) "未读到"
            else volumeText(VolumeStatus(volume, applies))

        fun volumeText(v: VolumeStatus?): String {
            if (v == null) return "未读到"
            val level = when (v.volume) {
                null -> "电平未读到"
                0 -> "静音 0"
                else -> "${v.volume}"
            }
            val apply = when (v.applies) {
                true -> "混音器生效（本板 AIC3104，活体 UNVERIFIED）"
                false -> "电平已记但混音器未吃"
                null -> "applies 未读到"
            }
            return "$level · $apply"
        }
    }
}
