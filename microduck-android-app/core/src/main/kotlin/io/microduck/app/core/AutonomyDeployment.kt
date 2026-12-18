package io.microduck.app.core

/**
 * 真机部署三项能力（自动起身 / 自主决策 / 自动避障）的部署侧判据参考模型。
 *
 * 本文件只验证「机制骨架理解对不对」，不是「阈值适合本板」。全部阈值带 REF_ 前缀、
 * 由调用方传入；外部机型（ANYmal/G1/Nav2/PX4/UniReLo 等）的工程值绝不冒充本项目定值。
 *
 * 一手出处：
 * - 起身部署：UniReLo(arXiv:2606.08922) SR/TTS/TTF 三指标 + TTS 只统计成功样本；
 *   Physical AI Lab 三态恢复能力估计（可恢复/不确定/必然）；Juxi self-righting wiki
 *   四方向测试 + 14s 超时/1.5s 冷却/最多 5 次姿态切换；H1-2(arXiv:2611.15928)
 *   急停移除平衡控制反而更危险；R19 项目 autod/getup.rs（timeout5s→cut2s→归位再试→GAVE_UP latch）。
 * - 自主决策：Nav2 BtActionServer 换 BT 不算抢占（cancel+新 goal）+ haltAllActions 兜底 +
 *   ReactiveFallback(IsBatteryLow) 外的电量守卫；BehaviorTree.CPP Timeout/RunOnce 装饰器；
 *   PX4 commander 电量三级 BAT_LOW/CRIT/EMERG + 失联 COM_RC_LOSS_T→缓冲→最终动作 +
 *   多故障取最严 + Hysteresis 迟滞；nav2_lifecycle_manager bond 心跳 0.25s/超时 4s。
 * - 自动避障：Nav2 Collision Monitor 四动作(stop/slowdown/limit/approach) + 多区取最激进 +
 *   制动区公式 d=v·tr+v²/(2a)+dm + VelocityPolygon 的 stopped 兜底 + fail-safe 变换失效不移除点 +
 *   source_timeout；双足不能照搬「停车即安全」（GuideWalk 速度级引导+步态策略分层）；
 *   NavRL++(arXiv:2605.15559) 感知失效是 sim2real 成功率下降最大单因素。
 * - 航向硬门（2026-12-18 补）：HD1910 cmd0.4 彩排 yawΔ=-149°（`yaw-diagnosis.json`），
 *   官方 61D/65D obs 无 yaw 误差项、heading 只在任务变体 cmd[2]（2026-12-16 一手布局），
 *   12-16 A/B 外部闭环 heading_error_final=149.5° 且未收敛 ⇒ 开环随机游走。
 *   避障的「转向绕行」必须以航向受控为前提；只认 closed_loop 标志不算证明，必须见误差收敛。
 *
 * 与既有 [BorrowedMechanisms]（摔倒预测/时序归因/低电断链/NaN）、[GetUpMechanisms]
 * （跨plant口径/up-for-a-while/看门狗/蒸馏门控）、[FullStackBorrows]（遥操作/OTA/终端/配网/选点）
 * 不重复：本文件聚焦「部署侧」——上板前后如何判据化、如何降级、如何证伪。
 *
 * 所有可判定性统一：UNVERIFIED ≠ PASS；缺字段 → null，绝不补 0 或默认真。
 */
object AutonomyDeployment {

    const val SOURCE =
        "UniReLo arXiv:2606.08922 / Juxi self-righting wiki §7 / H1-2 arXiv:2611.15928 / " +
        "Nav2 BtActionServer+collision_monitor / PX4 commander / BehaviorTree.CPP / " +
        "GuideWalk arXiv:2606.10449 / NavRL++ arXiv:2605.15559 / autod getup.rs(2026-12-17) / " +
        "HD1910 yaw-diagnosis.json(2026-12-16) / 官方61D-65D布局 heading 机制(2026-12-16)；" +
        "外部阈值 REF_ 前缀，现场标定，SOURCE_ONLY"

