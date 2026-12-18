package io.microduck.app.core

import kotlin.math.abs

/**
 * 自动起身机制「参考模型」· 一手深研落地（2026-12-18）。
 *
 * ── 来源与性质 ──
 *  来自 `docs/active/microduck-自动站起来深研-一手机制与本项目落地-2026-12-18.md`：
 *   A 跨 plant 诚实口径：官方 velstand 恢复率是 xl330 + rough+backlash 仿真数字；
 *     本板是 hd1910，不得跨 plant 宣称 92%。
 *   B up-for-a-while 判据：autod `getup.rs` 的 hold=1s —— fallen=false 连续 ≥1s
 *     才算起身成功；单帧 upright 是回弹，不是成功。
 *   C 自愈看门狗：autod `getup.rs` 的 timeout5s → cut2s → 归位再试 → 放弃，
 *     Verdict{Waiting/GotUp/Reset/GaveUp} 是 stress-test 验证过的兜底模式。
 *   D 蒸馏门控与课程：TurinTech PR#54（未合并、仅仿真）低角速度才克隆 stand expert；
 *     官方 standup cfg 四姿态 reset，face-up 由课程后期引入。
 *
 * ── 三条铁律（与前两轮借鉴模型完全一致）──
 *  1. 阈值由调用方传入；REF_ 常量是外部工程值，须现场标定，非本项目定值。
 *  2. `UNVERIFIED != PASS`：输入缺失/乱序/非有限一律判「不可判定」，不填 0 冒充实测。
 *  3. 每条正向断言配负对照（selftest），只见过绿的判据不是证据。
 *
 * ── 一手证据 ──
 *  `.workbuddy/evidence/autonomous-getup-deep-dive-20261218.json`
 *  官方源码：safety.rs / fall.rs / policy.rs（v0.15.1）、
 *  microduck_standup_env_cfg.py:704-718、distill.py（git 5cb94ac）。
 *
 * ⛔ 本模块不接生产路径（无实体机器人、无板端写），只做「机制骨架理解」的可验证证明。
 */
object GetUpMechanisms {

    const val SOURCE =
        "一手深研：官方 safety.rs/fall.rs/policy.rs(v0.15.1) + standup_env_cfg:704-718 + " +
            "distill.py(5cb94ac) + autod getup.rs + TurinTech PR#54(未合并/仅仿真) " +
            "（REF_ 阈值=外部工程值/须现场标定；跨 plant 数字不得互认）"

    // REF_ 前缀 = 外部机型工程值，调用方可覆盖，绝不冒充本项目定值。
    const val REF_HOLD_MS = 1_000L
    const val REF_TIMEOUT_MS = 5_000L
    const val REF_CUT_MS = 2_000L
    const val REF_MAX_ATTEMPTS = 2
    const val REF_GATE_TILT_DEG = 35.0
    const val REF_ANGLERATE_CEILING = 3.0

    // ═════════════════════════════════════════════════════════════════════
    // A 跨 plant 诚实口径
    // ═════════════════════════════════════════════════════════════════════

    enum class Plant { XL330_SIM, HD1910_BOARD, UNKNOWN }

    data class RecoveryClaim(val source: Plant, val rate: Double)

    /**
     * 声称某 plant 的恢复率：只有「来源 plant == 目标 plant」且数值有效才放行。
     * 跨 plant（xl330 仿真 → hd1910 真板）返回 null —— 不可判定，绝不填数冒充实测。
     */
    fun claimRate(claim: RecoveryClaim?, target: Plant): Double? {
        if (claim == null || claim.source != target || claim.source == Plant.UNKNOWN ||
            target == Plant.UNKNOWN) return null
        val r = claim.rate
        if (!r.isFinite() || r < 0.0 || r > 1.0) return null
        return r
    }

    // ═════════════════════════════════════════════════════════════════════
    // B up-for-a-while 起身判据
    // ═════════════════════════════════════════════════════════════════════

    data class FallSample(val atMs: Long, val fallen: Boolean)

