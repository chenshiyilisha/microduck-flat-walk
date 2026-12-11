package io.microduck.app.core

/**
 * WebRTC 只读 consumer 的**协议状态机**（纯 JVM、无副作用、可离线真测）。
 *
 * 为什么要它：原状态机散在 Android 层 `WebRtcVideoClient.handle()` 里，
 * core 自检碰不到 ⇒ 乱序/超时/重连/畸形帧全靠真机才暴露，而真机板子常离线。
 * 本类把「收到什么事件、该发什么、状态怎么走」抽成纯函数：
 *   [reduce] (state, event, nowMs) -> (newState, actions)
 * Android 层只负责执行 actions（发 WebSocket 帧 / 建 PeerConnection / attach 视频），
 * **不在这里做网络/I/O**，所以超时、重连、畸形 SDP/ICE 都能离线负对照真跑。
 *
 * ── 一手依据 ──
 * 协议族与方向来自 `.upstream/.../remote-webrtc.md:425-438`（见 WebRtcSignalling 注释）。
 * 本地 SDP/ICE 文本来自 `WebRtcSdpIceFixture`（aiortc 真跑，PROVENANCE=LOCAL_AIORTC_NOT_BOARD）。
 *
 * ── 红线 ──
 * · 本状态机**只接视频**：任何动作都不产生 RPC（DATA_CHANNEL_RPC_ALLOWED 恒 false）。
 * · 无 producer / 超时 / 畸形帧一律 FAILED 并说明原因；绝不回放占位画面、绝不猜 sessionId。
 * · TIMEOUT 只表示「本协议会话超时」，不是真机 INTEROP_PASS；板子未对拍时 UI 仍标 UNVERIFIED。
 */
object WebRtcConsumerSession {
    enum class Phase { IDLE, CONNECTING, LISTING, SESSION, NEGOTIATING, CONNECTED, FAILED }

    /** 可执行的纯数据动作；Android 层按类型执行，core 自检只读断言。 */
    sealed class Action {
        data class Send(val frame: String) : Action()
        data class SetRemoteOffer(val sdp: String) : Action()
        data class AddIce(val candidate: String, val sdpMLineIndex: Int) : Action()
        data class AttachVideo(val reason: String) : Action()
        data class Report(val detail: String) : Action()
    }

    data class State(
        val phase: Phase = Phase.IDLE,
        val sessionId: String? = null,
        val producerId: String? = null,
        val lastEventAtMs: Long = 0L,
        val failReason: String? = null,
    )

    /** 各阶段等待上限；测试用极小值可离线触发超时，不依赖真实等待。 */
    const val TIMEOUT_LISTING_MS = 10_000L
    const val TIMEOUT_SESSION_MS = 15_000L
    const val TIMEOUT_ICE_MS = 20_000L
    /** 畸形/DoS 防御上限：一手 SDP 文本通常 < 100KB，这里留 10x 余量。 */
    const val MAX_SDP_CHARS = 1_000_000
    const val MAX_CANDIDATE_CHARS = 8_192

    /** 进入信令成功：发 setPeerStatus，状态 CONNECTING。 */
    fun open(clientId: String, nowMs: Long): Pair<State, List<Action>> =
        State(Phase.CONNECTING, lastEventAtMs = nowMs) to
            listOf(Action.Send(WebRtcSignalling.setPeerStatus(clientId)),
                   Action.Report("已进信令，等待 welcome"))

    /** 建链失败/被关闭：如实 FAILED，绝不自动重连成假连接。 */
    fun transportFailed(reason: String, nowMs: Long): Pair<State, List<Action>> =
        State(Phase.FAILED, lastEventAtMs = nowMs, failReason = reason) to
            listOf(Action.Report("信令失败：$reason"))

