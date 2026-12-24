package io.microduck.app.webrtc

import android.content.Context
import android.os.Handler
import android.os.Looper
import io.microduck.app.core.WebRtcConsumerSession
import io.microduck.app.core.WebRtcSignalling
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.webrtc.DataChannel
import org.webrtc.DefaultVideoDecoderFactory
import org.webrtc.EglBase
import org.webrtc.IceCandidate
import org.webrtc.MediaConstraints
import org.webrtc.MediaStreamTrack
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.RtpTransceiver
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import org.webrtc.SurfaceViewRenderer
import org.webrtc.VideoTrack
import java.util.UUID
import java.util.concurrent.TimeUnit

/**
 * WebRTC **只读视频 consumer**。
 *
 * 🔴 安全边界（一手 `docs/design/remote-webrtc.md:232/241`，本地快照）：
 * v0.15.1 信令零鉴权、ws:// 明文，"anyone on the same network has the robot and its camera...
 * **Not fine in a home**"。主线 (`pollen-main/docs/design/remote-webrtc.md:3-8`) 已把信令改
 * loopback-only，LAN 直连反而连不上。因此：
 *  · 本类只做 consumer —— 只收视频，[onDataChannel] 明确忽略控制通道，不注册任何消息处理；
 *  · 驾驶走 UDP netpad :4210 或 PC relay JSON-RPC，不从数据通道发命令（[WebRtcSignalling.DATA_CHANNEL_RPC_ALLOWED]=false）；
 *    control.69 BLE 拒绝 robot.move / robot.subscribe，不能把驾驶写成 BLE；
 *  · 只在 debug 构建 + 受控 LAN 可用（release 的 network_security_config 全禁明文）；
 *  · 连不上时如实报失败，不伪装成"已连接"，不回放占位画面。
 *
 * 协议解析在 core 纯 JVM 层 [WebRtcSignalling]，其嵌套字段形状尚 INTEROP_UNVERIFIED
 * （一手只有协议族表，未与真机对拍）；真机成功前 UI 必须标 UNVERIFIED。
 */
class WebRtcVideoClient(private val context: Context) {
    enum class State { IDLE, CONNECTING, LISTING, SESSION, CONNECTED, FAILED }

    data class Status(val state: State, val detail: String = "", val peerId: String? = null)

    var onStatus: ((Status) -> Unit)? = null

    /** 渲染视图由调用方加入布局；未拿到真实视频轨前保持透明，不画假取景框。 */
    val renderer: SurfaceViewRenderer by lazy {
        SurfaceViewRenderer(context).apply { setZOrderMediaOverlay(false) }
    }

    private val main = Handler(Looper.getMainLooper())
    private val clientId = "md-app-" + UUID.randomUUID().toString().take(8)
    private var egl: EglBase? = null
    private var factory: PeerConnectionFactory? = null
    private var pc: PeerConnection? = null
    private var ws: WebSocket? = null
    private var sessionId: String? = null
    private var producerId: String? = null
    private var rendererReady = false
    private var videoTrack: VideoTrack? = null

    private fun publish(state: State, detail: String = "", peerId: String? = producerId) {
        val s = Status(state, detail, peerId)
        main.post { onStatus?.invoke(s) }
    }

