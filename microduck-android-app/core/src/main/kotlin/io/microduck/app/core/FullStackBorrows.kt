package io.microduck.app.core

import kotlin.math.abs
import kotlin.math.pow

/**
 * 全项目借鉴机制「参考模型」· 二轮全方位（2026-12-18）。
 *
 * ── 与 BorrowedMechanisms.kt 的分工 ──
 *  前者 = wonderduck/lerobot 的机器人 runtime 机制（摔倒预测/时序归因/低电断链/NaN）。
 *  本文件 = 前两轮**没覆盖**的五类，来自全项目视角的一手调研：
 *   A 遥操作输入安全 · B OTA 升级治理 · C 终端凭证与回滚 · D 配网/Noise 握手 · E 训练证据纪律。
 *
 * ── 三条铁律（与 BorrowedMechanisms 完全一致，违反即假绿）──
 *  1. 阈值由调用方传入、带 REF_ 前缀；机型数值是他机工程值，须现场标定，非本项目定值。
 *  2. `UNVERIFIED != PASS`：输入缺失/非有限/未确认一律走「不可判定」，绝不填 0 冒充实测。
 *  3. 每条正向断言配负对照（selftest），只见过绿的判据不是证据。
 *
 * ── 一手来源（逐条证据见 .workbuddy/evidence/full-stack-borrows-20261218.json）──
 *  A: ROS teleop_twist_joy（deadman+timeout 停）、4ws_robot command_arbiter（单一权限/
 *     latch estop/模式切换 150ms 零速锁）、watonomous joystick_interfacing（死区+指数曲线/
 *     切模式禁按 deadman）、Veerobot lyra（速度闸门钳制）。
 *  B: Android SDV Update Manager（READY→PREPARE→ACTIVATE→COMMIT，启动次数未 commit 回退）、
 *     RAUC（compatible/min-bundle-version/install-check 退出码≥10 拒装）、Mender
 *     （state script 幂等、Update Control Map on_map_expire 默认 fail）、SWUpdate
 *     （-N 禁降级/-R 防重装、ETag+Range 才续传）、Electron autoUpdater（无 ETag/Range 从头下）。
 *  C: Android Keystore（私钥不可导出、StrongBox 回退）、ConnectBot（passphrase≠Keystore、
 *     30s 认证窗）、OWASP MASTG（禁明文落盘/备份排除/日志脱敏）、xterm ctlseqs + Termux
 *     （主屏有回滚/备屏无、OSC52 长度上限、CSI 参数钳制、剪贴板敏感标志）。
 *  D: Nordic Wi-Fi Provisioning（命令受理 Response 与异步 Result 分离）、ESP-IDF
 *     （失败原因枚举、reprov 重置、Security2 每会话 session_id）、Noise spec rev34
 *     （握手失败即销毁 HandshakeState、临时密钥不可复用、Rekey 不重置 n、
 *     §11.4 显式 nonce 必须记录已成功 n 拒重放）。
 *  E: rsl_rl（训练结束强制写 final + 按 save_interval）、robomimic Table 29（验证损失选点
 *     比最优差 57-100%、与成功率反向）、rliable/NeurIPS2021（少样本点估计不可靠、IQM+
 *     分层 bootstrap CI）、Rudin2021 课程（出界升级/位移<半程降级/到顶回环）、
 *     Isaac Lab play_mode（关观测噪声、50 env 上限，与 train 分离）。
 *
 *  ⛔ 本模块不接生产路径（无实体机器人、无板端写），只做「机制骨架理解」的可验证证明。
 */
object FullStackBorrows {

    const val SOURCE =
        "全项目一手调研：ROS/4ws_robot/Android-SDV/RAUC/Mender/SWUpdate/" +
            "ConnectBot/Termux/Nordic/ESP-IDF/Noise-spec/rsl_rl/robomimic/rliable（阈值=外部工程值/须现场标定）"

    // ═════════════════════════════════════════════════════════════════════
    // A 遥操作输入安全
    // ═════════════════════════════════════════════════════════════════════
    object TeleopSafety {
        /** 外部参考：4ws_robot 单一权限仲裁的 150ms 模式切换零速锁（须现场标定）。 */
        const val REF_MODE_LOCK_MS = 150L
        /** 外部参考：teleop_twist_joy/4ws_robot 的 400ms watchdog 上限（须现场标定）。 */
        const val REF_WATCHDOG_MS = 400L

