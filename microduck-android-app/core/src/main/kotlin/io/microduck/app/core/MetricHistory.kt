package io.microduck.app.core

import java.util.ArrayDeque

/**
 * 迷你趋势线的真实历史缓冲（2026-12-02，监控大屏三要素之一）。
 *
 * 来源纪律：只接收**已经读到的实机数值**；null / NaN / Infinity 一律丢弃，
 * 不用 0 补点 —— 「未上报」与「零负载」不是一个量（见 [StateSnapshot.currentText]）。
 * 缓冲区空时 UI 必须显示「无历史」，不得画出一条假平线。
 *
 * 采样节奏由调用方（MainViewModel）控制：状态帧可能几十 Hz，趋势线只按 1s 采样，
 * 避免把 30 点窗口在半秒内填满、看不出趋势。
 */
class MetricHistory(private val capacity: Int) {
    private val values = ArrayDeque<Float>()

    init {
        require(capacity > 0) { "MetricHistory capacity must be positive" }
    }

    /** 丢掉非法点；合法点入队，超过容量从最旧一侧淘汰。 */
    fun add(value: Double?) {
        if (value == null || value.isNaN() || value.isInfinite()) return
        val v = value.toFloat()
        if (v.isNaN() || v.isInfinite()) return
        if (values.size == capacity) values.removeFirst()
        values.addLast(v)
    }

    /** 返回当前窗口的副本，按时间从旧到新；UI 只读，不能反向污染缓冲。 */
    fun values(): List<Float> = values.toList()

    fun clear() { values.clear() }

    val size: Int get() = values.size
}