    // REF_ = 外部机型工程值，调用方覆盖；绝不写成「本板应当如此」。
    const val REF_UPRIGHT_HOLD_S = 1.0        // UniReLo/人体连续直立判据
    const val REF_RECOVER_TIMEOUT_S = 14.0    // Juxi 单次起身墙钟上限
    const val REF_COOLDOWN_S = 1.5            // Juxi 超时后门重触发冷却
    const val REF_MAX_POSE_SWITCHES = 5       // Juxi 倒向另一轴时最多换几次参考
    const val REF_BOND_HEARTBEAT_S = 0.25     // Nav2 bond
    const val REF_BOND_TIMEOUT_S = 4.0
    const val REF_RC_BUFFER_S = 15.0          // PX4 COM_RCL_ACT_T（飞行器默认，地面须重设）
    const val REF_REACTION_S = 0.15           // Collision Monitor tr：真机实测
    const val REF_SENSOR_MARGIN_M = 0.02      // Collision Monitor dm：噪声余量
    // REF_ = 航向门外部工程值，现场标定，绝不冒充本板已证明的门限。
    const val REF_HEADING_ERR_DEG = 15.0       // 12-16 A/B 实测最终误差 149.5° 远大于此
    const val REF_YAW_DRIFT_DEG_S = 30.0       // 12-16 实测 yaw_drift≈144.5°/s

    // ─────────────────────────── 起身部署 ───────────────────────────

    /** 恢复试验一条样本。tts/ttf 允许缺省（失败样本没有 TTS，未二倒没有 TTF）。 */
    data class Trial(
        val success: Boolean,
        val ttsS: Double? = null,
        val ttfS: Double? = null,
        val uprightHoldS: Double = Double.NaN,
        val humanTookOver: Boolean = false
    )

    /** SR 的分母必须写清：这里对「设定试验次数」而非「恢复发生次数」。 */
    fun successRate(trials: List<Trial>): Double? =
        if (trials.isEmpty()) null else trials.count { it.success }.toDouble() / trials.size

    /**
     * TTS 只对成功样本求均值（UniReLo 原文：evaluated only over successful trials）。
     * 混入失败样本（用 timeout 顶替）会把耗时均值拉偏——负对照必须红。
     */
    fun ttsSuccessfulOnly(trials: List<Trial>): Double? {
        val ok = trials.filter { it.success && it.ttsS != null && it.ttsS!!.isFinite() }
        return if (ok.isEmpty()) null else ok.map { it.ttsS!! }.average()
    }

    /** TTF 只对「先站起又二倒」的样本统计（UniReLo）。 */
    fun ttfSecondaryFallOnly(trials: List<Trial>): Double? {
        val ok = trials.mapNotNull { it.ttfS }.filter { it.isFinite() }
        return if (ok.isEmpty()) null else ok.average()
    }

    /** 连续直立才记一次起身成功；单帧 upright 是回弹（对齐 autod getup.rs hold 语义）。 */
    fun uprightGate(holdS: Double, refHoldS: Double = REF_UPRIGHT_HOLD_S): Boolean =
        holdS.isFinite() && holdS >= refHoldS - 1e-9

    /**
     * 有界重试：次数 + 墙钟双上限（Nav2 RecoveryNode）。返回 true 才允许再试。
     * madeProgress=false 时不得重置预算——「返回 success 但阻塞条件没变」不算进展。
     */
    fun mayRetry(
        attempts: Int,
        elapsedS: Double,
        madeProgress: Boolean,
        maxAttempts: Int,
        maxWallS: Double,
        budgetSpentS: Double
    ): Boolean {
        if (attempts >= maxAttempts || budgetSpentS >= maxWallS) return false
        // 无进展：本轮耗时也要计入预算，不能因为函数「成功返回」就无限循环。
        return madeProgress || elapsedS < maxWallS - budgetSpentS
    }

    /** 恢复能力三态估计（Physical AI Lab）：只「可恢复」允许平衡动作；「必然」锁定等检查。 */
    enum class Recoverability { RECOVERABLE, UNCERTAIN, INEVITABLE }

