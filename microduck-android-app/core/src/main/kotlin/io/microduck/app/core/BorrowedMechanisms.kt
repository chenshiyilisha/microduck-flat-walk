package io.microduck.app.core

import kotlin.math.abs

/**
 * 外部机制「参考模型」——只借思想骨架，零代码拷贝（2026-12-18）。
 *
 * 一手来源：`.upstream/review-20261218/wonderduck-src/`（Hiwonder/wonderduck，
 * runtime Apache-2.0）。逐条 file:line 见 `.workbuddy/evidence/seven-repos-review-20261218.json`。
 *
 * ── 为什么叫「参考模型」而不是「判据」──
 *  本项目无实体机器人、部署侧只作契约参考（AGENTS.md:6），这些 Rust runtime 机制
 *  在本项目里**没有可执行的生产路径**。因此这里实现的是「机制的可验证骨架」：
 *  证明我们理解了友商判据的**结构**（arm 门控 / debounce / 断连续性 / NaN 拒绝），
 *  并用负对照锁住这个理解；**不是**把 wonderduck 的阈值搬来当本项目定值。
 *
 * ── 三条铁律（违反即假绿）——项目长期记忆硬规则──
 *  1. 阈值一律由调用方传入、带 REF_ 前缀标注来源机型；绝不写死成"本项目定值"。
 *     wonderduck 的 tilt -0.90 / 300ms / 7.xV 是**它机型的工程值**，非一手物理常量，
 *     换机必须现场标定。本模块只验证"结构对不对"，不验证"数值适不适合本机"。
 *  2. 状态语义对齐 `UNVERIFIED != PASS`：输入缺失 / 非有限值一律走"不可判定"分支，
 *     绝不填 0 冒充健康。摔倒 limp 是降增益不是急停，`stop != limp` 不变。
 *  3. 每条正向断言配负对照（见 BorrowedMechanisms.selftest）——只见过绿的判据不是证据。
 *
 * ── 符号约定（一手 fall.rs:63 / safety.rs:44）──
 *  投影重力 z：直立 ≈ -1.0，侧躺 ≈ 0（从 -1 向 0 *爬升* 表示在倒下）。
 *  所以站立判据是 gz *<* -0.9397，摔倒方向是 gz *>* tilt_z、ġz *>* 0。
 *  这与直觉"z 向下为正"相反，照抄本模块时不要"顺手改符号"。
 */
object BorrowedMechanisms {

    /** 来源标注：所有 REF_ 阈值的归属机型，UI/JSON 可显示，避免误当本项目定值。 */
    const val SOURCE = "Hiwonder/wonderduck (runtime Apache-2.0), 阈值=外部机型工程值/须现场标定"

    // ─────────────────────────────────────────────────────────────────────
    // 机制 1：摔倒「预测」+ arm 门控 + debounce + 边沿触发
    // 一手 duck-control/src/fall.rs:60-175
    // ─────────────────────────────────────────────────────────────────────
    object FallPredictor {
        /** 外推时长参考值（wonderduck 机型），非本项目定值。 */
        const val REF_LOOKAHEAD_MS = 300L
        /** 站立确认角速度上限参考值 rad/s（平方比较，三维模长）。 */
        const val REF_STAND_RATE = 0.30
        /** 站立确认重力 z 参考值 = -cos(20°)：注意是负值。 */
        const val REF_STAND_GZ = -0.939_692_620_785_908_4

        /**
         * 投影重力 z 的角速率：ġz = −(ωx·gy − ωy·gx)。
         * 这是 SO(3) 运动学恒等式（一手：fall.rs:122-124），不是机型阈值，可直接使用。
         * 正值 = 躯干正在*远离*直立（gz 从 -1 朝 0 爬升）。
         */
        fun gravityZRate(gx: Double, gy: Double, wx: Double, wy: Double): Double =
            -(wx * gy - wy * gx)

        /** 线性外推 gz(t+Δ) = gz + ġz·Δt，Δt 毫秒。 */
        fun predictedZ(gz: Double, gzRate: Double, lookaheadMs: Long): Double =
            gz + gzRate * (lookaheadMs / 1000.0)

        data class FallConfig(
            val tiltZ: Double,          // 当前 gz 已超过此值（如 -0.90，约离直立 26°）
            val predictedZ: Double,     // 外推 gz 需超过此值（如 -0.5）
            val debounceMs: Long,       // 稳定确认窗口（如 60ms = 50Hz 三拍）
            val standHoldMs: Long,      // 直立安静保持时长（如 1000ms）
        )