    /** host 为裸 IP/主机名；端口照抄一手 8443。返回后立即异步连接。 */
    fun connect(host: String) {
        if (ws != null) disconnect()
        sessionId = null
        producerId = null
        publish(State.CONNECTING, "信令 ws://$host:${WebRtcSignalling.SIGNALLING_PORT}（零鉴权，受控 LAN）")
        try {
            ensureFactory()
            val url = "ws://$host:${WebRtcSignalling.SIGNALLING_PORT}"
            val request = Request.Builder().url(url).build()
            val client = OkHttpClient.Builder()
                .connectTimeout(6, TimeUnit.SECONDS)
                .readTimeout(0, TimeUnit.MILLISECONDS)   // 长连接信令，不设 read 超时
                .build()
            ws = client.newWebSocket(request, object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: Response) {
                    webSocket.send(WebRtcSignalling.setPeerStatus(clientId))
                    publish(State.LISTING, "已进信令，等待 producer 列表")
                }

                override fun onMessage(webSocket: WebSocket, text: String) {
                    handle(text, webSocket)
                }

                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    // 主线安全默认把信令绑到 127.0.0.1，此处会连接失败；如实回报，不重试伪装。
                    publish(State.FAILED, "信令不可达：${t.message ?: "未知错误"}（可能是固件已改 loopback-only）")
                }

                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                    publish(State.FAILED, "信令关闭：$code $reason")
                }
            })
        } catch (t: Throwable) {
            publish(State.FAILED, "初始化失败：${t.message ?: t::class.java.simpleName}")
        }
    }

    private fun ensureFactory() {
        if (factory != null) return
        val e = EglBase.create().also { egl = it }
        PeerConnectionFactory.initialize(
            PeerConnectionFactory.InitializationOptions.builder(context)
                .createInitializationOptions()
        )
        factory = PeerConnectionFactory.builder()
            .setVideoDecoderFactory(DefaultVideoDecoderFactory(e.eglBaseContext))
            .createPeerConnectionFactory()
        main.post {
            try {
                renderer.init(e.eglBaseContext, null)
                renderer.setEnableHardwareScaler(true)
                rendererReady = true
            } catch (t: Throwable) {
                publish(State.FAILED, "渲染器初始化失败：${t.message ?: "未知错误"}")
            }
        }
    }

    private fun handle(text: String, socket: WebSocket) {
        when (val ev = WebRtcSignalling.parse(text)) {
            is WebRtcSignalling.Event.Welcome -> socket.send(WebRtcSignalling.list())
            is WebRtcSignalling.Event.ProducerList -> {
                val p = ev.producers.firstOrNull { it.id != null && it.id != clientId }
                val pid = p?.id   // 跨模块 public val 不可 smart cast，先取局部变量
                if (pid == null) {
                    publish(State.FAILED, "信令可达但没有 producer（mediad 未推流？）")
                } else {
                    producerId = pid
                    publish(State.LISTING, "发现 producer $pid，请求会话", pid)
                    socket.send(WebRtcSignalling.startSession(pid))
                }
            }
            is WebRtcSignalling.Event.SessionStarted -> {
                sessionId = ev.sessionId
                if (sessionId == null) {
                    publish(State.FAILED, "sessionStarted 缺 sessionId（协议形状未对拍）")
                } else {
                    publish(State.SESSION, "会话 ${sessionId} 已建立，等待 offer")
                    ensurePeerConnection()
                }
            }
            is WebRtcSignalling.Event.Offer -> {
                val sid = ev.sessionId ?: sessionId
                if (sid == null || pc == null) {
                    publish(State.FAILED, "收到 offer 但无会话/PeerConnection")
                } else if (!WebRtcConsumerSession.validSdp(ev.sdp)) {
                    // core FSM 的同款畸形/超长防御，避免 Android 层与 core 双实现漂移。
                    publish(State.FAILED, "offer SDP 畸形/超长，拒绝设置远端描述")
                } else {
                    answerOffer(socket, sid, ev.sdp)
                }
            }
            is WebRtcSignalling.Event.Ice -> {
                if (!WebRtcConsumerSession.validCandidate(ev.candidate)) {
                    publish(State.SESSION, "忽略畸形 ICE 候选（长度/格式）")
                } else {
                    val idx = ev.sdpMLineIndex ?: 0
                    pc?.addIceCandidate(IceCandidate(null, idx, ev.candidate))
                }
            }
            is WebRtcSignalling.Event.Ended -> publish(State.FAILED, "对端结束会话")
            is WebRtcSignalling.Event.Error -> publish(State.FAILED, "信令错误：${ev.details ?: "未说明"}")
            is WebRtcSignalling.Event.Unknown -> publish(State.SESSION, "忽略未知信令 ${ev.type}")
            null -> Unit
        }
    }

    private fun ensurePeerConnection() {
        if (pc != null) return
        val f = factory ?: return
        val config = PeerConnection.RTCConfiguration(emptyList()).apply {
            // 局域网直连无需 STUN/TURN（一手 remote-webrtc.md:687 "LAN-only needs none"）。
            sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN
        }
        pc = f.createPeerConnection(config, object : PeerConnection.Observer {
            override fun onIceCandidate(candidate: IceCandidate) {
                sessionId?.let { socketOrNull()?.send(WebRtcSignalling.ice(it, candidate.sdp, candidate.sdpMLineIndex)) }
            }

            override fun onIceConnectionChange(newState: PeerConnection.IceConnectionState) {
                if (newState == PeerConnection.IceConnectionState.CONNECTED ||
                    newState == PeerConnection.IceConnectionState.COMPLETED) attachVideo()
            }

            override fun onDataChannel(dataChannel: DataChannel) {
                // 🔴 安全闸门：机器人创建的 control 数据通道**只记录不订阅**。
                // 官方该通道可发 robot.move 等写类 RPC；本 App 驾驶一律走 BLE。
                publish(State.SESSION, "已忽略 WebRTC 控制通道 ${dataChannel.label()}（只读视频模式）")
            }

            override fun onSignalingChange(newState: PeerConnection.SignalingState) = Unit
            override fun onIceConnectionReceivingChange(receiving: Boolean) = Unit
            override fun onIceGatheringChange(newState: PeerConnection.IceGatheringState) = Unit
            override fun onIceCandidatesRemoved(candidates: Array<out IceCandidate>) = Unit
            override fun onAddStream(stream: org.webrtc.MediaStream) = Unit
            override fun onRemoveStream(stream: org.webrtc.MediaStream) = Unit
            // M150 一手 javap：default void onTrack(RtpTransceiver)，不是旧的 (track, streams)。
            override fun onTrack(transceiver: RtpTransceiver) = Unit
            override fun onRenegotiationNeeded() = Unit
            override fun onAddTrack(receiver: org.webrtc.RtpReceiver, streams: Array<out org.webrtc.MediaStream>) = Unit
        })
    }

    private fun socketOrNull(): WebSocket? = ws

    private fun answerOffer(socket: WebSocket, sid: String, sdp: String) {
        val connection = pc ?: return
        connection.setRemoteDescription(object : SdpObserver {
            override fun onSetSuccess() {
                connection.createAnswer(object : SdpObserver {
                    override fun onCreateSuccess(desc: SessionDescription) {
                        connection.setLocalDescription(object : SdpObserver {
                            override fun onSetSuccess() {
                                socket.send(WebRtcSignalling.answer(sid, desc.description))
                            }
                            override fun onSetFailure(msg: String?) = publish(State.FAILED, "setLocalDescription 失败：$msg")
                            override fun onCreateSuccess(desc: SessionDescription?) = Unit
                            override fun onCreateFailure(msg: String?) = Unit
                        }, desc)
                    }

                    // M150 一手 javap：createAnswer(SdpObserver, MediaConstraints) 必须传 constraints。
                    override fun onCreateFailure(msg: String?) = publish(State.FAILED, "createAnswer 失败：$msg")
                    override fun onSetSuccess() = Unit
                    override fun onSetFailure(msg: String?) = Unit
                }, MediaConstraints())
            }

            override fun onSetFailure(msg: String?) = publish(State.FAILED, "setRemoteDescription 失败：$msg")
            override fun onCreateSuccess(desc: SessionDescription?) = Unit
            override fun onCreateFailure(msg: String?) = Unit
        }, SessionDescription(SessionDescription.Type.OFFER, sdp))
    }

    /** 只在 ICE 真连上后挂轨；拿不到视频轨就保持占位，绝不画假画面。 */
    private fun attachVideo() {
        // 一手 javap：getTransceivers()/getReceiver()/track()；显式调用避开 Kotlin 属性解析歧义。
        val track = pc?.getTransceivers()?.firstOrNull { t ->
            t.getReceiver()?.track()?.kind() == MediaStreamTrack.VIDEO_TRACK_KIND
        }?.getReceiver()?.track() as? VideoTrack
        if (track == null) {
            publish(State.FAILED, "ICE 已连但无视频轨（INTEROP_UNVERIFIED）")
            return
        }
        videoTrack = track
        main.post {
            if (!rendererReady) {
                publish(State.FAILED, "ICE 已连但渲染器未就绪")
                return@post
            }
            track.addSink(renderer)
            publish(State.CONNECTED, "视频已接入（零鉴权 LAN，非安全通道）")
        }
    }

    fun disconnect() {
        ws?.close(1000, "client disconnect")
        ws = null
        videoTrack?.removeSink(renderer)
        videoTrack = null
        pc?.close()
        pc = null
        factory?.dispose()
        factory = null
        egl?.release()
        egl = null
        rendererReady = false
        main.post { try { renderer.release() } catch (_: Throwable) { } }
        publish(State.IDLE, "已断开")
    }
}
