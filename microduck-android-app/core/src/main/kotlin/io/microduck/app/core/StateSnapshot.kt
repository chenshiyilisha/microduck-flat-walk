package io.microduck.app.core

import com.google.gson.JsonObject

/**
 * `robot.state` 通知帧的安全解析 —— 一手字段来自 fanhao
 * `duck-ipc-proto/src/lib.rs:3721-3800`（`RobotState`）与 `:3982-4020`（`MoveState` /
 * `SafetyState` / `LoopState`）。
 *
 * 🔴🔴 **空数组 ≠ 零**（本文件存在的首要理由，与 [HealthSnapshot] 同源但更狠）：
 *  - `RobotState::velocities` 注释（:3754-3766）：「Empty means *not reported*, which is not
 *    the same as a robot at rest — **a client must not render it as zero velocity**」；
 *  - `RobotState::currents_ma` 注释（:3776-3783）：「empty is *not reported*, never zero load」；
 *  - `LoopState::hz`（:4014-4018）：「Zero until the first window closes」——0 Hz 是
 *    「首个统计窗口未闭合」，**不是**「控制环停了」；
 *  - `MoveState::limited_by`（:3982-3990）：「Empty when the command went through untouched」
 *    ——这里空是「未限幅」，与上面「未上报」语义相反，**不能统一处理**。
 * ⇒ 所有可选量一律 nullable，数组区分 `null`（字段缺失）与 `empty`（明确未上报/无限幅），
 *   UI 渲染 null/empty 为「— 未读到」，**绝不用 0 兜底**。
 *
 * 🔑 为什么同时保留 `requested` 和 `applied`：`RobotState` 类注释（:3723-3726）明写
 * 「**It reports what was refused, not just what happened.** Safety clamps things constantly,
 * and a client watching the robot ignore its command with no explanation cannot tell a bug
 * from a limit.」⇒ 状态面板要显示「命令 vs 实际 + 限幅原因」，只显示实际速度等于掩盖故障。
 *
 * 版本 skew：B 代 API16 与 fanhao API40 的 `RobotState` 字段集不完全相同（lib.rs 明说
 * 逐方法降级），故一律 null-safe、绝不 typed 反序列化。
 */