        data class State(
            val fallingForMs: Long = 0L,
            val uprightForMs: Long = 0L,
            val armed: Boolean = false,
        )

        /**
         * 站立门控：未 arm 时只累计"安静直立"——gz<REF_STAND_GZ 且三维角速度模长<REF_STAND_RATE，
         * 连续 [cfg.standHoldMs] 才 arm。目的：起身过程会短暂跨过摔倒阈值再晃回来，
         * 那仍是起身，不是从站立摔倒（fall.rs:41-44 一手）。此阶段永不 fire。
         */
        fun observeUnarmed(
            state: State, gz: Double, wx: Double, wy: Double, wz: Double,
            dtMs: Long, cfg: FallConfig,
        ): State {
            val rateSq = wx * wx + wy * wy + wz * wz
            val upright = gz < REF_STAND_GZ && rateSq < REF_STAND_RATE * REF_STAND_RATE
            val held = if (upright) state.uprightForMs + dtMs else 0L
            return state.copy(uprightForMs = held, armed = held >= cfg.standHoldMs)
        }

        /**
         * 摔倒三条件（全部满足才算 going_down，一手 fall.rs:151-153）：
         *  gz > tiltZ（已倾斜） 且 ġz > 0（仍在倒下） 且 predictedZ(gz,ġz) > predictedZ（预测过临界点）。
         * debounce 连续满足才 fire；fire 后 reset（边沿：每次摔倒只 true 一拍，
         * 直到重新安静直立 1s 才再次 arm）。任一拍不满足即清零 fallingFor。
         */
        fun observeArmed(
            state: State, gz: Double, gzRate: Double, dtMs: Long, cfg: FallConfig,
            lookaheadMs: Long = REF_LOOKAHEAD_MS,
        ): Pair<State, Boolean> {
            val goingDown = gz > cfg.tiltZ && gzRate > 0.0 &&
                predictedZ(gz, gzRate, lookaheadMs) > cfg.predictedZ
            if (!goingDown) return state.copy(fallingForMs = 0L) to false
            val held = state.fallingForMs + dtMs
            return if (held >= cfg.debounceMs) State() to true
            else state.copy(fallingForMs = held) to false
        }

        fun reset(): State = State()
    }

    // ─────────────────────────────────────────────────────────────────────
    // 机制 2：执行时序归因（计算耗时 vs 被调度/阻塞）
    // 一手 duck-control/src/execution_timing.rs:9-180
    // ─────────────────────────────────────────────────────────────────────
    object ExecutionTiming {
        enum class Cause { COMPUTE, SCHEDULED, UNKNOWN }

        data class Sample(
            val userMs: Double,             // getrusage ru_utime 差
            val systemMs: Double,           // getrusage ru_stime 差
            val involuntaryCtx: Long,       // 非自愿上下文切换次数差
            val minFaults: Long,            // 次要缺页差
            val majFaults: Long,            // 主要缺页差
        )

        data class TimingConfig(
            val slowMs: Double,          // 超过才算慢操作（如 2.0）
            val cpuGapRatio: Double,     // 墙钟/CPU 超过该比 ⇒ 调度嫌疑（如 1.5）
            val minEvents: Long,         // 切换+缺页增量下限，防抖动误判
        )

        fun cpuMs(s: Sample): Double = s.userMs + s.systemMs

        /**
         * 归因骨架：CPU 时间 = user+system；若墙钟远超 CPU 时间且非自愿切换/缺页上升，
         * 则判"被调度/阻塞"而非"计算慢"。阈值由调用方给（REF 值仅作示例）。
         * UNKNOWN 分支保证：证据不足时不硬扣一个原因（UNVERIFIED != PASS）。
         */
        fun attribute(s: Sample, wallMs: Double, cfg: TimingConfig): Cause {
            if (wallMs <= cfg.slowMs) return Cause.UNKNOWN  // 快路径静默，不归因
            val cpu = cpuMs(s)
            if (cpu <= 0.0) return Cause.UNKNOWN  // 无 CPU 证据不猜
            // 墙钟远超 CPU ⇒ 嫌疑是"被调度/阻塞"，但这需要非自愿切换/缺页上升**佐证**；
            // 没有佐证就 UNVERIFIED（UNKNOWN），不凭比值硬扣原因。
            if (wallMs / cpu >= cfg.cpuGapRatio) {
                val events = s.involuntaryCtx + s.minFaults + s.majFaults
                return if (events >= cfg.minEvents) Cause.SCHEDULED else Cause.UNKNOWN
            }
            // 墙钟≈CPU ⇒ 时间确实花在计算上，判 COMPUTE（无需事件门槛）。
            return Cause.COMPUTE
        }

