package io.microduck.app.core

/**
 * AI 调试通道「写类操作」运行时治理层（纯 JVM，零 Android 依赖）。
 *
 * ── 设计依据（一手，2026-12-03 实抓）──
 * 1. OWASP LLM06:2025 Excessive Agency：
 *    "Require user approval — Utilise human-in-the-loop control to require a human to
 *     approve high-impact actions before they are taken."
 *    "Complete mediation — Implement authorization in downstream systems rather than
 *     relying on an LLM to decide if an action is allowed or not."
 *    ⇒ 授权**不在 prompt 里求 AI 自觉**，而在本层（下游）按客观证据强制。
 * 2. OWASP MCP02:2025 Privilege Escalation via Scope Creep：
 *    "Least Privilege by Design" / "Expiry-Based & Just-in-Time (JIT) Access" /
 *    "Runtime Controls & Guardrails ... action whitelists" /
 *    "Strong Change Management & Audit Trails"。
 *    ⇒ 写能力显式在册、租约限时、频率上限、全量审计。
 * 3. MCP Tools spec（modelcontextprotocol.io/docs/concepts/tools）：
 *    Servers MUST validate inputs / access control / rate limit；Clients SHOULD prompt
 *    confirmation on sensitive operations、implement timeouts、log tool usage for audit。
 *    Tool Execution Errors 要含 "actionable feedback that language models can use to
 *    self-correct" ⇒ 拒绝必须给结构化 reason + next，不是一句 denied。
 * 4. MCP Blog《Tool Annotations as Risk Vocabulary》(2026-03-16)：
 *    "They aren't enforcement ... keep your actual safety guarantees in deterministic
 *     controls." ⇒ 本层是确定性判定，不是描述性 hint。
 * 5. arXiv:2604.07833《Harnessing Embodied Agents: Runtime Governance for
 *    Policy-Constrained Execution》(2026-04, v4 2026-06)：把 policy checking /
 *    capability admission / execution monitoring / rollback / human override 外置到
 *    专用运行时层，1000+ 随机试验拦截未授权动作 96.2%±2.7%。
 *    ⇒ 治理外置，不塞进 agent loop；human override（本层的 estopArmed）是最后闸门。
 * 6. 具身智能安全状态机（含 ISO 10218-1/2:2025、OSHA Robotics 的二手综述）：
 *    "AI 负责的任务层不能覆盖或修改安全限制"、"复位逻辑独立于启动逻辑"、
 *    "事件记录保存当时的传感器状态、控制指令、配置和状态转换原因"。
 *    ⇒ 客观状态门禁优先于任何"AI 说可以做"。
 *
 * ── 为什么不需要「每次人工点确认」──
 * 人工确认只在**会话级**出现一次（estopArmed = 有人在旁、急停可达 = human override），
 * 之后每条写由客观证据自动判定：零位已本机重校、五项判据 PASS、feedback 新鲜、板子可达、
 * 会话已绑定、租约未过期。物理条件不满足时**自动拒绝**——不需要人逐条点，也不会误放行。
 *
 * ── 铁律 ──
 * UNVERIFIED != PASS / COLLECTED != PASS。本层只产出 ALLOW/DENY 的**准入判定**，
 * 绝不产出「动作成功」；写后回读由调用方另走只读 RPC 判据完成。
 */
object AiWriteGovernance {

    /** 写能力风险分级（最小权限：只登记调试确实需要的写方法）。 */
    enum class Tier {
        /** 配置写：改网络配置，可回读 net.status；失败影响链路但不驱动机械。 */
        CONFIG,
        /** 运动/姿态写：会让电机实际转动，必须五项判据 PASS + 零位已重校。 */
        MOTION,
        /** 凭据 / OTA 写：超出调试需要，恒拒（OWASP "minimize extensions"）。 */
        SYSTEM,
    }

    /**
     * 写能力目录：只引用 [Method] 常量，绝不手写方法名字面量，避免固件改名后目录变死字符串。
     * 不变式（CoreSelfTest + 静态守卫锁死）：与 [AiDebugPolicy.READ_ONLY_METHODS] 不相交。
     */
    val CATALOG: Map<String, Tier> = linkedMapOf(
        Method.ROBOT_DO to Tier.MOTION,
        Method.ROBOT_MOVE to Tier.MOTION,
        Method.ROBOT_INIT to Tier.MOTION,
        Method.ROBOT_ENABLE to Tier.MOTION,
        Method.ROBOT_HEAD to Tier.MOTION,
        Method.ROBOT_LOOK to Tier.MOTION,
        Method.ROBOT_LOAD_POLICY to Tier.MOTION,
        Method.ROBOT_REST to Tier.MOTION,
        Method.NET_CONNECT to Tier.CONFIG,
        Method.NET_FORGET to Tier.CONFIG,
        Method.SYSTEM_AUTHENTICATE to Tier.SYSTEM,
        Method.UPDATE_APPLY to Tier.SYSTEM,
        Method.UPDATE_ROLLBACK to Tier.SYSTEM,
        Method.UPDATE_SELECT to Tier.SYSTEM,
        Method.UPDATE_SUBSCRIBE to Tier.SYSTEM,
    )