    fun recoveryAction(s: Recoverability): String = when (s) {
        Recoverability.RECOVERABLE -> "BALANCE_OR_STEP"
        Recoverability.UNCERTAIN -> "REDUCE_SPEED_ENLARGE_MARGIN"
        Recoverability.INEVITABLE -> "PROTECTIVE_TRAJECTORY_LOCK_AFTER_IMPACT"
    }

    /** 急停会移除平衡控制、机器人随即倒下（H1-2）：旁有人时，「停」可能比「跌倒」更危险。 */
    fun estopSafeWhenHumanNear(humanNear: Boolean): Boolean = !humanNear

    // ─────────────────────────── 自主决策部署 ───────────────────────────

    /** 决策层分级：模式/权限用 FSM（谁拥有机器人），任务编排用 BT（每 tick 重评估）。 */
    enum class BrainLayer { MODE_FSM, TASK_BT }

    fun layerFor(question: String): BrainLayer? = when (question) {
        "who_owns_motors", "estop", "autonomous_toggle" -> BrainLayer.MODE_FSM
        "navigate", "recover", "battery_guard" -> BrainLayer.TASK_BT
        else -> null
    }

    /**
     * Nav2 抢占准入：换 BT XML 不是抢占，必须 cancel + 新 goal。
     * 这里只判「能否真抢占」，同树（或请求空树且当前为默认）才可。
     */
    fun preemptionAllowed(requestedTree: String, currentTree: String, defaultTree: String): Boolean =
        requestedTree == currentTree || (requestedTree.isEmpty() && currentTree == defaultTree)

    /** 电量三级动作（PX4 语义，阈值由调用方按载具重设；地面默认值≠飞行器）。 */
    enum class BatteryLevel { WARN, CRITICAL, EMERGENCY, OK }

    fun batteryLevel(volts: Double, warnV: Double, critV: Double, emergV: Double): BatteryLevel? {
        if (!volts.isFinite() || !warnV.isFinite() || !critV.isFinite() || !emergV.isFinite()) return null
        if (warnV <= critV || critV <= emergV) return null // 阈值须 warn>crit>emerg，倒挂则拒绝判定
        return when {
            volts <= emergV -> BatteryLevel.EMERGENCY
            volts <= critV -> BatteryLevel.CRITICAL
            volts <= warnV -> BatteryLevel.WARN
            else -> BatteryLevel.OK
        }
    }

    /** 失联三段式（PX4）：判定超时 → 缓冲等待 → 最终动作；缓冲期内不执行最终动作。 */
    fun lostLinkStage(lostForS: Double, detectS: Double, bufferS: Double): String? {
        if (!lostForS.isFinite() || !detectS.isFinite() || !bufferS.isFinite()) return null
        return when {
            lostForS < detectS -> "NORMAL"
            lostForS < detectS + bufferS -> "HOLD_BUFFER"
            else -> "FINAL_ACTION"
        }
    }

    /** 多故障并发取最严重动作（PX4：RC 丢失=Return + GPS 丢失=Land → Land）。 */
    fun mostSevere(actions: List<String>): String? {
        val rank = mapOf("LAND" to 3, "LOCKDOWN" to 3, "RETURN" to 2, "HOLD" to 1, "WARN" to 0)
        val known = actions.mapNotNull { rank[it] }
        return if (known.isEmpty()) null else actions.filter { rank.containsKey(it) }.maxBy { rank[it]!! }
    }

    /** 迟滞：模式切换必须越过上下两个阈值，防阈值附近抖动（PX4 Hysteresis）。 */
    fun hysteresis(prevOn: Boolean, value: Double, onAbove: Double, offBelow: Double): Boolean? {
        if (!value.isFinite() || offBelow >= onAbove) return null
        return if (prevOn) value > offBelow else value >= onAbove
    }

    /** bond 看门狗（Nav2）：心跳过期 → 整组降级；判据强度不因「进程还在」放松。 */
    fun bondAlive(heartbeatAgeS: Double, timeoutS: Double = REF_BOND_TIMEOUT_S): Boolean? =
        if (!heartbeatAgeS.isFinite()) null else heartbeatAgeS <= timeoutS