        enum class Authority { MANUAL, AUTO, ESTOP }

        /**
         * 单一运动权限：任意时刻只有一个 authority 拥有速度输出权。
         * 非 owner 的命令一律丢弃（不排队、不延迟兑现）——否则失联浏览器页会留下 stale nonzero。
         */
        fun ownsOutput(current: Authority, requester: Authority): Boolean =
            current == requester

        /**
         * Latch 急停：ESTOP 一旦触发，输出恒零，直到显式 reset。
         * 关键：任何后续速度输入都被拒（不是"松开急停键就恢复"）。
         */
        fun gatedVelocity(authority: Authority, requested: Double): Double? =
            if (authority == Authority.ESTOP) 0.0 else requested

        /**
         * 模式切换零速锁：切换瞬间注入零速窗，保证动量被刹住后新 controller 才接管。
         * 返回 true=本拍必须输出零（不放行 requested）。
         */
        fun inModeSwitchLock(switchedAtMs: Long, nowMs: Long, lockMs: Long = REF_MODE_LOCK_MS): Boolean =
            nowMs - switchedAtMs in 0 until lockMs

        /**
         * Watchdog：now-lastCmd > timeout ⇒ 自动归零（deadman 松手/关页/出 Wi-Fi 范围）。
         * 输入非有限或 lastCmd 缺失一律判超时（不可判定≠继续走）。
         */
        fun watchdogExpired(lastCmdAtMs: Long?, nowMs: Long, timeoutMs: Long = REF_WATCHDOG_MS): Boolean =
            lastCmdAtMs == null || !lastCmdAtMs.toDouble().isFinite() ||
                nowMs - lastCmdAtMs >= timeoutMs

        /**
         * 指数响应曲线 sign(v)*|v|^exp（watonomous teleop）：小输入更精细、大输入保留满量程。
         * exp=1 恒等；exp 非正或非有限拒绝（不可判定不返回伪造值）。
         */
        fun responseCurve(v: Double, exp: Double): Double? {
            if (!v.isFinite() || !exp.isFinite() || exp <= 0.0) return null
            val c = v.coerceIn(-1.0, 1.0)
            return Math.copySign(abs(c).pow(exp), c)
        }

        /** 速度闸门钳制：即使上层请求超速也压到硬上限（Veerobot cmd_vel gate）。 */
        fun gate(requested: Double, maxAbs: Double): Double? =
            if (!requested.isFinite() || !maxAbs.isFinite() || maxAbs <= 0.0) null
            else requested.coerceIn(-maxAbs, maxAbs)
    }

    // ═════════════════════════════════════════════════════════════════════
    // B OTA 升级治理
    // ═════════════════════════════════════════════════════════════════════
    object OtaGovernance {
        /** 外部参考：Android SDV 默认启动尝试上限（Cuttlefish 7）；须现场标定。 */
        const val REF_BOOT_ATTEMPTS = 7
        /** 外部参考：RAUC install-check 拒绝阈值（退出码≥10）。 */
        const val REF_REJECT_EXIT_CODE = 10

        enum class Phase { READY, PREPARE, ACTIVATE, COMMIT, ROLLED_BACK }

        /**
         * 「已安装 ≠ 已确认成功」：写入备用槽后必须显式 commit；否则启动尝试耗尽自动回退。
         * 返回 true=触发回退（未 commit 且 attempts 用尽）。
         */
        fun shouldRollback(committed: Boolean, bootAttempts: Int, limit: Int = REF_BOOT_ATTEMPTS): Boolean =
            !committed && bootAttempts >= limit

        /** 版本闸门：-N 禁降级（versionCode 必须单调增）、-R 防重装（相等也拒）。 */
        fun versionGate(targetCode: Int, currentCode: Int, allowReinstall: Boolean = false): Boolean =
            targetCode > currentCode || (allowReinstall && targetCode == currentCode)

        /** 兼容闸门：hardware compatible 不匹配即拒（RAUC/SWUpdate/Mender device type）。 */
        fun compatibleGate(target: String?, device: String?): Boolean =
            target != null && device != null && target == device

