package io.microduck.app.core

import kotlin.math.abs
import kotlin.math.sqrt

/**
 * 真数字孪生的输入模型（纯 JVM，零 Android 依赖，可被 core 自检真跑）。
 *
 * ── 为什么单独一层，不直接在 View 里读 StateSnapshot ──
 * 项目铁律：视图层在 JVM 自检里是 stub，渲染/判定逻辑必须下沉到 core 才能真跑断言。
 * 本类把「一帧 robot.state → 孪生可用的关节位姿 + 健康语义 + 数据可信度」的映射
 * 收敛成纯函数，View 只消费结果。
 *
 * ── 数据真实性分层（UNVERIFIED != PASS、COLLECTED != PASS）──
 *  · joints[15] 实测关节角（弧度）来自一手 `RobotState::joints`，历史真帧实测 len=15。
 *    缺失(null/长度≠15) ⇒ [jointAnglesRad]=null ⇒ 孪生保持静态基准姿态，不造假动画。
 *  · targets[15] 是**命令**角，只用来算跟踪误差，绝不冒充实际角。
 *  · gravity 权威路径 `safety.gravity`；模长过小([MIN_VALID_GRAVITY_NORM])是 serde default
 *    假值 [0,0,0]，视为未上报。倾角只做「低置信提示」，不画假地平线、不冒充高频姿态
 *    （一手两种口径 asin(gx/gy)/acos(-gz/|g|) 并存，未定）。
 *  · currents_ma 是电流**幅值**（方向在总线驱动里被 .abs() 丢弃），只作「出力强弱」，
 *    绝不反推受力方向；空数组=未上报≠零负载。
 *  · t_ns 单调钟与 age 用于判断数据新鲜度；无时间戳一律 UNVERIFIED。
 */