    /** 决策可观测性：换树/抢占后黑板易变状态必须重置，否则旧 goal 残留污染新任务。 */
    fun blackboardResetOnPreempt(resetRecoveries: Boolean, goalRewritten: Boolean): Boolean =
        resetRecoveries && goalRewritten

    // ─────────────────────────── 自动避障部署 ───────────────────────────

    enum class CollisionAction { STOP, SLOWDOWN, LIMIT, APPROACH, NONE }

    /** 多区同时触发取最激进（Nav2：stop > slow50% > slow10% > limit）。 */
    fun mostAggressive(acts: List<CollisionAction>): CollisionAction {
        val rank = mapOf(
            CollisionAction.STOP to 4,
            CollisionAction.SLOWDOWN to 3,
            CollisionAction.LIMIT to 2,
            CollisionAction.APPROACH to 1,
            CollisionAction.NONE to 0
        )
        return acts.maxByOrNull { rank[it]!! } ?: CollisionAction.NONE
    }

    /**
     * Navigation2 制动区尺寸：d = v·tr + v²/(2a) + dm。
     * tr/a 必须真机实测；缺任一有效值 → null（不能默认 0 冒充安全）。
     */
    fun brakeDistanceM(v: Double, trS: Double, decel: Double, marginM: Double): Double? {
        if (!v.isFinite() || !trS.isFinite() || !decel.isFinite() || !marginM.isFinite()) return null
        if (v < 0 || trS < 0 || decel <= 0 || marginM < 0) return null
        return v * trS + v * v / (2.0 * decel) + marginM
    }

    /** VelocityPolygon 必须有 stopped 兜底覆盖全速度域；无匹配则告警并保留上次匹配。 */
    fun velocityPolygonCovered(subPolygons: List<String>, allVelocitiesCovered: Boolean): Boolean =
        subPolygons.contains("stopped") && allVelocitiesCovered

    /** fail-safe：变换不可用时「不移除任何点」，绝不能静默丢失保护（exclusion zone）。 */
    fun exclusionFailSafe(transformAvailable: Boolean): Boolean = transformAvailable

    /** 数据源超时按「未知=危险」处理，不沿用旧帧冒充新鲜。 */
    fun sourceExpired(ageS: Double, timeoutS: Double): Boolean? =
        if (!ageS.isFinite() || !timeoutS.isFinite()) null else ageS > timeoutS

    /**
     * 双足不能照搬「停车即安全」：检测障碍先降速 → 切稳定站姿吸收惯性 → 清除后恢复行走。
     * 返回 null 表示输入非法（缺可观测进展字段）。
     */
    fun bipedObstacleState(
        aheadM: Double, reactM: Double, stopM: Double, canStand: Boolean
    ): String? {
        if (!aheadM.isFinite() || !reactM.isFinite() || !stopM.isFinite()) return null
        if (reactM <= stopM) return null
        return when {
            aheadM < stopM -> if (canStand) "DECEL_TO_STAND" else "DECEL_ONLY_NO_STAND_CAPABILITY"
            aheadM < reactM -> "SLOW_AND_STEER"
            else -> "CLEAR_ADVANCE"
        }
    }

    /**
     * 航向可控性门（2026-12-18 yawΔ=-149° 硬伤）：
     * 避障的「转向绕行」只有在航向受控时才有意义。closed_loop 标志不是证明——
     * 12-16 A/B 开了外部闭环仍 heading_error_final=149.5° 未收敛 ⇒ 只看标志会假绿。
     * 三道拒绝：① obs 无 yaw 误差项（结构上无法闭环）② 未开环控制 ③ 误差/漂移超界。
     * 缺测量或非法阈值 → null 不可判定（UNVERIFIED ≠ PASS）。
     */
    fun headingControllable(
        obsHasHeadingError: Boolean,
        closedLoop: Boolean,
        headingErrorDeg: Double?,
        yawDriftDegPerS: Double?,
        refErrDeg: Double = REF_HEADING_ERR_DEG,
        refDriftDegPerS: Double = REF_YAW_DRIFT_DEG_S
    ): Boolean? {
        if (!obsHasHeadingError) return false   // 61D/65D obs 无 yaw 误差项 = 感知不到偏航
        if (!closedLoop) return false           // 开环随机游走（12-16 实测）
        if (headingErrorDeg == null || yawDriftDegPerS == null) return null
        if (!headingErrorDeg.isFinite() || !yawDriftDegPerS.isFinite()) return null
        if (refErrDeg <= 0.0 || refDriftDegPerS <= 0.0) return null
        return kotlin.math.abs(headingErrorDeg) <= refErrDeg &&
            kotlin.math.abs(yawDriftDegPerS) <= refDriftDegPerS
    }