    /**
     * 连续 upright 时长（秒）：从最后一个样本往回走，遇到 fallen=true 或时间倒退即停。
     * 返回 null = 不可判定（无样本 / 时间戳非有限 / 当前样本就是 fallen）。
     */
    fun uprightSeconds(samples: List<FallSample>, nowMs: Long): Double? {
        if (samples.isEmpty() || !nowMs.toDouble().isFinite()) return null
        val ordered = samples.sortedByDescending { it.atMs }
        if (ordered.first().fallen) return 0.0
        var startMs = ordered.first().atMs
        for (i in 1 until ordered.size) {
            val cur = ordered[i]
            if (cur.fallen || cur.atMs > startMs) break
            startMs = cur.atMs
        }
        val span = ordered.first().atMs - startMs
        if (span < 0L || span > nowMs - startMs) return null
        return span / 1000.0
    }

    /**
     * 起身成功 = 连续 fallen=false 覆盖 ≥ holdMs。
     * 单帧 upright（回弹）不算；任一 fallen=true 打断；holdMs 非正拒绝。
     */
    fun upForAWhile(
        samples: List<FallSample>,
        nowMs: Long,
        holdMs: Long = REF_HOLD_MS,
    ): Boolean {
        if (holdMs <= 0L) return false
        val sec = uprightSeconds(samples, nowMs) ?: return false
        return sec * 1000.0 >= holdMs.toDouble()
    }

    // ═════════════════════════════════════════════════════════════════════
    // C 自愈看门狗（cut → 归位 → 再试 → 放弃）
    // ═════════════════════════════════════════════════════════════════════

    enum class Verdict { WAITING, GOT_UP, RESET, GAVE_UP }

    data class Timing(
        val timeoutMs: Long = REF_TIMEOUT_MS,
        val cutMs: Long = REF_CUT_MS,
        val holdMs: Long = REF_HOLD_MS,
        val maxAttempts: Int = REF_MAX_ATTEMPTS,
    )

    /**
     * 状态转移：WAITING 超时→RESET（先 cut 归位再试）；RESET 后 up-for-a-while→GOT_UP；
     * 次数用尽→GAVE_UP（latch，不再自动重试）。
     * `elapsedMs` 是该 verdict 已进入的时长；非有限/负值一律不推进（不可判定≠继续等）。
     */
    fun advance(
        verdict: Verdict,
        attempts: Int,
        elapsedMs: Long,
        upright: Boolean,
        t: Timing,
    ): Verdict {
        if (elapsedMs < 0L || t.maxAttempts <= 0) return verdict
        return when (verdict) {
            Verdict.GOT_UP, Verdict.GAVE_UP -> verdict
            Verdict.WAITING ->
                if (upright) Verdict.GOT_UP
                else if (elapsedMs >= t.timeoutMs) Verdict.RESET
                else Verdict.WAITING
            Verdict.RESET ->
                if (upright) Verdict.GOT_UP
                else if (attempts + 1 >= t.maxAttempts) Verdict.GAVE_UP
                else Verdict.WAITING
        }
    }

    /** 已用尽次数后不再自动重试（latch 语义，防 limp→pose→误判→limp 死循环）。 */
    fun canAutoRetry(verdict: Verdict, attempts: Int, t: Timing): Boolean =
        verdict != Verdict.GAVE_UP && verdict != Verdict.GOT_UP && attempts < t.maxAttempts

    // ═════════════════════════════════════════════════════════════════════
    // D 蒸馏门控与四姿态课程
    // ═════════════════════════════════════════════════════════════════════

    /**
     * 倒地帧是否用 stand expert 克隆：必须 tilt 超门控 **且** 角速度已降下来。
     * 翻滚中（|ω|≥ceiling）禁止克隆——否则专家标签覆盖 PPO 刚学会的恢复。
     * 输入非有限一律 false（不可判定不标签）。
     */
    fun cloneExpertAllowed(
        tiltDeg: Double,
        angRateRadS: Double,
        gateTiltDeg: Double = REF_GATE_TILT_DEG,
        ceilingRadS: Double = REF_ANGLERATE_CEILING,
    ): Boolean {
        if (!tiltDeg.isFinite() || !angRateRadS.isFinite() ||
            !gateTiltDeg.isFinite() || !ceilingRadS.isFinite()) return false
        return tiltDeg >= gateTiltDeg && abs(angRateRadS) < ceilingRadS
    }

    /** 四姿态起步（face-down / face-up / sitting / standing），顺序固定便于证据对照。 */
    val RESET_POSES = listOf("face_down", "face_up", "sitting", "standing")

