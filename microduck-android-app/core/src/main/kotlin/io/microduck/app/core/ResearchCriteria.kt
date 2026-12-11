package io.microduck.app.core

/**
 * 研究判据状态清单（纯 JVM，零 Android 依赖）。
 *
 * ── 为什么是「状态”而不是「结论」──
 * 这些判据是 PC 端离线工具 / 一手研究的产物。App 运行时拿不到它们的实时执行结论，
 * 若硬编码一个静态 PASS 就是「过期结论冒充当前真机状态」= 假绿。故本清单只呈现：
 *  · 判据名 + 它判什么（让用户知道有哪些尺子）；
 *  · 当前可验证性状态（真机已验收 / 需 50Hz 帧 / 需板端写 / 仅源码核对）；
 *  · 一律不写 PASS/FAIL 结论，状态是"能不能验"，不是"验过了没过"。
 *
 * 状态语义严格对齐项目铁律 `UNVERIFIED != PASS`、`COLLECTED != PASS`。
 */
object ResearchCriteria {

    enum class Verifiability(val label: String) {
        ON_DEVICE("真机已验收"),
        NEED_50HZ("需 50Hz 原始帧"),
        NEED_BOARD_WRITE("需板端写/摆姿"),
        SOURCE_ONLY("仅源码/离线核对"),
        UNVERIFIED("未验证"),
    }

    data class Criterion(val name: String, val what: String, val status: Verifiability)

    /** 判据清单：与 .workbuddy/scripts/microduck-stable-motion/ 工具一一对应。 */
    val ALL: List<Criterion> = listOf(
        Criterion("数字孪生·关节驱动", "joints[15] 实测角驱动网格位姿", Verifiability.ON_DEVICE),
        Criterion("IMU 姿态-陀螺一致性", "dg/dt=−ω×g，20ms 外推差>5°即姿态撒谎", Verifiability.NEED_50HZ),
        Criterion("转向权威", "指令 yaw vs odom 实测 + 关节幅度比", Verifiability.NEED_50HZ),
        Criterion("陀螺融合移植性", "BNO085 参数不可照搬 LSM6DSV16X", Verifiability.SOURCE_ONLY),
        Criterion("跨帧证据分辨率", "控制环 50Hz ≠ 落盘 8.4Hz", Verifiability.SOURCE_ONLY),
        Criterion("0x0B 零位重校", "(after−(pre−target)) mod 4096==0", Verifiability.NEED_BOARD_WRITE),
        Criterion("deadman 物理矛盾", "applied=0 不等于静止，须看 odom", Verifiability.NEED_50HZ),
        Criterion("站立五项", "fallen/gz/gain/非零增益/关节误差≤0.07rad", Verifiability.NEED_BOARD_WRITE),
    )

    /** 状态汇总：按可验证性分组计数（UI 可显示"X 项需 50Hz / Y 项需板"）。 */
    fun summary(): Map<Verifiability, Int> =
        ALL.groupingBy { it.status }.eachCount()

    /** 是否存在任何"真机已验收"判据（无则 UI 不得暗示整套已验证）。 */
    fun hasOnDeviceVerified(): Boolean = ALL.any { it.status == Verifiability.ON_DEVICE }
}