data class TwinState(
    /** 实测关节角（弧度，15 路，索引=JOINT_PARTS）；null=不可驱动。 */
    val jointAnglesRad: List<Double>?,
    /** 命令角（弧度，15 路）；null=未上报。 */
    val targetAnglesRad: List<Double>?,
    /** 每路跟踪误差 |joints-targets|（弧度）；命令或实测缺失即该路 null。 */
    val trackingErrorRad: List<Double?>?,
    /** 头部四角 [neck_pitch, head_pitch, head_yaw, head_roll]（弧度）；null=未上报。 */
    val headAnglesRad: DoubleArray?,
    /** 机身航向（弧度，来自 odom.yaw）；null=无航向，禁止用自转冒充。 */
    val yawRad: Double?,
    /** 有效重力向量（模长达标）；null=未上报/假值。 */
    val gravity: DoubleArray?,
    /** 每路出力 0..1（电流幅值相对峰值归一化）；全 null=未上报。电流不含方向。 */
    val activity: List<Double?>?,
    /**
     * 板端 FK 算好的每 body 绝对位姿（15 body，pos 米 + Hamilton quat）。
     *每项 DoubleArray(7)=[px,py,pz,qw,qx,qy,qz]。null=老 daemon 未发(v25 前)/长度≠15。
     * 这是比 [jointAnglesRad] 更精确的孪生驱动源（板端精确 FK vs 本地近似轴）。
     */
    val skeletonPoses: List<DoubleArray>?,
    /** 数据来源：真机 / Mock 演示 / 无数据。Mock 一律不得冒充真机姿态。 */
    val source: TwinSource,
    /** 数据是否足以驱动「真」关节孪生：joints 齐全且来源为真机。 */
    val jointsDrivable: Boolean,
    /** 是否可用 skeleton 精确驱动：真机 && skeleton 15 body 齐全。优先于 joints 近似。 */
    val skeletonDrivable: Boolean,
    /** 嵌入式免责/边界说明，UI 必须呈现，防止把可视化当判据。 */
    val caveats: List<String>,
) {
    /** 该关节是否超跟踪误差阈值（缺证据返回 false，不告警）。 */
    fun trackingWarn(index: Int): Boolean =
        trackingErrorRad?.get(index)?.let { it > TRACK_WARN_RAD } == true

    companion object {
        /** 跟踪误差超过此角（弧度）标为异常；一手站立五项判据用 0.07 rad。 */
        const val TRACK_WARN_RAD = 0.07

        /**
         * 由一帧 StateSnapshot + 来源标记构造。不修改任何输入，不输出 PASS 字样。
         * [isDemo]=true 时即便字段齐全也标 DEMO，jointsDrivable=false。
         */
        fun from(s: StateSnapshot?, isDemo: Boolean): TwinState {
            if (s == null) return TwinState(
                null, null, null, null, null, null, null,
                null, TwinSource.NONE, false, false,
                listOf("无状态帧 ⇒ 孪生保持静态基准姿态；未连接不等于正常"),
            )
            val caveats = mutableListOf<String>()
            val j = s.joints?.takeIf { it.size == StateSnapshot.JOINT_COUNT }
            val t = s.targets?.takeIf { it.size == StateSnapshot.JOINT_COUNT }
            val err: List<Double?>? = if (j != null || t != null) {
                List(StateSnapshot.JOINT_COUNT) { i ->
                    val a = j?.get(i); val b = t?.get(i)
                    if (a != null && b != null) abs(a - b) else null
                }
            } else null

            val g = s.gravity?.takeIf { it.size >= 3 && validGravity(it) }
            if (g == null) caveats += "重力未上报或为 serde default 假值 ⇒ 不画倾角/地平线"
            else caveats += "倾角仅低置信提示（一手两种口径并存），非高频姿态、不作判定依据"

            val act: List<Double?>? = s.currentsMa?.let { currents ->
                val peak = currents.maxOf { abs(it) }
                if (peak <= 0.0) currents.map { null }
                else currents.map { (abs(it) / peak).coerceIn(0.0, 1.0) }
            }
            if (act == null || act.all { it == null }) caveats += "电流幅值未上报 ⇒ 不出力着色；电流无方向，不反推受力"

            val head = s.head?.takeIf { it.size == 4 }
            if (head == null) caveats += "头部四角未上报 ⇒ 头部保持基准姿态"
            if (s.odomYaw == null) caveats += "无 odom 航向 ⇒ 保持原缓慢自转并标注「非 IMU 姿态」"

            val source = if (isDemo) TwinSource.DEMO else TwinSource.REAL
            val drivable = source == TwinSource.REAL && j != null
            if (drivable) caveats += "关节角来自 robot.state.joints（实测），非命令角 targets"
            else if (source == TwinSource.DEMO) caveats += "演示夹具 · 非实机读数，关节位姿不可作真机证据"

            // skeleton 精确驱动：真机 + 15 body 齐全。老 daemon(v25 前)不发该字段 ⇒ fallback joints 近似。
            val skel = s.skeleton?.takeIf { it.size == StateSnapshot.SKELETON_BODY_COUNT }
            val skelDrivable = source == TwinSource.REAL && skel != null
            if (skelDrivable) caveats += "骨骼位姿来自 robot.state.skeleton（板端精确 FK，trunk frame）"
            else if (source == TwinSource.REAL) caveats += "skeleton 未上报(v25 前老 daemon) ⇒ 退回关节角近似孪生，精度较低"

            return TwinState(
                jointAnglesRad = j,
                targetAnglesRad = t,
                trackingErrorRad = err,
                headAnglesRad = head?.toDoubleArray(),
                yawRad = s.odomYaw,
                gravity = g?.toDoubleArray(),
                activity = act,
                skeletonPoses = skel,
                source = source,
                jointsDrivable = drivable,
                skeletonDrivable = skelDrivable,
                caveats = caveats,
            )
        }

        private fun validGravity(g: List<Double>): Boolean {
            val norm = sqrt(g[0] * g[0] + g[1] * g[1] + g[2] * g[2])
            return norm >= StateSnapshot.MIN_VALID_GRAVITY_NORM
        }
    }
}

enum class TwinSource { REAL, DEMO, NONE }
