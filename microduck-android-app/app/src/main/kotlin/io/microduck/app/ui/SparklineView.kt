package io.microduck.app.ui

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.util.AttributeSet
import android.view.View
import kotlin.math.max
import kotlin.math.min

/**
 * 监控大屏式迷你趋势线（2026-12-02）：一张 Stat 卡 = 一个大数 + 一条 30 点趋势。
 *
 * 数据纪律：点集由 [io.microduck.app.core.MetricHistory] 提供，缺数据就是空列表；
 * 这里**只画中心线**，不画 0 值折线、不编造历史。少于 2 点不构成趋势。
 * 颜色由调用方从 `md_*` token 传入，不在 View 内硬编码色板。
 */
class SparklineView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
) : View(context, attrs) {

    private val density = resources.displayMetrics.density
    private fun dp(v: Float) = (v * density)

    private val linePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        strokeWidth = dp(1.6f)
    }
    private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val emptyPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = dp(1f)
    }
    private val dotPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }

    private val points = ArrayList<Float>()
    private val linePath = Path()
    private val fillPath = Path()

    init {
        contentDescription = "迷你趋势线"
    }

    /** [tint] 为线条色，[emptyTint] 为无历史时的中心线色，均来自主题 token。 */
    fun setValues(next: List<Float>, tint: Int, emptyTint: Int) {
        points.clear()
        next.forEach { v -> if (!v.isNaN() && !v.isInfinite()) points.add(v) }
        linePaint.color = tint
        dotPaint.color = tint
        emptyPaint.color = emptyTint
        fillPaint.color = Color.argb(32, Color.red(tint), Color.green(tint), Color.blue(tint))
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width
        val h = height
        if (w <= 0 || h <= 0) return
        val pad = dp(3f)
        val innerW = w - pad * 2
        if (innerW <= 0) return

        if (points.size < 2) {
            // 无历史 / 单点：只画一条弱中心线，明确「没有趋势」，不假装数据是平的。
            canvas.drawLine(pad, h / 2f, w - pad, h / 2f, emptyPaint)
            return
        }

        var lo = Float.POSITIVE_INFINITY
        var hi = Float.NEGATIVE_INFINITY
        points.forEach { v -> lo = min(lo, v); hi = max(hi, v) }
        val span = hi - lo
        val usableH = h - pad * 2
        val yOf = { v: Float ->
            if (span <= 0f) h / 2f else h - pad - ((v - lo) / span) * usableH
        }

        linePath.reset()
        points.forEachIndexed { i, v ->
            val x = pad + innerW * i / (points.size - 1)
            val y = yOf(v)
            if (i == 0) linePath.moveTo(x, y) else linePath.lineTo(x, y)
        }
        canvas.drawPath(linePath, linePaint)

        fillPath.set(linePath)
        fillPath.lineTo(w - pad, h - pad)
        fillPath.lineTo(pad, h - pad)
        fillPath.close()
        canvas.drawPath(fillPath, fillPaint)

        val lastX = w - pad
        val lastY = yOf(points.last())
        canvas.drawCircle(lastX, lastY, dp(2.2f), dotPaint)
    }
}