    /**
     * 课程权重：face-up 由后期 stage 引入（官方从 0 开始）；早期 stage 只给其余三姿态。
     * stage 非正或 totalStage<=0 返回 null（不可判定）。
     */
    fun poseWeights(stage: Int, totalStage: Int, faceUpFromStage: Int): Map<String, Double>? {
        if (stage <= 0 || totalStage <= 0 || stage > totalStage || faceUpFromStage <= 0) return null
        val faceUp = if (stage >= faceUpFromStage) 1.0 / 4.0 else 0.0
        val rest = if (faceUp > 0.0) 1.0 / 4.0 else 1.0 / 3.0
        return mapOf(
            "face_down" to rest,
            "face_up" to faceUp,
            "sitting" to rest,
            "standing" to rest,
        )
    }

    // ═════════════════════════════════════════════════════════════════════
    // 自检（每条正向配负对照）
    // ═════════════════════════════════════════════════════════════════════

    fun selftest(): List<Pair<String, Boolean>> {
        val out = mutableListOf<Pair<String, Boolean>>()
        fun t(name: String, ok: Boolean) { out += name to ok }

        // A 跨 plant
        val claim = RecoveryClaim(Plant.XL330_SIM, 0.92)
        t("跨plant:同源恢复率放行", claimRate(claim, Plant.XL330_SIM) == 0.92)
        t("负对照:xl330仿真数不得冒充hd1910", claimRate(claim, Plant.HD1910_BOARD) == null)
        t("负对照:UNKNOWN plant 不可判定", claimRate(RecoveryClaim(Plant.UNKNOWN, 0.9), Plant.HD1910_BOARD) == null)
        t("负对照:越界恢复率拒绝", claimRate(RecoveryClaim(Plant.HD1910_BOARD, 1.4), Plant.HD1910_BOARD) == null)

        // B up-for-a-while
        val now = 10_000L
        val held = listOf(FallSample(now, false), FallSample(now - 500, false), FallSample(now - 1100, false))
        t("起身:连续1s upright 算成功", upForAWhile(held, now))
        val single = listOf(FallSample(now, false))
        t("负对照:单帧 upright 是回弹不算", !upForAWhile(single, now))
        val broken = listOf(FallSample(now, false), FallSample(now - 500, true), FallSample(now - 1100, false))
        t("负对照:中间 fallen 打断连续性", !upForAWhile(broken, now))
        t("负对照:当前 fallen 直接 0 秒", uprightSeconds(listOf(FallSample(now, true)), now) == 0.0)
        t("负对照:空样本不可判定", uprightSeconds(emptyList(), now) == null)

        // C 看门狗
        val tmg = Timing()
        t("看门狗:upright 立即 GOT_UP", advance(Verdict.WAITING, 0, 100L, true, tmg) == Verdict.GOT_UP)
        t("看门狗:超时进 RESET", advance(Verdict.WAITING, 0, tmg.timeoutMs, false, tmg) == Verdict.RESET)
        t("看门狗:RESET 后 upright 成功", advance(Verdict.RESET, 1, 100L, true, tmg) == Verdict.GOT_UP)
        t("负对照:次数用尽 GAVE_UP latch", advance(Verdict.RESET, tmg.maxAttempts - 1, 100L, false, tmg) == Verdict.GAVE_UP)
        t("负对照:GAVE_UP 不再自动重试", !canAutoRetry(Verdict.GAVE_UP, 0, tmg))
        t("负对照:非有限时间不推进", advance(Verdict.WAITING, 0, -1L, false, tmg) == Verdict.WAITING)

        // D 蒸馏与课程
        t("蒸馏:低角速度倒地帧才克隆", cloneExpertAllowed(40.0, 1.0))
        t("负对照:翻滚中不克隆", !cloneExpertAllowed(40.0, 4.0))
        t("负对照:未超 tilt 门控不克隆", !cloneExpertAllowed(20.0, 1.0))
        t("负对照:NaN 角速度不可判定", !cloneExpertAllowed(40.0, Double.NaN))
        val early = poseWeights(1, 8, 5)
        val late = poseWeights(6, 8, 5)
        t("课程:face-up 早期概率 0", early?.get("face_up") == 0.0)
        t("课程:face-up 后期引入", late?.get("face_up") == 0.25)
        t("课程:权重和恒为1", abs((late?.values?.sum() ?: 0.0) - 1.0) < 1e-9)
        t("负对照:无效 stage 不可判定", poseWeights(0, 8, 5) == null)
        t("负对照:四姿态顺序固定", RESET_POSES == listOf("face_down", "face_up", "sitting", "standing"))

        return out
    }
}