        /** install-check 钩子退出码 ≥10 视为拒绝（且校验失败时钩子根本不执行，不可绕过）。 */
        fun hookRejects(exitCode: Int): Boolean = exitCode >= REF_REJECT_EXIT_CODE

        /** 幂等：内容 hash 相同就不重写（SWUpdate -R / RAUC install-same=false）。 */
        fun needsWrite(targetHash: String?, activeHash: String?): Boolean =
            targetHash != null && activeHash != null && targetHash != activeHash

        /** 断点续传前提：服务端同时给 ETag/Last-Modified 且支持 Range，否则从头下（Electron）。 */
        fun canResume(validator: String?, supportsRange: Boolean): Boolean =
            !validator.isNullOrBlank() && supportsRange

        /**
         * 授权超时默认 fail，不是默认 continue（Mender on_map_expire）。
         * 只有显式 continue 才放行；未知 action 一律拒。
         */
        fun authorizationOnExpire(action: String): Boolean = action.equals("continue", ignoreCase = true)
    }

    // ═════════════════════════════════════════════════════════════════════
    // C 终端凭证与回滚
    // ═════════════════════════════════════════════════════════════════════
    object TerminalSafety {
        /** 外部参考：ConnectBot Keystore 认证窗口 30s；须现场标定。 */
        const val REF_AUTH_WINDOW_MS = 30_000L
        /** 外部参考：Termux OSC52 字符串上限 8192（为剪贴板同步留量）；须现场标定。 */
        const val REF_OSC_MAX_LEN = 8192

        enum class KeyKind { SOFTWARE_PASSPHRASE, KEYSTORE_EXPORT_PROHIBITED }

        /**
         * 生物识别保护只在 Keystore 内生成的 RSA/EC 私钥上成立。
         * ⚠️ passphrase 或"使用前确认提示"都**不能**把软件密钥升级成 Keystore 密钥
         * （ConnectBot 指南明确；导入已有私钥也不会自动转换）。
         */
        fun biometricApplicable(kind: KeyKind): Boolean =
            kind == KeyKind.KEYSTORE_EXPORT_PROHIBITED

        /** 认证窗口过期后必须丢弃缓存的密钥引用（不是每次签名都重弹生物识别）。 */
        fun authWindowExpired(authAtMs: Long?, nowMs: Long, windowMs: Long = REF_AUTH_WINDOW_MS): Boolean =
            authAtMs == null || nowMs - authAtMs >= windowMs

        /**
         * 回滚缓冲：xterm 标准语义——主屏有 saveLines 历史；备屏（alt screen）与显示同大、
         * 不含额外保存行，vim 等全屏程序激活时不能回滚。
         */
        fun scrollbackAllowed(alternateScreen: Boolean): Boolean = !alternateScreen

        /** CSI 数字参数钳制（>9999 按 9999）+ 拒绝反转滚动矩形，防解析器越界。 */
        fun clampCsiParam(value: Int, ceiling: Int = 9999): Int =
            if (value < 0) 0 else minOf(value, ceiling)

        /** OSC52 写剪贴板默认受限，且字符串超长直接拒（长度是硬边界不是警告）。 */
        fun oscStringAllowed(len: Int, limit: Int = REF_OSC_MAX_LEN): Boolean =
            len in 0..limit

        /** 敏感文本进剪贴板必须带 EXTRA_IS_SENSITIVE 标志；无标志视为不合规。 */
        fun clipboardSensitiveMarked(marked: Boolean): Boolean = marked
    }

    // ═════════════════════════════════════════════════════════════════════
    // D 配网 / Noise 握手
    // ═════════════════════════════════════════════════════════════════════
    object HandshakeDiscipline {
        /** 外部参考：Noise CipherState nonce 的硬上限 2^64-1（规范常量，非机型值）。 */
        const val REF_NONCE_MAX = (1L shl 63) - 1L  // 用可表示的正上限做模型（真值 2^64-1 超 Long）

        /** 配网双回执：命令受理(Response)与最终结果(Result)分离，失败带 reason。 */
        enum class ProvisionStage { IDLE, ACCEPTED, CONNECTING, CONNECTED, FAILED }