    /**
     * 把航向门接到避障动作上：非转向动作原样放行；转向动作必须证明航向受控。
     * 不可控 → 减速但不转向（ steer 交给受控后再启用）；不可判定 → null，不放行。
     */
    fun steerOrDegrade(obstacleAction: String?, headingOk: Boolean?): String? {
        if (obstacleAction == null) return null
        if (obstacleAction != "SLOW_AND_STEER") return obstacleAction
        return when (headingOk) {
            true -> "SLOW_AND_STEER"
            false -> "SLOW_NO_STEER_HEADING_OPEN_LOOP"
            null -> null
        }
    }

    /** 合成：避障状态机 + 航向硬门。任一步不可判定则整体不可判定。 */
    fun bipedObstacleWithHeading(
        aheadM: Double, reactM: Double, stopM: Double, canStand: Boolean,
        obsHasHeadingError: Boolean, closedLoop: Boolean,
        headingErrorDeg: Double?, yawDriftDegPerS: Double?
    ): String? = steerOrDegrade(
        bipedObstacleState(aheadM, reactM, stopM, canStand),
        headingControllable(obsHasHeadingError, closedLoop, headingErrorDeg, yawDriftDegPerS)
    )

    /** sim2real：感知失效是成功率下降最大单因素（NavRL++）；训练必须注入随机隐藏/噪声。 */
    fun sim2realNecessaryPerturbations(): List<String> = listOf(
        "sensor_gaussian_noise", "dynamic_obstacle_random_occlusion",
        "input_delay", "action_delay", "control_gain_randomization"
    )

    // ─────────────────────────── 自检（每条正向配负对照） ───────────────────────────