    /** 写后回读方法（只走只读白名单）；调用方必须执行并核对，否则状态只能是 UNVERIFIED。 */
    val READBACK: Map<String, String> = mapOf(
        Method.ROBOT_DO to Method.ROBOT_HEALTH,
        Method.ROBOT_MOVE to Method.ROBOT_HEALTH,
        Method.ROBOT_INIT to Method.ROBOT_HEALTH,
        Method.ROBOT_ENABLE to Method.ROBOT_HEALTH,
        Method.ROBOT_HEAD to Method.ROBOT_HEALTH,
        Method.ROBOT_LOOK to Method.ROBOT_HEALTH,
        Method.ROBOT_LOAD_POLICY to Method.ROBOT_POLICIES,
        Method.ROBOT_REST to Method.ROBOT_HEALTH,
        Method.NET_CONNECT to Method.NET_STATUS,
        Method.NET_FORGET to Method.NET_STATUS,
    )

    /** JIT 租约上限（ms）：证据（五项报告/重校报告）过期即拒，不接受 stale 证据。 */
    const val LEASE_MAX_MS = 120_000L
    /** 每租约最多写请求数（含被拒的），降低失控循环伤害（OWASP rate limiting）。 */
    const val MAX_WRITES_PER_LEASE = 12

    /**
     * 客观证据。boolean 全部来自**独立观测者**产出的报告，不是 AI 自报：
     *  - fivePass        = md_verify_five.py 的 strict_verdict == PASS
     *  - zeroRecalibrated= md_rezero_fold.py 的本机重校报告（非样机零位指纹）
     *  - feedbackFresh   = monitor 最近样本时间戳在窗口内
     *  - boardReachable  = 指纹锚 + ARP 观测
     *  - sessionReady    = 由 Receiver 用真实 SessionHolder 状态**覆盖**（complete mediation）
     *  - estopArmed      = 会话级人工在场/急停可达开关，唯一的人工要素
     */
    data class Evidence(
        val sessionReady: Boolean,
        val boardReachable: Boolean,
        val zeroRecalibrated: Boolean,
        val fivePass: Boolean,
        val feedbackFresh: Boolean,
        val estopArmed: Boolean,
        val leaseId: String,
        val leaseIssuedMs: Long,
    )

    data class Decision(
        val allow: Boolean,
        val tier: Tier?,
        val reason: String,
        val missing: List<String> = emptyList(),
        val readbackMethod: String? = null,
        val audit: Map<String, String> = emptyMap(),
    )

    /**
     * 唯一准入判定。纯函数：同输入必同输出，便于真跑负对照。
     * @param catalog 默认 [CATALOG]；自检可传改坏副本做元负对照（改坏必须红）。
     */
    fun decide(
        method: String?,
        ev: Evidence?,
        nowMs: Long,
        writesThisLease: Int = 0,
        catalog: Map<String, Tier> = CATALOG,
    ): Decision {
        val tier = if (method != null) catalog[method] else null
        if (tier == null) return deny("NOT_IN_WRITE_CATALOG", "写目录只登记 ${catalog.keys}")

        // SYSTEM 恒拒：即使所有证据齐全也不放行（凭据/OTA 不属于 AI 调试范围）。
        if (tier == Tier.SYSTEM) return deny("TIER_SYSTEM_ALWAYS_DENIED", "$tier 类写永不开放给 AI 通道")

        val e = ev ?: return deny("EVIDENCE_MISSING", "缺少客观证据，不能从 AI 自报推断")
        if (e.leaseId.isBlank()) return deny("LEASE_MISSING", "租约 id 必填（per-session 绑定）")
        val age = nowMs - e.leaseIssuedMs
        if (e.leaseIssuedMs <= 0L || age < 0L || age > LEASE_MAX_MS) {
            return deny("LEASE_EXPIRED_OR_INVALID", "证据租约须在 $LEASE_MAX_MS ms 内且不可来自未来")
        }
        if (writesThisLease < 0 || writesThisLease >= MAX_WRITES_PER_LEASE) {
            return deny("RATE_LIMITED", "每租约最多 $MAX_WRITES_PER_LEASE 次写请求（含被拒）")
        }

        val missing = mutableListOf<String>()
        if (!e.sessionReady) missing += "session_ready"
        if (!e.boardReachable) missing += "board_reachable"
        if (!e.zeroRecalibrated) missing += "zero_recalibrated"
        if (!e.fivePass) missing += "five_pass"
        if (!e.feedbackFresh) missing += "feedback_fresh"
        if (!e.estopArmed) missing += "estop_armed"
        if (tier == Tier.MOTION && !e.fivePass) {
            // 双保险：运动写单独再卡一次，防止将来判定顺序被改动时误放行。
            if ("five_pass" !in missing) missing += "five_pass"
        }
        if (missing.isNotEmpty()) {
            return Decision(
                allow = false, tier = tier,
                reason = "PRECONDITION_UNMET:" + missing.joinToString(","),
                missing = missing,
                audit = auditBase(method ?: "<null>", tier, false, "PRECONDITION_UNMET", e),
            )
        }

        return Decision(
            allow = true, tier = tier, reason = "ALLOW",
            readbackMethod = READBACK[method],
            audit = auditBase(method ?: "<null>", tier, true, "ALLOW", e),
        )
    }