data class StateSnapshot(
    val t: Double?,
    val policy: String?,
    /** 请求的 [vx, vy, vyaw]；null = 帧里没有该块。 */
    val requested: List<Double>?,
    /** 实际生效的 [vx, vy, vyaw]；null = 帧里没有该块。 */
    val applied: List<Double>?,
    /** 限幅原因；空 = 命令未被限幅（语义是「没有限幅」，不是「没读到」）。 */
    val limitedBy: List<String>,
    /** [neck_pitch, head_pitch, head_yaw, head_roll]，弧度。 */
    val head: List<Double>?,
    val fallen: Boolean?,
    val limp: Boolean?,
    /**
     * `SafetyState.gain: Option<u16>` —— null = 首次写入前，**不是 0**。
     * 一手：`microduck-深挖-官方固件源码与启动语义纠偏-2026-12-02.md` §F5（默认 200，站立态 ×0.8=160）；
     * `microduck-最后一次深挖-gate运行时报告与安全键名纠偏-2026-12-02.md` §4（五项验收要求 gain 非空）。
     */
    val gain: Int?,
    /** `safety.gravity` 三轴；null = 字段缺失，empty = 明确未上报。不据此自己推倾角（两处一手口径不同）。 */
    val gravity: List<Double>?,
    /** 控制环实测速率；0 表示首个窗口未闭合，不是停环。 */
    val loopHz: Double?,
    val missedTicks: Long?,
    /** 舵机电流 mA；null / empty 都表示「未上报」，不是 0 mA。 */
    val currentsMa: List<Double>?,
    val odomYaw: Double?,
    /**
     * 🔴 真数字孪生的关节输入（一手 ft1910 `RobotState`，历史真帧实测 len=15）：
     *  - `joints[15]` 实测关节角，弧度，索引 = JOINT_NAMES/JOINT_IDS 顺序；
     *  - `targets[15]` 命令角（用于画跟踪误差，不是把命令冒充实际）；
     *  - `velocities[15]` rad/s、`t_ns` 单调钟（v36/v24，老 daemon 缺省）。
     * null = 字段缺失（老 daemon 未发），empty = 明确未上报，二者都 ≠ 全 0 静止。
     * 数组长度必须与 JOINT_NAMES 对齐（15），否则按非法帧整帧丢弃该字段，不截断补齐。
     */
    val joints: List<Double>?,
    val targets: List<Double>?,
    val velocities: List<Double>?,
    val tNs: Long?,
    /**
     * 🔴 真数字孪生精确升级：板端 FK 算好的每 body 绝对位姿(v25)。
     * 每项 = [posX,posY,posZ, qw,qx,qy,qz]（pos 米、Hamilton scalar-first），
     * 顺序 = ModelResult::skeleton body tree（板载 alpha 15 body：root + 14 hinge，无喙）。
     * null = 老 daemon 未发该字段(v25 前)/长度≠15；empty 同理 ≠ 静止。
     * 与 [joints] 的区别：joints 是关节角(需本地近似 FK)，skeleton 是板端精确 FK 位姿。
     */
    val skeleton: List<DoubleArray>?,
    /**
     * `MoveState.source`：填 twist 槽的客户端名（hello `client`）。
     * 缺键 = 对方没自报 / 还没人驾驶 / daemon 早于 v60，**不是空字符串驾驶者**。
     * 一手 control.69 lib.rs:5894-5901。
     */
    val moveSource: String? = null,
    /**
     * `RobotState.hearing`。整块缺席 = 没在听（`pet_detect` 关、无麦、或 daemon < v60），
     * **不是** petting=false / noises=0。一手 control.69 lib.rs:5706-5728。
     */
    val hearing: HearingSnapshot? = null,
    /**
     * 嘴关节角，弧度。来自 `joints[9]`（JOINT_NAMES 含 mouth）。
     * joints 缺失或长度≠15 时为 null，绝不填 0。
     */
    val mouthRad: Double? = null,
    /**
     * `RobotState.autonomous`。v60+ 关时 `skip_serializing_if="not"` 会省略该键。
     * null = 缺席或未上报，**不当成开**，也不把缺席画成已确认关。
     * 一手 control.69 lib.rs RobotState.autonomous。
     */
    val autonomous: Boolean? = null,
    val autonomousKeyPresent: Boolean = false,
    /**
     * `SafetyState.picked_up`。官方 serde 缺席 default false；本项目缺席保持 null=未读到，
     * 绝不把「没读到」画成「没被抱起」。
     */
    val pickedUp: Boolean? = null,
    /**
     * `frames.head_imu` 的 FK 位姿（sensor→trunk）。null = frames 或 head_imu 缺席。
     * 官方注释写 BMI088 mount；本板 HAT U12 是 LSM6DSV16X，此位姿不得当成已标定 MOUNT。
     */
    val headImuPos: List<Double>? = null,
    val framesPresent: Boolean = false,
) {
    /** 麦克风块。字段缺席保持 null，不把 serde default 画成有效 0。 */
    data class HearingSnapshot(
        val petting: Boolean?,
        val noises: Int?,
        val voices: Int?,
    )
    /**
     * 是否收到了任何可显示的字段（用于区分「无帧」与「帧里字段都缺」）。
     * 🔴 不能用 `listOfNotNull(...).isNotEmpty()`：`limitedBy` 是空 List（非 null），
     *    会把「一帧全空」误判成「有数据」⇒ 恒真断言。这里逐项显式判非空。
     */
    fun hasAny(): Boolean = t != null || policy != null || requested != null || applied != null ||
        head != null || fallen != null || limp != null || gain != null ||
        !gravity.isNullOrEmpty() || loopHz != null ||
        missedTicks != null || !currentsMa.isNullOrEmpty() || odomYaw != null ||
        !joints.isNullOrEmpty() || !targets.isNullOrEmpty() ||
        !velocities.isNullOrEmpty() || tNs != null || !skeleton.isNullOrEmpty() ||
        limitedBy.isNotEmpty() || moveSource != null || hearing != null || mouthRad != null ||
        autonomous != null || autonomousKeyPresent || pickedUp != null ||
        headImuPos != null || framesPresent

    /** `gain=null` 是「首次写入前」，不是 0 —— UI 必须显示未读到，不能伪装成增益 0。 */
    fun gainText(): String = gain?.let { "$it" } ?: "— 未读到（未写入）"

    /**
     * 只显示一手原始量 `gz` 与模长，不自己推倾角：
     * 项目文档里 `asin(gx/gy)`（`站立与迈步实测作业单` §0.5）与 `acos(-gz/|g|)`（R17 深挖 §3.1）
     * 两种口径并存，App 不做未确认的推导，避免把展示值当判据。
     */
    fun gravityText(): String {
        val g = gravity?.takeIf { it.size >= 3 } ?: return "— 未读到"
        val norm = kotlin.math.sqrt(g[0] * g[0] + g[1] * g[1] + g[2] * g[2])
        // 🔴 一手 lib.rs:4004 `#[serde(default)]`：旧版缺字段静默变成 [0,0,0]。
        //    这不是「零重力」，是没读到 —— 绝不显示成有效读数。
        if (norm < MIN_VALID_GRAVITY_NORM) return "— 未读到（未上报）"
        return "gz=%.3f · |g|=%.3f".format(g[2], norm)
    }

    /** 循环速率：0 是「窗口未闭合」，必须如实说明，不能渲染成 0 Hz 停环。 */
    fun loopText(): String {
        val hz = loopHz ?: return "— 未读到"
        if (hz <= 0.0) return "0 Hz（首个统计窗口未闭合，非停环）"
        return "%.1f Hz".format(hz) + (missedTicks?.let { " · 超时 %d".format(it) } ?: "")
    }

    /** 速度：缺失不写 0。 */
    fun velocityText(): String {
        val r = requested?.takeIf { it.size >= 3 }
        val a = applied?.takeIf { it.size >= 3 }
        if (requested == null && applied == null) return "— 未读到"
        val fmt = { v: List<Double>? -> v?.let { "(%.2f, %.2f, %.2f)".format(it[0], it[1], it[2]) } ?: "—" }
        return buildString {
            append("命令 ").append(fmt(r)).append(" → 实际 ").append(fmt(a))
            if (limitedBy.isNotEmpty()) append("  ⚠ 限幅: ").append(limitedBy.joinToString(","))
            else append("  · 未限幅")
        }
    }

    /** 电流：空数组 = 未上报，绝不显示零负载。 */
    fun currentText(): String {
        val c = currentsMa
        if (c.isNullOrEmpty()) return "— 未上报（非零负载）"
        val max = c.maxOrNull() ?: return "— 未上报（非零负载）"
        val extra = if (c.size != JOINT_COUNT) "（路数≠15，不当成全机）" else ""
        return "峰值 %.0f mA / %d 关节%s".format(max, c.size, extra)
    }

    fun summary(): String = buildString {
        append("策略 ").append(policy ?: "— 未读到")
        append(" · 时间 ").append(t?.let { "%.2f s".format(it) } ?: "—")
        appendLine()
        append("控制环 ").append(loopText())
        appendLine()
        append(velocityText())
        appendLine()
        append("安全 ").append(
            when {
                fallen == null && limp == null -> "— 未读到"
                else -> buildList {
                    fallen?.let { add(if (it) "⚠ 已摔倒" else "站立") }
                    limp?.let { if (it) add("⚠ 已卸力") }
                }.joinToString(" · ").ifEmpty { "正常" }
            },
        )
        appendLine()
        append("头部 ").append(
            head?.takeIf { it.size == 4 }
                ?.let { "[%.2f, %.2f, %.2f, %.2f] rad".format(it[0], it[1], it[2], it[3]) }
                ?: "— 未读到",
        )
        appendLine()
        append("电流 ").append(currentText())
        append(" · 航向 ").append(odomYaw?.let { "%.1f°".format(Math.toDegrees(it)) } ?: "—")
        appendLine()
        append("增益 ").append(gainText())
        append(" · 重力 ").append(gravityText())
        appendLine()
        append("关节 ").append(jointsText())
        appendLine()
        append(extrasText())
    }

    /**
     * 关节角摘要：只报「读到几路 + 峰值绝对角」，不把缺失帧当全 0 静止。
     * 逐关节值交给数字孪生驱动，不在文本面板堆 15 个数字。
     */
    fun jointsText(): String {
        val j = joints
        if (j == null || j.isEmpty()) return "— 未读到（真孪生不可用）"
        val peak = j.maxOf { kotlin.math.abs(it) }
        return "读到 ${j.size}/15 路 · 峰值 ${Math.toDegrees(peak).toInt()}°（实测角，非命令）"
    }

    /** 驾驶源。缺席显示未读到，不写成「无人驾驶」。 */
    fun sourceText(): String = moveSource?.takeIf { it.isNotBlank() } ?: "— 未读到"

    /** 嘴角。joints 未齐时未读到，不把缺席画成 0°。 */
    fun mouthText(): String = mouthRad?.let { "%.0f°".format(Math.toDegrees(it)) } ?: "— 未读到"

    /**
     * 听觉。整块缺席 = 未监听；块在但字段缺 = 该字段未读到。
     * 绝不把缺席渲染成 petting=否 / 0 次。
     */
    fun hearingText(): String {
        val h = hearing ?: return "— 未监听"
        val pet = when (h.petting) {
            true -> "抚摸中"
            false -> "未抚摸"
            null -> "抚摸未读到"
        }
        val noises = h.noises?.let { "噪声 $it" } ?: "噪声未读到"
        val voices = h.voices?.let { "人声 $it" } ?: "人声未读到"
        return "$pet · $noises · $voices"
    }

    fun autonomousText(): String = when {
        autonomous == true -> "开"
        autonomous == false -> "关"
        else -> "未上报（关闭时固件可能省略，不当成开）"
    }

    fun pickedUpText(): String = when (pickedUp) {
        true -> "被抱起"
        false -> "未抱起"
        null -> "未读到"
    }

    /**
     * 头 IMU FK 位姿。官方 frames.head_imu 注释按 BMI088；本板是 LSM6DSV16X，
     * 读到也只标 FK，不当成本板已标定 MOUNT。
     */
    fun headImuText(): String {
        val p = headImuPos?.takeIf { it.size >= 3 }
        if (p != null) {
            return "FK [%.3f, %.3f, %.3f] · 非本板 LSM6 MOUNT".format(p[0], p[1], p[2])
        }
        return if (framesPresent) "FK 未上报" else "— 未读到"
    }

    /** 状态页/HUD 第二行：源、嘴、听、自主、抱起、头 IMU。缺数据保持未读到。 */
    fun extrasText(): String =
        "源 ${sourceText()} · 嘴 ${mouthText()} · 听 ${hearingText()}\n" +
            "自主 ${autonomousText()} · 抱起 ${pickedUpText()} · 头IMU ${headImuText()}"

    companion object {
        /** 一手：直立投影重力约 [0,0,-1]（模长≈1）；[0,0,0] 是 serde default 假值。 */
        const val MIN_VALID_GRAVITY_NORM = 0.5
        /** ft1910 NUM_JOINTS / RobotParts.JOINT_NAMES 长度；关节角数组必须精确等长。 */
        const val JOINT_COUNT = 15

        fun from(o: JsonObject): StateSnapshot = StateSnapshot(
            t = num(o, "t"),
            policy = str(o, "policy"),
            requested = arr(obj(o, "move"), "requested"),
            applied = arr(obj(o, "move"), "applied"),
            limitedBy = strings(obj(o, "move"), "limited_by"),
            head = arr(o, "head"),
            fallen = bool(obj(o, "safety"), "fallen"),
            limp = bool(obj(o, "safety"), "limp"),
            gain = lng(obj(o, "safety"), "gain")?.toInt(),
            gravity = arr(obj(o, "safety"), "gravity"),
            loopHz = num(obj(o, "loop"), "hz"),
            missedTicks = lng(obj(o, "loop"), "missed"),
            currentsMa = arr(o, "currents_ma")?.takeIf { it.isNotEmpty() },
            odomYaw = num(obj(o, "odom"), "yaw"),
            // 关节角长度必须与 15 关节契约一致；不符即视为该字段非法（整字段丢弃），
            // 绝不用 take(15) 截断或补 0 —— 那会把错帧当真值驱动孪生。
            joints = arr(o, "joints")?.takeIf { it.size == JOINT_COUNT },
            targets = arr(o, "targets")?.takeIf { it.size == JOINT_COUNT },
            velocities = arr(o, "velocities")?.takeIf { it.size == JOINT_COUNT },
            tNs = lng(o, "t_ns"),
            skeleton = poses(o, "skeleton"),
            moveSource = str(obj(o, "move"), "source")?.takeIf { it.isNotBlank() },
            hearing = hearingOf(o),
            mouthRad = arr(o, "joints")?.takeIf { it.size == JOINT_COUNT }?.get(MOUTH_INDEX),
            autonomous = bool(o, "autonomous"),
            autonomousKeyPresent = o.has("autonomous") &&
                o.get("autonomous").isJsonPrimitive &&
                o.get("autonomous").asJsonPrimitive.isBoolean,
            pickedUp = bool(obj(o, "safety"), "picked_up"),
            headImuPos = arr(obj(obj(o, "frames"), "head_imu"), "pos")?.takeIf { it.size >= 3 },
            framesPresent = obj(o, "frames") != null,
        )

        /** JOINT_NAMES 中 mouth 的下标（RobotParts.JOINT_NAMES[9]）。 */
        const val MOUTH_INDEX = 9

        /** hearing 整块缺席返回 null；空对象不当成「全 0 安静」。 */
        private fun hearingOf(o: JsonObject): HearingSnapshot? {
            val h = obj(o, "hearing") ?: return null
            return HearingSnapshot(
                petting = bool(h, "petting"),
                noises = lng(h, "noises")?.toInt(),
                voices = lng(h, "voices")?.toInt(),
            )
        }

        /**
         * 解析 `skeleton: [{pos:[3],quat:[4]}, ...]`。长度必须精确 15（板载 alpha body 树），
         * 每项 pos/quat 拼成 DoubleArray(7)；任何一项结构非法 ⇒ 整字段 null（不部分应用）。
         * 用 Gson JsonElement 手工取数，不 typed 反序列化（版本 skew null-safe 约定）。
         */
        private fun poses(o: JsonObject, key: String): List<DoubleArray>? = try {
            val ja = o.getAsJsonArray(key)?.takeIf { !it.isJsonNull } ?: return null
            if (ja.size() != SKELETON_BODY_COUNT) return null
            val out = ArrayList<DoubleArray>(ja.size())
            for (e in ja) {
                if (!e.isJsonObject) return null
                val ob = e.asJsonObject
                val pos = ob.getAsJsonArray("pos") ?: return null
                val q = ob.getAsJsonArray("quat") ?: return null
                if (pos.size() != 3 || q.size() != 4) return null
                val v = DoubleArray(7)
                for (k in 0 until 3) {
                    val p = pos[k]
                    if (!p.isJsonPrimitive) return null
                    v[k] = p.asDouble
                }
                for (k in 0 until 4) {
                    val qe = q[k]
                    if (!qe.isJsonPrimitive) return null
                    v[3 + k] = qe.asDouble
                }
                if (v.any { !it.isFinite() }) return null
                out += v
            }
            out
        } catch (_: Exception) { null }

        /** 板载 alpha body 树数量（一手 lib.rs::ModelResult::skeleton，历史真帧实测 len=15）。 */
        const val SKELETON_BODY_COUNT = 15

        private fun obj(o: JsonObject?, key: String): JsonObject? = try {
            o?.get(key)?.takeIf { it.isJsonObject }?.asJsonObject
        } catch (_: Exception) { null }

        private fun primitive(o: JsonObject?, key: String) = try {
            o?.get(key)?.takeIf { it.isJsonPrimitive && !it.isJsonNull }
        } catch (_: Exception) { null }

        private fun str(o: JsonObject?, key: String): String? = try {
            primitive(o, key)?.asString
        } catch (_: Exception) { null }

        private fun num(o: JsonObject?, key: String): Double? = try {
            primitive(o, key)?.asDouble
        } catch (_: Exception) { null }

        private fun lng(o: JsonObject?, key: String): Long? = try {
            primitive(o, key)?.asLong
        } catch (_: Exception) { null }

        private fun bool(o: JsonObject?, key: String): Boolean? = try {
            primitive(o, key)?.asBoolean
        } catch (_: Exception) { null }

        /** null = 字段缺失；empty = 明确未上报。两者都不许当 0 用。 */
        private fun arr(o: JsonObject?, key: String): List<Double>? = try {
            o?.getAsJsonArray(key)?.takeIf { !it.isJsonNull }?.mapNotNull { e ->
                e.takeIf { it.isJsonPrimitive }?.asDouble
            }
        } catch (_: Exception) { null }

        private fun strings(o: JsonObject?, key: String): List<String> = try {
            o?.getAsJsonArray(key)?.mapNotNull { e ->
                e.takeIf { it.isJsonPrimitive }?.asString
            } ?: emptyList()
        } catch (_: Exception) { emptyList() }
    }
}