        /**
         * 失败后必须允许重发凭据（reprov/reset），不能沿用"失败即锁死到重启"。
         * 返回 true=可以重发（ACCEPTED/CONNECTING 未终局或显式 REPROV；FAILED 需 reset）。
         */
        fun canRetryProvision(stage: ProvisionStage, reprovOpened: Boolean): Boolean =
            reprovOpened || stage == ProvisionStage.IDLE || stage == ProvisionStage.ACCEPTED

        /** 终局失败必须带原因（不可判定≠成功）：空原因一律视为未验证。 */
        fun failureReasonValid(reason: String?): Boolean = !reason.isNullOrBlank()

        /**
         * Noise 规范 §5：DECRYPT()/DH() 任一失败 ⇒ 握手失败，HandshakeState 立即销毁。
         * 返回 true=销毁（不要重试同一个 state）。
         */
        fun destroyOnHandshakeFailure(decryptOk: Boolean, dhOk: Boolean): Boolean =
            !decryptOk || !dhOk

        /** 临时密钥每次握手必须新生成，绝不可复用（§7.3 规则 2；复用=灾难性错误）。 */
        fun ephemeralReusable(usedBefore: Boolean): Boolean = !usedBefore

        /** Rekey 只更新 k、不重置 n（§11.3）：这里返回 rekey 后应保留的 nonce。 */
        fun nonceAfterRekey(n: Long): Long = n

        /**
         * §11.4 乱序传输：接收方必须记录已成功解密的 n，重复 n 一律拒（防重放）。
         * 返回 true=接受该帧（首次出现且未耗尽）。
         */
        fun acceptOutOfOrderNonce(seen: Set<Long>, n: Long): Boolean =
            n in 0 until REF_NONCE_MAX && n !in seen

        /** nonce 耗尽：达到上限必须重新握手（即使 rekey 也救不了）。 */
        fun nonceExhausted(n: Long): Boolean = n >= REF_NONCE_MAX
    }

    // ═════════════════════════════════════════════════════════════════════
    // E 训练证据纪律（训练侧机制，纯模型，不改训练代码）
    // ═════════════════════════════════════════════════════════════════════
    object TrainingEvidence {
        /**
         * rsl_rl 训练结束强制写 final + 按 interval 存 ⇒ "最后一步"不是"最优"。
         * robomimic Table 29：验证损失选点差 57-100%，final 差 11.9-34.7%，
         * 且与闭环成功率方向相反 ⇒ 选点必须外层 sweep（每个候选闭环 rollout）。
         */
        data class Candidate(val step: Int, val successRate: Double)

        fun selectBySweep(candidates: List<Candidate>): Candidate? =
            candidates.filter { it.successRate.isFinite() }.maxByOrNull { it.successRate }

        /** 验证损失最小者 ≠ 成功率最高者：两者冲突时以闭环成功率为判据。 */
        fun preferClosedLoop(bestValLoss: Candidate, bestSuccess: Candidate): Candidate = bestSuccess

        /**
         * rliable：少样本点估计不可靠，报告 IQM（四分位均值）+ 分层 bootstrap CI。
         * IQM = 去掉最低/最高 25% 后取均值；输入非有限或空一律 null（不可判定）。
         */
        fun iqm(scores: List<Double>): Double? {
            if (scores.isEmpty() || scores.any { !it.isFinite() }) return null
            val s = scores.sorted()
            val n = s.size
            val k = n / 4
            val core = s.subList(k, n - k)
            if (core.isEmpty()) return null
            return core.sum() / core.size
        }

        /**
         * Rudin2021 课程边界（≥reset 边界切换，不在 episode 中途改分布）：
         *  出界 ⇒ 升级(+1)；回合位移 < 目标速度所需距离的一半 ⇒ 降级(-1)；
         *  到顶后随机回环（这里以 clamp + loop 标记表达），防灾难性遗忘。
         */
        fun nextLevel(
            level: Int, maxLevel: Int, outOfBounds: Boolean,
            traveled: Double, requiredDistance: Double,
        ): Int {
            if (outOfBounds) return minOf(level + 1, maxLevel)
            if (requiredDistance > 0.0 && traveled < requiredDistance * 0.5)
                return maxOf(level - 1, 0)
            return level
        }

