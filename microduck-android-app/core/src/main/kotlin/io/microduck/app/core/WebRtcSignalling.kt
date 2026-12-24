package io.microduck.app.core

import com.google.gson.JsonObject
import com.google.gson.JsonParser

/**
 * WebRTC 信令协议（只读 consumer）——纯 JVM，可脱离 Android 真编译真测。
 *
 * ── 一手依据（本地快照，无编造引用）──
 * · `.upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full/docs/design/remote-webrtc.md:425-438`
 *   "From `gst-plugins-rs` 0.15.3, `net/webrtc/protocol` — the wire is JSON with a `type` tag,
 *   camelCase"；表格列出 peer→server 与 server→peer 的消息族。
 * · 同文档 :232 "No gate in the first version. A peer that reaches the signalling server can
 *   start a session, drive the robot, and see through its camera."；:241 "Fine on a bench and
 *   in an office. **Not fine in a home**"。
 * · 同文档 :219 `webrtcsink` signaller 默认 `ws://127.0.0.1:8443`，v0.15.1 "binds on all
 *   interfaces" ⇒ LAN 可达。
 * · `pollen-main/docs/design/remote-webrtc.md:3-8` **Security update (production candidate)**：
 *   "mediad now binds its signalling, control and HTTP console/snapshot listeners to 127.0.0.1
 *   by default... Direct LAN WebRTC and http://<robot>:8080/ no longer work with the secure
 *   default"。⇒ 板子若刷主线新固件，LAN 直连会失败；本客户端不得假装已连通。
 *
 * ── 安全边界（本实现刻意收紧）──
 * 官方协议允许 consumer 通过 `control` datachannel 发与 BLE 相同的 JSON-RPC（会驱动机器人）。
 * 本客户端**只接视频**：[DATA_CHANNEL_RPC_ALLOWED] 恒 false，任何写或读 RPC 都不从数据通道发。
 * 驾驶走 TCP relay 上的 JSON-RPC 或 UDP netpad `:4210`，不走 BLE `robot.move`
 * （control.69 BLE 拒绝），视频只是观察面。
 * 信令零鉴权 + ws:// 明文 ⇒ 仅 debug 构建、仅受控 LAN 可用；release 明文全禁。
 *
 * ── 互操作状态 ──
 * 协议族与方向有一手表格；**具体嵌套字段形状（`sdp`/`ice` 子对象）尚未与真机对拍**，
 * 记为 INTEROP_UNVERIFIED。解析器对候选键宽容，收到不认识的形状不造假。
 */
object WebRtcSignalling {
    const val SIGNALLING_PORT = 8443
    const val ROLE_CONSUMER = "consumer"
    /** 本 App 永不在 WebRTC 数据通道上发任何 RPC（含只读）。驾驶走 TCP relay 或 UDP netpad。 */
    const val DATA_CHANNEL_RPC_ALLOWED = false
    const val SECURITY_NOTICE =
        "WebRTC 信令零鉴权且为明文 ws://：同网段任何人可查看画面或驾驶。仅受控 LAN 使用。"

    /** server→peer 事件；未知 type 保留原文，不猜测语义。 */
    sealed class Event {
        data class Welcome(val peerId: String?) : Event()
        data class ProducerList(val producers: List<Producer>) : Event()
        data class SessionStarted(val peerId: String?, val sessionId: String?) : Event()
        data class Offer(val sessionId: String?, val sdp: String) : Event()
        data class Ice(val sessionId: String?, val candidate: String, val sdpMLineIndex: Int?) : Event()
        data class Ended(val sessionId: String?) : Event()
        data class Error(val details: String?) : Event()
        data class Unknown(val type: String) : Event()
    }

    data class Producer(val id: String?, val meta: String?)

    private fun str(o: JsonObject, vararg keys: String): String? = keys
        .firstOrNull { o.has(it) && o.get(it).isJsonPrimitive && !o.get(it).isJsonNull }
        ?.let { o.get(it).asJsonPrimitive.asString }

    private fun int(o: JsonObject, vararg keys: String): Int? = keys
        .firstOrNull { o.has(it) && o.get(it).isJsonPrimitive && o.get(it).asJsonPrimitive.isNumber }
        ?.let { o.get(it).asJsonPrimitive.asInt }