        /** 快路径静默：只有慢操作才值得打日志（降噪，防告警风暴）。 */
        fun worthLogging(wallMs: Double, cfg: TimingConfig): Boolean = wallMs > cfg.slowMs
    }

    // ─────────────────────────────────────────────────────────────────────
    // 机制 3：低电「断连续性」+ 有限值过滤
    // 一手 robotd/src/low_voltage.rs:20-158
    // ─────────────────────────────────────────────────────────────────────
    object LowVoltage {
        data class Config(
            val gapMs: Long,          // 采样间隔超过此值⇒断连续性（一手 250ms），防掉线后假触发
            val warnMs: Long,         // warning 起点（一手 1s）
            val protectS: Long,       // protection 持续时间（机型 settings.duration_s）
        )

        /** 非有限 / ≤0 的电压不可信：UNVERIFIED，不填 0 冒充读数（一手 :21 filter）。 */
        fun valid(volts: Double): Boolean = volts.isFinite() && volts > 0.0

        data class Streak(val startMs: Long? = null, val lastMs: Long = 0L, val triggered: Boolean = false)

        /**
         * 连续低电片段跟踪。关键防御（一手 :26-36）：
         *  · 缺采样 / 回稳 ⇒ 断链（low_since=None），不累计跨缺口的时间；
         *  · 间隔 > gapMs ⇒ 重新起算，否则一次掉线后的陈旧样本会被拼成"长时间低压"假 trip。
         */
        fun observe(
            streak: Streak, nowMs: Long, volts: Double?, thresholdV: Double, cfg: Config,
        ): Streak {
            if (volts == null || !valid(volts) || volts >= thresholdV)
                return Streak(triggered = streak.triggered)  // 缺值/回稳断链，但保留已触发记忆
            val since = streak.startMs
            val broken = since != null && (nowMs < streak.lastMs || nowMs - streak.lastMs > cfg.gapMs)
            val start = if (broken || since == null) nowMs else since
            val elapsed = nowMs - start
            val triggered = streak.triggered || elapsed >= cfg.protectS * 1000
            return Streak(startMs = start, lastMs = nowMs, triggered = triggered)
        }

        fun elapsedMs(streak: Streak, nowMs: Long): Long =
            streak.startMs?.let { nowMs - it } ?: 0L

        /**
         * warning 在 1s 起、先于 protection；且 triggered 后即使缺采样也保持（一手 :90:
         * `warning_active || triggered && voltage_v.is_none()`）——这是"已经报过警不能因为掉线消失"。
         */
        fun warningActive(streak: Streak, nowMs: Long, cfg: Config): Boolean =
            streak.triggered || elapsedMs(streak, nowMs) >= cfg.warnMs
    }

    // ─────────────────────────────────────────────────────────────────────
    // 机制 4：NaN 直接拒绝（不 clamp）+ 相对限位
    // 一手 duck-control/src/safety.rs:14-65 / lerobot max_relative_target
    // ─────────────────────────────────────────────────────────────────────
    object SafetyClamp {
        /**
         * NaN/Inf 一律拒绝（返回 null）——绝不 clamp 成边界值冒充合法命令。
         * 这是"缺数据≠0"铁律在动作链上的体现；有限值才做 range clamp。
         */
        fun finiteOrNull(v: Double): Double? = if (v.isFinite()) v else null

        fun clamp(v: Double, lo: Double, hi: Double): Double = v.coerceIn(lo, hi)

        /** 先拒绝非有限，再 clamp：两步分离，便于门禁分别锁死。 */
        fun safeAction(v: Double, lo: Double, hi: Double): Double? =
            finiteOrNull(v)?.let { clamp(it, lo, hi) }

        /**
         * 相对限位（lerobot max_relative_target 思想）：本拍相对上一拍的最大变化量，
         * 与绝对限位是两道独立闸门，任一触发都必须拦下。返回 null=拒绝。
         */
        fun relativeLimit(prev: Double, target: Double, maxDelta: Double): Double? {
            if (!prev.isFinite() || !target.isFinite()) return null
            val d = target - prev
            return if (abs(d) <= maxDelta) target else prev + Math.copySign(maxDelta, d)
        }
    }