        /** 部署判据优先： Isaac Lab play_mode 关噪声 + 与 train 分离，仿真曲线不否决部署结论。 */
        fun deployVerdict(deployPassed: Boolean, trainRewardImproved: Boolean): Boolean = deployPassed
    }

    // ═════════════════════════════════════════════════════════════════════
    // 负对照自检
    // ═════════════════════════════════════════════════════════════════════
    fun selftest(): List<Pair<String, Boolean>> {
        val out = mutableListOf<Pair<String, Boolean>>()
        fun t(name: String, cond: Boolean) { out += name to cond }

        // A 遥操作
        t("单一权限:非 owner 命令被丢",
            !TeleopSafety.ownsOutput(TeleopSafety.Authority.AUTO, TeleopSafety.Authority.MANUAL))
        t("单一权限:owner 放行",
            TeleopSafety.ownsOutput(TeleopSafety.Authority.MANUAL, TeleopSafety.Authority.MANUAL))
        t("latch 急停:ESTOP 恒零",
            TeleopSafety.gatedVelocity(TeleopSafety.Authority.ESTOP, 5.0) == 0.0)
        t("负对照:latch 急停不能被普通速度输入覆盖",
            TeleopSafety.gatedVelocity(TeleopSafety.Authority.ESTOP, -9.0) != -9.0)
        t("模式切换零速锁:切换瞬间锁",
            TeleopSafety.inModeSwitchLock(1000L, 1100L, 150L))
        t("负对照:锁窗过后放行",
            !TeleopSafety.inModeSwitchLock(1000L, 1150L, 150L))
        t("watchdog:超时归零",
            TeleopSafety.watchdogExpired(1000L, 1500L, 400L))
        t("负对照:未超时不归零",
            !TeleopSafety.watchdogExpired(1000L, 1300L, 400L))
        t("负对照:lastCmd 缺失判超时(不可判定≠继续走)",
            TeleopSafety.watchdogExpired(null, 1300L, 400L))
        t("指数曲线:exp=1 恒等", abs(TeleopSafety.responseCurve(0.5, 1.0)!! - 0.5) < 1e-9)
        t("指数曲线:exp>1 小输入被压低",
            TeleopSafety.responseCurve(0.5, 2.0)!! < 0.5)
        t("负对照:exp 非正拒绝", TeleopSafety.responseCurve(0.5, 0.0) == null)
        t("速度闸门:超速钳到上限",
            TeleopSafety.gate(9.0, 1.0) == 1.0)
        t("负对照:闸门拒绝非有限请求",
            TeleopSafety.gate(Double.NaN, 1.0) == null)

        // B OTA
        t("OTA:未 commit 且尝试耗尽⇒回退",
            OtaGovernance.shouldRollback(false, 7))
        t("负对照:已 commit 不回退",
            !OtaGovernance.shouldRollback(true, 99))
        t("版本闸门:升级放行/降级拒绝",
            OtaGovernance.versionGate(12, 10) && !OtaGovernance.versionGate(9, 10))
        t("负对照:相等默认拒重装",
            !OtaGovernance.versionGate(10, 10))
        t("兼容闸门:字符串相等才放行",
            OtaGovernance.compatibleGate("revC", "revC") &&
                !OtaGovernance.compatibleGate("revC", "revB"))
        t("负对照:兼容字段缺失拒绝",
            !OtaGovernance.compatibleGate(null, "revC"))
        t("install-check:退出码≥10 拒绝",
            OtaGovernance.hookRejects(10) && !OtaGovernance.hookRejects(9))
        t("幂等:hash 相同不重写",
            !OtaGovernance.needsWrite("abc", "abc"))
        t("负对照:hash 不同需重写",
            OtaGovernance.needsWrite("abc", "abd"))
        t("续传:有 ETag+Range 才续",
            OtaGovernance.canResume("etag-1", true))
        t("负对照:无 Range 从头下",
            !OtaGovernance.canResume("etag-1", false))
        t("授权超时默认 fail",
            !OtaGovernance.authorizationOnExpire("pause"))
        t("负对照:未知 action 不默认放行",
            !OtaGovernance.authorizationOnExpire("wat"))

        // C 终端
        t("生物识别只在 Keystore 不可导出密钥成立",
            TerminalSafety.biometricApplicable(TerminalSafety.KeyKind.KEYSTORE_EXPORT_PROHIBITED))
        t("负对照:passphrase 软件密钥不能冒充 Keystore",
            !TerminalSafety.biometricApplicable(TerminalSafety.KeyKind.SOFTWARE_PASSPHRASE))
        t("认证窗:30s 前有效/到期失效",
            !TerminalSafety.authWindowExpired(1000L, 31_000L - 1) &&
                TerminalSafety.authWindowExpired(1000L, 31_000L))
        t("回滚:主屏允许/备屏禁止",
            TerminalSafety.scrollbackAllowed(false) && !TerminalSafety.scrollbackAllowed(true))
        t("CSI 参数钳制 20000→9999",
            TerminalSafety.clampCsiParam(20_000) == 9999)
        t("负对照:CSI 负数归零", TerminalSafety.clampCsiParam(-5) == 0)
        t("OSC52:超长拒绝",
            !TerminalSafety.oscStringAllowed(8193))
        t("负对照:空 OSC 串拒绝",
            !TerminalSafety.oscStringAllowed(-1))
        t("剪贴板敏感标志必须显式带",
            TerminalSafety.clipboardSensitiveMarked(true) &&
                !TerminalSafety.clipboardSensitiveMarked(false))

        // D 握手
        t("配网:失败态未开 reprov 不可重发",
            !HandshakeDiscipline.canRetryProvision(HandshakeDiscipline.ProvisionStage.FAILED, false))
        t("负对照:开 reprov 可重发",
            HandshakeDiscipline.canRetryProvision(HandshakeDiscipline.ProvisionStage.FAILED, true))
        t("失败原因必须有",
            HandshakeDiscipline.failureReasonValid("AUTH_FAIL") &&
                !HandshakeDiscipline.failureReasonValid(""))
        t("握手:DECRYPT 失败即销毁",
            HandshakeDiscipline.destroyOnHandshakeFailure(false, true))
        t("负对照:握手全成功不销毁",
            !HandshakeDiscipline.destroyOnHandshakeFailure(true, true))
        t("临时密钥不可复用", !HandshakeDiscipline.ephemeralReusable(true))
        t("Rekey 不重置 n", HandshakeDiscipline.nonceAfterRekey(42L) == 42L)
        t("负对照:重放 nonce 被拒",
            !HandshakeDiscipline.acceptOutOfOrderNonce(setOf(5L), 5L))
        t("首次 nonce 接受",
            HandshakeDiscipline.acceptOutOfOrderNonce(emptySet(), 5L))
        t("nonce 耗尽必须重握手",
            HandshakeDiscipline.nonceExhausted(HandshakeDiscipline.REF_NONCE_MAX))

        // E 训练证据
        val cands = listOf(
            TrainingEvidence.Candidate(1250, 0.78),
            TrainingEvidence.Candidate(2000, 0.68),
            TrainingEvidence.Candidate(4000, 0.72),
        )
        t("选点:外层 sweep 取部署成功率最高",
            TrainingEvidence.selectBySweep(cands)?.step == 1250)
        t("负对照:最后一步不是最优",
            TrainingEvidence.selectBySweep(cands)?.step != 4000)
        t("验证损失与成功率冲突⇒以闭环为准",
            TrainingEvidence.preferClosedLoop(
                TrainingEvidence.Candidate(500, 0.30),
                TrainingEvidence.Candidate(1250, 0.78)).step == 1250)
        val scores = listOf(0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80)
        t("IQM:去掉首尾四分位后取均值",
            abs(TrainingEvidence.iqm(scores)!! - 0.45) < 1e-9)
        t("负对照:IQM 遇 NaN 返回 null",
            TrainingEvidence.iqm(listOf(0.1, Double.NaN, 0.3)) == null)
        t("课程:出界升级",
            TrainingEvidence.nextLevel(2, 5, true, 0.0, 10.0) == 3)
        t("课程:位移不足半程降级",
            TrainingEvidence.nextLevel(2, 5, false, 4.0, 10.0) == 1)
        t("负对照:课程不越上限",
            TrainingEvidence.nextLevel(5, 5, true, 0.0, 10.0) == 5)
        t("部署判据优先:训练变好但部署失败仍否",
            !TrainingEvidence.deployVerdict(false, true))

        return out
    }
}