    /** 解析一行信令。空白/非 JSON/无 type → null（不造假事件）。 */
    fun parse(line: String?): Event? {
        if (line.isNullOrBlank()) return null
        val o = try {
            JsonParser.parseString(line).asJsonObject
        } catch (_: Exception) {
            return null
        }
        return when (str(o, "type")) {
            "welcome" -> Event.Welcome(str(o, "peerId", "peer_id"))
            "list" -> Event.ProducerList(
                o.get("producers")?.takeIf { it.isJsonArray }?.asJsonArray?.mapNotNull { e ->
                    if (!e.isJsonObject) return@mapNotNull null
                    val p = e.asJsonObject
                    Producer(str(p, "id", "peerId"), str(p, "meta"))
                }.orEmpty()
            )
            "sessionStarted" -> Event.SessionStarted(
                str(o, "peerId", "peer_id"), str(o, "sessionId", "session_id")
            )
            "peer" -> parsePeer(o)
            "endSession" -> Event.Ended(str(o, "sessionId", "session_id"))
            "startSession" -> Event.Ended(str(o, "sessionId", "session_id")) // 对端关闭：同族处理
            "error" -> Event.Error(str(o, "details", "message", "error"))
            null -> null
            else -> Event.Unknown(str(o, "type")!!)
        }
    }

    /**
     * `peer` 同时承载 SDP 与 ICE。手边只有一手协议族表，嵌套字段名未真机对拍
     * ⇒ 逐候选器读取，任何一路命中即用，全不命中返回 null（不编造 offer）。
     */
    private fun parsePeer(o: JsonObject): Event? {
        val sid = str(o, "sessionId", "session_id")
        val sdp = o.get("sdp")
        if (sdp != null && sdp.isJsonObject) {
            val so = sdp.asJsonObject
            val type = str(so, "type")
            val text = str(so, "sdp")
            if (type == "offer" && !text.isNullOrEmpty()) return Event.Offer(sid, text)
            // answer 是 producer 对我们 offer 的回包；本实现不发 offer，收到也不当 offer 用。
        }
        val ice = o.get("ice")
        if (ice != null && ice.isJsonObject) {
            val io = ice.asJsonObject
            // 只从候选字段取；不能把 sdpMid 混进候选键——缺 candidate 时
            // 会把 "0" 当候选文本造出一个看似合法的 ICE 事件。
            val cand = str(io, "candidate", "candidateText")
            if (!cand.isNullOrEmpty()) {
                return Event.Ice(sid, cand, int(io, "sdpMLineIndex", "sdp_m_line_index"))
            }
        }
        // 兼容扁平形状（部分 gst 版本直接把 candidate 放在 peer 层）。
        val flat = str(o, "candidate")
        if (!flat.isNullOrEmpty()) return Event.Ice(sid, flat, int(o, "sdpMLineIndex"))
        return null
    }

    // ── peer → server 构造函数（全部无副作用，便于 JVM 真测）──

    fun setPeerStatus(peerId: String, roles: List<String> = listOf(ROLE_CONSUMER),
                      meta: Map<String, String> = emptyMap()): String = buildString {
        append("{\"type\":\"setPeerStatus\",\"peerId\":\"").append(escape(peerId)).append("\"")
        append(",\"roles\":[")
        append(roles.joinToString(",") { "\"${escape(it)}\"" })
        append("],\"meta\":{")
        append(meta.entries.joinToString(",") { "\"${escape(it.key)}\":\"${escape(it.value)}\"" })
        append("}}")
    }

    fun list(): String = "{\"type\":\"list\"}"

    /** consumer 只发 peerId，不附带 offer —— 机器人（producer）发 offer，我们回 answer。 */
    fun startSession(peerId: String): String =
        "{\"type\":\"startSession\",\"peerId\":\"${escape(peerId)}\"}"

    fun endSession(sessionId: String): String =
        "{\"type\":\"endSession\",\"sessionId\":\"${escape(sessionId)}\"}"

    fun answer(sessionId: String, sdp: String): String = buildString {
        append("{\"type\":\"peer\",\"sessionId\":\"${escape(sessionId)}\"")
        append(",\"sdp\":{\"type\":\"answer\",\"sdp\":\"${escape(sdp)}\"}}")
    }

    fun ice(sessionId: String, candidate: String, sdpMLineIndex: Int): String = buildString {
        append("{\"type\":\"peer\",\"sessionId\":\"${escape(sessionId)}\"")
        append(",\"ice\":{\"candidate\":\"${escape(candidate)}\"")
        append(",\"sdpMLineIndex\":").append(sdpMLineIndex).append("}}")
    }

    private fun escape(s: String): String = s.replace("\\", "\\\\")
        .replace("\"", "\\\"").replace("\n", "\\n").replace("\r", "\\r")
}