    /**
     * 纯归约：不修改入参，返回新状态 + 动作列表。
     * nowMs 由调用方注入（离线自检用单调递增假时钟），不用系统时钟 ⇒ 可复现。
     */
    fun reduce(s: State, ev: WebRtcSignalling.Event?, nowMs: Long): Pair<State, List<Action>> {
        if (ev == null) return s to listOf(Action.Report("忽略无法解析的信令帧"))
        return when (ev) {
            is WebRtcSignalling.Event.Welcome ->
                State(Phase.LISTING, lastEventAtMs = nowMs) to
                    listOf(Action.Send(WebRtcSignalling.list()), Action.Report("收到 welcome，请求 producer 列表"))

            is WebRtcSignalling.Event.ProducerList -> {
                val pid = ev.producers.firstOrNull { !it.id.isNullOrEmpty() }?.id
                if (pid == null) {
                    s.copy(phase = Phase.FAILED, failReason = "no_producer", lastEventAtMs = nowMs) to
                        listOf(Action.Report("信令可达但没有 producer（mediad 未推流？）"))
                } else {
                    s.copy(phase = Phase.LISTING, producerId = pid, lastEventAtMs = nowMs) to
                        listOf(Action.Send(WebRtcSignalling.startSession(pid)),
                               Action.Report("发现 producer $pid，请求会话"))
                }
            }

            is WebRtcSignalling.Event.SessionStarted -> {
                val sid = ev.sessionId
                if (sid.isNullOrEmpty()) {
                    s.copy(phase = Phase.FAILED, failReason = "sessionId_missing", lastEventAtMs = nowMs) to
                        listOf(Action.Report("sessionStarted 缺 sessionId（协议形状未对拍）"))
                } else {
                    s.copy(phase = Phase.SESSION, sessionId = sid, lastEventAtMs = nowMs) to
                        listOf(Action.Report("会话 $sid 已建立，等待 offer"))
                }
            }

            is WebRtcSignalling.Event.Offer -> {
                val sid = ev.sessionId ?: s.sessionId
                if (sid.isNullOrEmpty()) {
                    s.copy(phase = Phase.FAILED, failReason = "offer_without_session", lastEventAtMs = nowMs) to
                        listOf(Action.Report("收到 offer 但无会话"))
                } else if (!validSdp(ev.sdp)) {
                    s.copy(phase = Phase.FAILED, failReason = "malformed_sdp", lastEventAtMs = nowMs) to
                        listOf(Action.Report("offer SDP 畸形/超长，拒绝设置远端描述"))
                } else {
                    s.copy(phase = Phase.NEGOTIATING, sessionId = sid, lastEventAtMs = nowMs) to
                        listOf(Action.SetRemoteOffer(ev.sdp), Action.Report("收到合法 offer，准备回 answer"))
                }
            }

            is WebRtcSignalling.Event.Ice -> {
                if (!validCandidate(ev.candidate)) {
                    s to listOf(Action.Report("忽略畸形 ICE 候选（长度/格式）"))
                } else {
                    s.copy(lastEventAtMs = nowMs) to
                        listOf(Action.AddIce(ev.candidate, ev.sdpMLineIndex ?: 0))
                }
            }

            is WebRtcSignalling.Event.Ended ->
                s.copy(phase = Phase.FAILED, failReason = "peer_ended", lastEventAtMs = nowMs) to
                    listOf(Action.Report("对端结束会话"))

            is WebRtcSignalling.Event.Error ->
                s.copy(phase = Phase.FAILED, failReason = "signalling_error", lastEventAtMs = nowMs) to
                    listOf(Action.Report("信令错误：${ev.details ?: "未说明"}"))

            is WebRtcSignalling.Event.Unknown ->
                s.copy(lastEventAtMs = nowMs) to
                    listOf(Action.Report("忽略未知信令 ${ev.type}（不猜语义）"))
        }
    }

    /** ICE 真连上后才挂轨：这是唯一进 CONNECTED 的入口，别处不得伪造。 */
    fun iceConnected(s: State, nowMs: Long): Pair<State, List<Action>> =
        s.copy(phase = Phase.CONNECTED, lastEventAtMs = nowMs) to
            listOf(Action.AttachVideo("ICE 已连接，挂真实视频轨"), Action.Report("WebRTC 视频链路已连接"))

    /**
     * 超时判定：只在阶段等待中触发，CONNECTED/FAILED/IDLE 不误报。
     * 返回 null = 本阶段无需超时（调用方按自己节奏轮询即可）。
     */
    fun timeout(s: State, nowMs: Long): Pair<State, List<Action>>? {
        if (s.phase !in setOf(Phase.CONNECTING, Phase.LISTING, Phase.SESSION, Phase.NEGOTIATING)) return null
        val limit = when (s.phase) {
            Phase.CONNECTING, Phase.LISTING -> TIMEOUT_LISTING_MS
            Phase.SESSION -> TIMEOUT_SESSION_MS
            Phase.NEGOTIATING -> TIMEOUT_ICE_MS
            else -> Long.MAX_VALUE
        }
        if (nowMs - s.lastEventAtMs < limit) return null
        return s.copy(phase = Phase.FAILED, failReason = "timeout_${s.phase.name.lowercase()}",
            lastEventAtMs = nowMs) to
            listOf(Action.Report("${s.phase.name} 阶段 ${limit}ms 无进展，判超时（非真机失败结论）"))
    }

    /** 重连：从 FAILED 显式回到 CONNECTING；必须从 open() 重新发 setPeerStatus。 */
    fun reconnect(nowMs: Long): Pair<State, List<Action>> =
        State(Phase.CONNECTING, lastEventAtMs = nowMs) to
            listOf(Action.Report("显式重连：旧会话/身份全部作废"), Action.Send(WebRtcSignalling.list()))

    /** 合法 SDP：非空、含 v=0 与 m= 行、长度在上限内（防 DoS 与扁平字段误当 SDP）。 */
    fun validSdp(sdp: String?): Boolean {
        if (sdp.isNullOrEmpty() || sdp.length > MAX_SDP_CHARS) return false
        val short = if (sdp.length > 4096) sdp.substring(0, 4096) else sdp
        return short.contains("v=0") && short.contains("m=")
    }

    /** 合法候选：非空、candidate: 前缀或 end-of-candidates、长度在上限内。 */
    fun validCandidate(c: String?): Boolean {
        if (c.isNullOrEmpty() || c.length > MAX_CANDIDATE_CHARS) return false
        return c.startsWith("candidate:", ignoreCase = true) || c.equals("end-of-candidates", ignoreCase = true)
    }
}