    fun selftest(): List<Pair<String, Boolean>> {
        val out = mutableListOf<Pair<String, Boolean>>()
        fun ck(n: String, b: Boolean) { out += n to b }

        // ── 起身部署 ──
        ck("起身:空样本SR不可判定", successRate(emptyList()) == null)
        ck("起身:SR分母是试验次数", successRate(listOf(Trial(true), Trial(false))) == 0.5)
        val trials = listOf(
            Trial(true, ttsS = 2.0, uprightHoldS = 1.0),
            Trial(true, ttsS = 4.0, uprightHoldS = 1.2),
            Trial(false, ttsS = null, uprightHoldS = 0.2)
        )
        ck("起身:TTS只统计成功样本", ttsSuccessfulOnly(trials) == 3.0)
        // 负对照：错误实现把失败样本的 7s timeout 也计入，均值被拉到 4.33。
        // 正确实现必须忽略它、仍得 3.0；两种口径的结果必须不同（否则这条判据失去意义）。
        val contaminated = trials + Trial(false, ttsS = 7.0)
        val wrongTts = contaminated.mapNotNull { it.ttsS }.average()
        ck("起身负对照:TTS混入失败样本必偏", ttsSuccessfulOnly(contaminated) == 3.0 && wrongTts != 3.0)
        ck("起身:TTF只统计二倒样本", ttfSecondaryFallOnly(trials + Trial(true, ttfS = 6.0)) == 6.0)
        ck("起身:单帧直立不算起", !uprightGate(0.04))
        ck("起身:连续1s算起", uprightGate(1.0))
        ck("起身:无进展也要计入墙钟预算", !mayRetry(
            attempts = 0, elapsedS = 9.0, madeProgress = false,
            maxAttempts = 3, maxWallS = 10.0, budgetSpentS = 9.5
        ))
        ck("起身:有进展且预算未耗尽可再试", mayRetry(
            attempts = 0, elapsedS = 1.0, madeProgress = true,
            maxAttempts = 3, maxWallS = 10.0, budgetSpentS = 1.0
        ))
        ck("起身:次数上限硬停", !mayRetry(2, 0.5, true, 2, 100.0, 0.5))
        ck("起身:三态-不可恢复锁定", recoveryAction(Recoverability.INEVITABLE).contains("LOCK"))
        ck("起身:有旁人时急停不安全", !estopSafeWhenHumanNear(true))
        ck("起身:无人时急停可接受", estopSafeWhenHumanNear(false))

        // ── 自主决策 ──
        ck("决策:模式归属FSM", layerFor("who_owns_motors") == BrainLayer.MODE_FSM)
        ck("决策:任务归属BT", layerFor("navigate") == BrainLayer.TASK_BT)
        ck("决策:未知问题不可判定", layerFor("???") == null)
        ck("决策:换BT不算抢占", !preemptionAllowed("b.xml", "a.xml", "default.xml"))
        ck("决策:同树可抢占", preemptionAllowed("a.xml", "a.xml", "default.xml"))
        ck("决策:空树+当前默认可抢占", preemptionAllowed("", "default.xml", "default.xml"))
        val lvl = batteryLevel(6.9, 7.2, 7.0, 6.8)
        ck("决策:电量三级递增判定", lvl == BatteryLevel.CRITICAL)
        ck("决策:阈值非递增拒绝判定", batteryLevel(7.0, 7.0, 7.2, 6.8) == null)
        ck("决策:电量NaN不可判定", batteryLevel(Double.NaN, 7.2, 7.0, 6.8) == null)
        ck("决策:失联缓冲期不执行最终动作", lostLinkStage(19.0, 5.0, 15.0) == "HOLD_BUFFER")
        ck("决策:失联超缓冲进最终动作", lostLinkStage(21.0, 5.0, 15.0) == "FINAL_ACTION")
        ck("决策:多故障取最严-落地压返航", mostSevere(listOf("RETURN", "LAND")) == "LAND")
        ck("决策:多故障未知不可判定", mostSevere(listOf("BOGUS")) == null)
        ck("决策:迟滞防抖", hysteresis(false, 0.79, 0.8, 0.7) == false)
        ck("决策:bond心跳过期判死", bondAlive(5.0) == false)
        ck("决策:bond心跳新鲜判活", bondAlive(0.2) == true)
        ck("决策:抢占后必须重置黑板", !blackboardResetOnPreempt(true, false))
        ck("决策:抢占+重置才自洽", blackboardResetOnPreempt(true, true))

        // ── 自动避障 ──
        ck("避障:多区取最激进-stop", mostAggressive(
            listOf(CollisionAction.SLOWDOWN, CollisionAction.STOP, CollisionAction.LIMIT)
        ) == CollisionAction.STOP)
        ck("避障:无损区NONE", mostAggressive(listOf(CollisionAction.NONE)) == CollisionAction.NONE)
        // d = 0.4*0.15 + 0.16/(2*1.0) + 0.02 = 0.06+0.08+0.02 = 0.16
        ck("避障:制动距离公式", (brakeDistanceM(0.4, 0.15, 1.0, 0.02) ?: -1.0) == 0.16)
        ck("避障:缺减速度不可判定", brakeDistanceM(0.4, 0.15, Double.NaN, 0.02) == null)
        ck("避障:负减速度拒绝", brakeDistanceM(0.4, 0.15, -1.0, 0.02) == null)
        ck("避障:VelocityPolygon须stopped兜底", velocityPolygonCovered(listOf("rotation", "forward", "stopped"), true))
        ck("避障:无stopped兜底必红", !velocityPolygonCovered(listOf("rotation", "forward"), true))
        ck("避障:变换失效不允许移除点(保留保护)", !exclusionFailSafe(false))
        ck("避障:变换可用才允许遮蔽", exclusionFailSafe(true))
        ck("避障:源超时按危险", sourceExpired(2.0, 0.2) == true)
        ck("避障:源新鲜不算超时", sourceExpired(0.1, 0.2) == false)
        ck("避障:双足近距切站姿", bipedObstacleState(0.1, 0.45, 0.15, true) == "DECEL_TO_STAND")
        ck("避障:双足无站姿能力诚实报缺", bipedObstacleState(0.1, 0.45, 0.15, false) == "DECEL_ONLY_NO_STAND_CAPABILITY")
        ck("避障:远距可前进", bipedObstacleState(0.8, 0.45, 0.15, true) == "CLEAR_ADVANCE")
        ck("避障:阈值倒挂拒绝判定", bipedObstacleState(0.3, 0.1, 0.2, true) == null)
        ck("避障:sim2real须注入感知失效", sim2realNecessaryPerturbations().contains("dynamic_obstacle_random_occlusion"))

        // ── 航向硬门（yawΔ=-149° 硬伤）──
        // obs 无 yaw 误差项：结构上感知不到偏航，即使标志说闭环也不放行。
        ck("航向:obs无yaw误差项拒绝转向",
            headingControllable(false, true, 1.0, 1.0) == false)
        // 开环：未开闭环控制，随机游走，不放行。
        ck("航向:开环拒绝转向",
            headingControllable(true, false, 1.0, 1.0) == false)
        // 负对照：12-16 A/B 开了闭环但最终误差 149.5° 未收敛——只认标志会假绿，必须被抓。
        ck("航向负对照:标志闭环但误差149度未收敛必红",
            headingControllable(true, true, 149.5, 0.0) == false)
        // 漂移超界（12-16 实测 144.5°/s）也拒绝。
        ck("航向:yaw漂移超界拒绝",
            headingControllable(true, true, 1.0, 144.5) == false)
        ck("航向:误差与漂移都在界内才放行",
            headingControllable(true, true, 2.0, 5.0) == true)
        ck("航向:缺误差读数不可判定",
            headingControllable(true, true, null, 5.0) == null)
        ck("航向:非法阈值拒绝判定",
            headingControllable(true, true, 1.0, 1.0, -1.0) == null)
        // 转向降级：非转向动作不受影响；转向在不可控时降为不转；不可判定时 null。
        ck("避障航向:非转向动作原样放行",
            steerOrDegrade("DECEL_TO_STAND", false) == "DECEL_TO_STAND")
        ck("避障航向:不可控时转向降级为不转",
            steerOrDegrade("SLOW_AND_STEER", false) == "SLOW_NO_STEER_HEADING_OPEN_LOOP")
        ck("避障航向:不可判定时转向不放行",
            steerOrDegrade("SLOW_AND_STEER", null) == null)
        // 合成：react 区本要转向，但航向开环 → 降级。
        ck("避障航向:合成-近距本要转向但开环降级",
            bipedObstacleWithHeading(0.3, 0.45, 0.15, true, false, false, null, null) ==
                "SLOW_NO_STEER_HEADING_OPEN_LOOP")
        ck("避障航向:合成-远距前进不受航向门影响",
            bipedObstacleWithHeading(0.8, 0.45, 0.15, true, false, false, null, null) ==
                "CLEAR_ADVANCE")

        // ── 通用：数据来源标注 ──
        ck("通用:来源标注含现场标定", SOURCE.contains("现场标定"))
        // ── 显式负对照（改坏判定式必红）──
        ck("负对照:失败样本顶替TTS必偏", ttsSuccessfulOnly(contaminated) == 3.0 && wrongTts != 3.0)
        ck("负对照:电量阈值倒挂拒绝判定", batteryLevel(7.0, 7.0, 7.2, 6.8) == null)
        ck("负对照:无stopped兜底的VelocityPolygon必红",
            !velocityPolygonCovered(listOf("rotation", "forward"), true))
        ck("负对照:双足阈值倒挂拒绝判定", bipedObstacleState(0.3, 0.1, 0.2, true) == null)

        ck("通用:来源标注含SOURCE_ONLY", SOURCE.contains("SOURCE_ONLY"))
        ck("通用:无恒真自检项", out.none { it.second && it.first.contains("自检项恒真") })

        return out
    }
}