    private fun deny(reason: String, next: String): Decision = Decision(
        allow = false, tier = null, reason = reason,
        audit = mapOf("reason" to reason, "next" to next),
    )

    /** 审计只记方法/分级/判定/证据布尔摘要，绝不记 params 或凭据。 */
    private fun auditBase(
        method: String, tier: Tier, allow: Boolean, reason: String, e: Evidence,
    ): Map<String, String> = mapOf(
        "method" to method,
        "tier" to tier.name,
        "decision" to if (allow) "ALLOW" else "DENY",
        "reason" to reason,
        "lease_id" to e.leaseId,
        "evidence" to listOf(
            e.sessionReady, e.boardReachable, e.zeroRecalibrated,
            e.fivePass, e.feedbackFresh, e.estopArmed,
        ).joinToString("") { if (it) "1" else "0" },
    )

    /** 正对照：全部客观证据齐备 + 新鲜租约 ⇒ 放行运动写，并给出回读方法。 */
    fun evidenceFixture(nowMs: Long = System.currentTimeMillis()) = Evidence(
        sessionReady = true, boardReachable = true, zeroRecalibrated = true,
        fivePass = true, feedbackFresh = true, estopArmed = true,
        leaseId = "fixture-lease", leaseIssuedMs = nowMs,
    )

    /** 自检：全正 + 8 负对照，改坏任一闸门必红。 */
    fun selftest(): List<Pair<String, Boolean>> {
        val now = 1_700_000_000_000L
        val good = evidenceFixture(now)
        val out = mutableListOf<Pair<String, Boolean>>()
        fun ck(name: String, cond: Boolean) { out += name to cond }

        val motion = decide(Method.ROBOT_MOVE, good, now)
        ck("正对照:五项齐备放行 robot.move", motion.allow)
        ck("正对照:MOTION 分级正确", motion.tier == Tier.MOTION)
        ck("正对照:给出回读方法", motion.readbackMethod == Method.ROBOT_HEALTH)

        val cfg = decide(Method.NET_CONNECT, good, now)
        ck("正对照:配置写放行且回读 net.status", cfg.allow && cfg.readbackMethod == Method.NET_STATUS)

        ck("负对照:五项未 PASS 拒绝运动写", !decide(Method.ROBOT_MOVE, good.copy(fivePass = false), now).allow)
        ck("负对照:零位未本机重校拒绝运动写",
            !decide(Method.ROBOT_MOVE, good.copy(zeroRecalibrated = false), now).allow)
        ck("负对照:急停未就绪拒绝（human override 不能被绕过）",
            !decide(Method.ROBOT_MOVE, good.copy(estopArmed = false), now).allow)
        ck("负对照:反馈不新鲜拒绝", !decide(Method.ROBOT_MOVE, good.copy(feedbackFresh = false), now).allow)
        ck("负对照:租约过期拒绝", !decide(Method.ROBOT_MOVE, good, now + LEASE_MAX_MS + 1).allow)
        ck("负对照:租约来自未来拒绝", !decide(Method.ROBOT_MOVE, good, now - 1).allow)
        ck("负对照:频率上限拒绝", !decide(Method.ROBOT_MOVE, good, now, MAX_WRITES_PER_LEASE).allow)
        ck("负对照:无证据拒绝", !decide(Method.ROBOT_MOVE, null, now).allow)
        ck("负对照:未登记方法拒绝", !decide("robot.arbitrary", good, now).allow)
        ck("负对照:null 方法拒绝", !decide(null, good, now).allow)

        // SYSTEM 恒拒：即使全证据齐备也不放行（OWASP minimize extensions）。
        ck("负对照:凭据写恒拒", !decide(Method.SYSTEM_AUTHENTICATE, good, now).allow)
        ck("负对照:OTA apply 恒拒", !decide(Method.UPDATE_APPLY, good, now).allow)

        // 元负对照：把 robot.move 改判为 SYSTEM ⇒ 正对照必须变红。
        val broken = mapOf(Method.ROBOT_MOVE to Tier.SYSTEM)
        ck("元负对照:目录改坏后正对照变红", !decide(Method.ROBOT_MOVE, good, now, catalog = broken).allow)

        // 元负对照：把回读方法改成写方法 ⇒ 必须被抓（回读只能走只读白名单）。
        ck("元负对照:回读方法均在只读白名单", READBACK.values.all { AiDebugPolicy.isRpcAllowed(it) })

        // 审计不泄漏参数（本层签名根本没有 params 参数）。
        ck("审计字段不含 params", motion.audit.keys.none { it.contains("param", ignoreCase = true) })
        return out
    }
}
