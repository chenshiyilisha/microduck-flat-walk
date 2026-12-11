package io.microduck.app.core

import kotlin.math.roundToInt

/**
 * ToF 8×8 距离显示（纯 JVM，零 Android 依赖）。
 *
 * ── 单位口径（用户 2026-11 定规：距离用厘米）──
 * `TofZone.Range.meters` 由 `distance_mm/1000` 得来；本类统一转**厘米**显示。
 *
 * ── 标定诚实边界（一手 docs/active/microduck-ToF测距标定SOP…2026-12-03 §8.4/8.5）──
 *  · 三点裸传感器标定系数 scale=1.0218421052631579 / offset_mm=4.868421052631599，
 *    公式 `true_est = (measured - offset_mm) / scale`（measured 单位 mm）。
 *  · 🔴 原黑盖装回后该系数**不适用**（挡光回波变化），文档明确标 `BLOCKED_BY_COVER /
 *    UNVERIFIED`。故 [applyCalibration] 默认 false：App 显示 raw 距离厘米并注明未套标定。
 *  · 只有用户在拆盖/合规 IR-pass 盖且重新验证标定时才允许打开，且 UI 必须显示标定状态。
 *  · 测距能力本身 UNVERIFIED 时不显示成有效精确距离，格内保留三态语义（有效/空/失败）。
 */
object TofDisplay {
    const val CALIB_SCALE = 1.0218421052631579
    const val CALIB_OFFSET_MM = 4.868421052631599

    /** raw 距离(米) → 厘米（四舍五入整数，8×8 格子只放得下整数厘米）。 */
    fun rawCm(meters: Double): Int = (meters * 100.0).roundToInt().coerceAtLeast(0)

    /** 可选标定：raw 距离(米) → 补偿后厘米；调用方须先确认盖片状态与标定有效性。 */
    fun calibratedCm(meters: Double): Int {
        val measuredMm = meters * 1000.0
        val trueMm = (measuredMm - CALIB_OFFSET_MM) / CALIB_SCALE
        return (trueMm / 10.0).roundToInt().coerceAtLeast(0)
    }

    /** 格内文本：厘米带单位后缀区分，三态由调用方按 TofZone 决定。 */
    fun cellText(meters: Double, calibrated: Boolean = false): String =
        "${if (calibrated) calibratedCm(meters) else rawCm(meters)}cm"

    /** 近=暖、远=冷：仅定性色阶三档，具体距离写在格内；阈值单位厘米。 */
    enum class DistanceBand { NEAR, MID, FAR }
    fun band(meters: Double): DistanceBand {
        val cm = rawCm(meters)
        return when {
            cm < 30 -> DistanceBand.NEAR
            cm < 70 -> DistanceBand.MID
            else -> DistanceBand.FAR
        }
    }
}