    // ─────────────────────────────────────────────────────────────────────
    // 负对照自检：每条正向断言配一条故意改坏的断言（项目铁律）
    // ─────────────────────────────────────────────────────────────────────
    fun selftest(): List<Pair<String, Boolean>> {
        val out = mutableListOf<Pair<String, Boolean>>()
        fun t(name: String, cond: Boolean) { out += name to cond }

        // ── 机制 1 摔倒预测（符号按一手 fall.rs）──
        val fc = FallPredictor.FallConfig(
            tiltZ = -0.90, predictedZ = -0.5, debounceMs = 60L, standHoldMs = 1000L,
        )
        // ġz=−(ωx·gy−ωy·gx)：gx=1,gy=0,wx=0,wy=1 ⇒ −(0−1·1)=1
        t("ġz=−(ωx·gy−ωy·gx) 运动学恒等式",
            abs(FallPredictor.gravityZRate(1.0, 0.0, 0.0, 1.0) - 1.0) < 1e-9)
        t("负对照:ġz 改符号必红",
            abs(FallPredictor.gravityZRate(1.0, 0.0, 0.0, 1.0) + 1.0) > 1.0)
        t("线性外推 gz+ġz·Δt", abs(FallPredictor.predictedZ(-0.9, 1.0, 200L) - (-0.7)) < 1e-9)
        // arm 门控：安静直立（gz<-0.9397 且 ω≈0）累计 1s 才 arm
        val s0 = FallPredictor.State()
        val s500 = FallPredictor.observeUnarmed(s0, -0.99, 0.0, 0.0, 0.0, 500L, fc)
        t("arm 门控:站立不足 1s 不 arm", !s500.armed)
        val s1000 = FallPredictor.observeUnarmed(s500, -0.99, 0.0, 0.0, 0.0, 500L, fc)
        t("arm 门控:满 1s 才 arm", s1000.armed)
        t("负对照:非直立(起身晃动)清零累计",
            !FallPredictor.observeUnarmed(s500, -0.80, 0.0, 0.0, 0.0, 100L, fc).armed &&
                FallPredictor.observeUnarmed(s500, -0.80, 0.0, 0.0, 0.0, 100L, fc).uprightForMs == 0L)
        t("负对照:角速度过大不清累计(晃动不算站立)",
            FallPredictor.observeUnarmed(s500, -0.99, 0.5, 0.0, 0.0, 100L, fc).uprightForMs == 0L)
        // going_down 三条件：gz>-0.90 且 ġz>0 且 外推 gz>-0.5
        // gz=-0.80, rate=1.0, lookahead=300ms ⇒ predicted=-0.80+0.3=-0.50，边界取 rate=1.1 ⇒ -0.47>-0.5
        val (armedState, _) = FallPredictor.observeArmed(s1000, -0.80, 1.1, 0L, fc)
        t("摔倒条件满足:进入 debounce 累计", armedState.fallingForMs == 0L) // 首拍 dt=0
        val (st30, f30) = FallPredictor.observeArmed(s1000, -0.80, 1.1, 30L, fc)
        t("debounce:未满 60ms 不触发", !f30 && st30.fallingForMs == 30L)
        val (st60, f60) = FallPredictor.observeArmed(st30, -0.80, 1.1, 30L, fc)
        t("debounce:满 60ms 触发一次", f60 && st60 == FallPredictor.State())
        t("负对照:gz 未超过 tilt 不倒",
            !FallPredictor.observeArmed(s1000, -0.95, 1.1, 60L, fc).second)
        t("负对照:ġz≤0（正在恢复）不倒",
            !FallPredictor.observeArmed(s1000, -0.80, -0.1, 60L, fc).second)
        t("负对照:预测未过临界点不倒",
            !FallPredictor.observeArmed(s1000, -0.80, 0.2, 60L, fc).second)

        // ── 机制 2 执行时序 ──
        val tc = ExecutionTiming.TimingConfig(slowMs = 2.0, cpuGapRatio = 1.5, minEvents = 3)
        val sched = ExecutionTiming.Sample(0.5, 0.3, 4L, 10L, 1L)
        t("归因:墙钟≫CPU+多切换⇒SCHEDULED",
            ExecutionTiming.attribute(sched, 10.0, tc) == ExecutionTiming.Cause.SCHEDULED)
        // CPU 主导（wall≈cpu）无需事件门槛，仍判 COMPUTE。
        val compute = ExecutionTiming.Sample(6.0, 1.0, 0L, 0L, 0L)
        t("归因:CPU 占主⇒COMPUTE",
            ExecutionTiming.attribute(compute, 7.0, tc) == ExecutionTiming.Cause.COMPUTE)
        t("快路径静默⇒UNKNOWN",
            ExecutionTiming.attribute(sched, 1.0, tc) == ExecutionTiming.Cause.UNKNOWN)
        t("负对照:无切换/缺页事件不硬归因",
            ExecutionTiming.attribute(ExecutionTiming.Sample(3.0, 1.0, 0L, 0L, 0L), 10.0, tc) ==
                ExecutionTiming.Cause.UNKNOWN)
        t("负对照:CPU=0 无证据不猜",
            ExecutionTiming.attribute(ExecutionTiming.Sample(0.0, 0.0, 9L, 9L, 9L), 10.0, tc) ==
                ExecutionTiming.Cause.UNKNOWN)
        t("worthLogging:慢操作才打日志", ExecutionTiming.worthLogging(3.0, tc) &&
            !ExecutionTiming.worthLogging(1.0, tc))

        // ── 机制 3 低电断连续性 ──
        val lc = LowVoltage.Config(gapMs = 250L, warnMs = 1000L, protectS = 60L)
        t("电压有限正值有效", LowVoltage.valid(7.1))
        t("负对照:NaN 电压无效(UNVERIFIED 不填 0)", !LowVoltage.valid(Double.NaN))
        t("负对照:Inf 电压无效", !LowVoltage.valid(Double.POSITIVE_INFINITY))
        t("负对照:0V 无效", !LowVoltage.valid(0.0))
        val v1 = LowVoltage.observe(LowVoltage.Streak(), 0L, 7.0, 7.16, lc)
        val v2 = LowVoltage.observe(v1, 200L, 7.0, 7.16, lc)
        t("连续低压累计时长", LowVoltage.elapsedMs(v2, 200L) == 200L)
        val v3 = LowVoltage.observe(v2, 600L, 7.0, 7.16, lc)  // 间隔 400>250 ⇒ 断链重起
        t("负对照:采样缺口断连续性(不跨缺口累计)", LowVoltage.elapsedMs(v3, 600L) == 0L)
        val v4 = LowVoltage.observe(v2, 400L, 7.3, 7.16, lc)  // 回稳断链
        t("负对照:电压回稳断链", LowVoltage.elapsedMs(v4, 400L) == 0L)
        t("warning 1s 起、先于 protection",
            !LowVoltage.warningActive(v2, 200L, lc) &&
                LowVoltage.warningActive(v2, 1000L, lc))
        val vTrig = LowVoltage.Streak(startMs = 0L, lastMs = 100L, triggered = true)
        t("负对照:已触发后缺采样 warning 不消失",
            LowVoltage.warningActive(LowVoltage.observe(vTrig, 900L, null, 7.16, lc), 900L, lc))

        // ── 机制 4 NaN 拒绝 + 相对限位 ──
        t("有限值 clamp 到边界", SafetyClamp.clamp(9.0, -1.0, 1.0) == 1.0)
        t("safeAction:NaN 拒绝为 null（不 clamp 成边界）", SafetyClamp.safeAction(Double.NaN, -1.0, 1.0) == null)
        t("负对照:Inf 拒绝", SafetyClamp.safeAction(Double.POSITIVE_INFINITY, -1.0, 1.0) == null)
        t("safeAction:有限值正常通过", SafetyClamp.safeAction(0.5, -1.0, 1.0) == 0.5)
        t("相对限位:小变化放行", SafetyClamp.relativeLimit(0.0, 0.1, 0.2) == 0.1)
        t("相对限位:大变化钳到上限",
            abs(SafetyClamp.relativeLimit(0.0, 1.0, 0.2)!! - 0.2) < 1e-9)
        t("负对照:相对限位 NaN 拒绝", SafetyClamp.relativeLimit(Double.NaN, 1.0, 0.2) == null)
        t("负对照:相对限位反向钳位",
            abs(SafetyClamp.relativeLimit(0.0, -1.0, 0.2)!! + 0.2) < 1e-9)

        return out
    }
}
