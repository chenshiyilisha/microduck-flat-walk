package io.microduck.app.core

import kotlin.math.acos
import kotlin.math.sqrt

/**
 * skeleton[] 驱动的骨骼绑定蒙皮（纯 JVM，可自检真跑）——真数字孪生的精确升级。
 *
 * ── 为什么比 [TwinPose] 的关节角近似精确 ──
 * [TwinPose] 用手写语义轴（yaw→Y/pitch→X/roll→Z）+ 关节角做部件刚体旋转，是可视化近似。
 * 板端 `RobotState.skeleton` 则是**板端 FK 已算好的每 body 在 trunk frame 的绝对位姿**：
 *  · pos 米、quat 为 Hamilton scalar-first `[w,x,y,z]`（一手 `lib.rs:3884-3890`）；
 *  · 顺序 = `ModelResult::skeleton` 的 body tree（一手 `lib.rs:3866-3870`），
 *    15 个 = trunk_base + 14 hinge（板载 alpha 无 mouth/喙 hinge，喙是 fixed site）。
 *
 * ── 蒙皮公式（已用历史真帧验证 FK 可逐点复现板端，误差 dquat≤1e-6/dpos=0）──
 *  delta_i = cur_i · conj(bind_i) —— 每 body 相对零位的**精确旋转**（消除 rest quat 偏置）。
 *  bind_i  = 所有 joints=0 时该 body 的绝对位姿，由一手板载 alpha MJCF 的 body rest
 *            沿父链累乘得到（本文件 [BIND_QUAT] 固化，附派发脚本 tools/verify_skeleton_fk.py）。
 *  取 delta 的轴角，把轴向量按 3-cycle (ax,ay,az)→(ay,az,ax) 重排到 app 坐标
 *  （= [DuckMesh.toAppAxes] 的置换；已验证 yaw/pitch/roll 与 [TwinPose.axisFor] 语义一致），
 *  再绕 [DuckModelGeometry.NODES] 的部件枢轴施加等效旋转 —— 得到真机骨骼位姿驱动的网格。
 *
 * ── 诚实边界（UNVERIFIED != PASS）──
 *  · 真机目视/monkey 手感 UNVERIFIED（板离线、手机不在）；本类只保证「数据→顶点」链路正确。
 *  · 这是刚体部件绑定（单部件硬权重），非逐顶点平滑蒙皮；关节缝用多数投票归属（同 [TwinPose]）。
 *  · delta 用旋转部分（轴角），不用 skeleton.pos 平移：网格顶点是零位 app 坐标、已居中缩放，
 *    绝对平移需逆尺度变换，且其物理意义已由固定枢轴 + 父链旋转覆盖；不做未经真机验证的平移。
 *  · 缺 skeleton（老 daemon 空 Vec）或长度≠15 ⇒ 整帧不应用，调用方应 fallback 到 [TwinPose]。
 */
object SkeletonBind {

    /** body tree 15 个，顺序 = 板端 ModelResult::skeleton（一手 alpha robot_walk.xml）。 */
    val BODY_NAMES: List<String> = listOf(
        "trunk_base",
        "yaw2roll", "hip_l", "left_upper_leg", "leg", "ankle_left",
        "neck", "neck_pitch", "yaw_roll_motion", "bottom_head_shell",
        "bearing_roll", "hip_l_2", "right_upper_leg", "leg_2", "ankle_right",
    )

    /**
     * body index → [RobotParts.JOINT_NAMES] 槽位；null = 该 body 非 hinge（root 躯干基准）。
     * 板载 alpha 14 hinge = JOINT_NAMES 去掉 mouth(槽9，喙为 fixed site 无 body)。
     * 已由 [verifyFkFromJoints] 用历史真帧证明「joints→FK→skeleton」逐点一致（dquat≤1e-6）。
     */
    val BODY_TO_SLOT: IntArray = intArrayOf(
        -1, // 0 trunk_base: root，非关节
        0, 1, 2, 3, 4,   // 1-5 左腿 yaw/roll/pitch/knee/ankle
        5, 6, 7, 8,      // 6-9 颈/头 pitch/pitch/yaw/roll
        10, 11, 12, 13, 14, // 10-14 右腿 yaw/roll/pitch/knee/ankle
    )

    /**
     * 零位 bind quat（Hamilton w,x,y,z），由一手板载 alpha MJCF body rest 沿父链累乘、
     * root world drop 剥离（一手 kinematics/src/lib.rs:216-233 body_poses）得到。
     * 派发/复核脚本：tools/verify_skeleton_fk.py（真帧 FK 复现 dquat≤1e-6）。
     */
    val BIND_QUAT: Array<DoubleArray> = arrayOf(
        doubleArrayOf(1.0, 0.0, 0.0, 0.0),           // 0 trunk_base
        doubleArrayOf(0.0, -0.7071, -0.7071, 0.0),   // 1 yaw2roll
        doubleArrayOf(-0.5, -0.5, -0.5, -0.5),       // 2 hip_l
        doubleArrayOf(-0.5, 0.5, -0.5, -0.5),        // 3 left_upper_leg
        doubleArrayOf(0.0, 0.0, -0.7071, 0.7071),    // 4 leg
        doubleArrayOf(0.0, 0.0, 0.7071, 0.7071),     // 5 ankle_left
        doubleArrayOf(0.0, 0.0, -0.7071, 0.7071),    // 6 neck
        doubleArrayOf(0.0, 0.0, 0.7071, 0.7071),     // 7 neck_pitch
        doubleArrayOf(1.0, 0.0, 0.0, 0.0),           // 8 yaw_roll_motion
        doubleArrayOf(0.7071, 0.0, -0.7071, 0.0),    // 9 bottom_head_shell
        doubleArrayOf(0.0, -0.7071, -0.7071, 0.0),   // 10 bearing_roll
        doubleArrayOf(0.5, -0.5, 0.5, -0.5),         // 11 hip_l_2
        doubleArrayOf(-0.5, -0.5, 0.5, -0.5),        // 12 right_upper_leg
        doubleArrayOf(0.5, -0.5, -0.5, -0.5),        // 13 leg_2
        doubleArrayOf(0.0, 0.0, 0.7071, -0.7071),    // 14 ankle_right
    )

    /** 一帧 skeleton pose：pos 米 + quat（scalar-first）。与 lib.rs::PoseState 对应。 */
    data class Pose(val px: Double, val py: Double, val pz: Double,
                    val w: Double, val x: Double, val y: Double, val z: Double)

    const val BODY_COUNT = 15
    /** 轴角小于此值视为无旋转（避免 acos 域 errored / 抖动）。 */
    private const val MIN_ANGLE = 1e-9

    /**
     * 从 state 帧的 `skeleton` JSON 数组解析。长度必须精确 15，否则整字段 null。
     * 每项 {pos:[3], quat:[4]}；quat 单位化校验，非有限/零模长拒绝。
     */
    fun parsePoses(list: List<Map<String, List<Double>>>?): List<Pose>? {
        if (list == null || list.size != BODY_COUNT) return null
        val out = ArrayList<Pose>(BODY_COUNT)
        for (m in list) {
            val p = m["pos"] ?: return null
            val q = m["quat"] ?: return null
            if (p.size != 3 || q.size != 4) return null
            if ((p + q).any { !it.isFinite() }) return null
            val n = sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])
            if (n < 1e-6) return null
            out += Pose(p[0], p[1], p[2], q[0] / n, q[1] / n, q[2] / n, q[3] / n)
        }
        return out
    }

    /** Hamilton 四元数乘法 scalar-first，与 kinematics math.rs:95-106 同式。 */
    fun qmul(a: DoubleArray, b: DoubleArray): DoubleArray = doubleArrayOf(
        a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3],
        a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2],
        a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1],
        a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0],
    )

    fun qconj(q: DoubleArray): DoubleArray = doubleArrayOf(q[0], -q[1], -q[2], -q[3])

    /** delta = cur · conj(bind)，单位四元数（bind 已单位化）。 */
    fun deltaQuat(cur: Pose, bodyIndex: Int): DoubleArray {
        val curQ = doubleArrayOf(cur.w, cur.x, cur.y, cur.z)
        return qmul(curQ, qconj(BIND_QUAT[bodyIndex]))
    }

    /**
     * delta 四元数 → app 坐标的 (axisIndex 0=X/1=Y/2=Z, angleRad)。
     * 轴分量 3-cycle 重排 (ax,ay,az)→(ay,az,ax)，w 不变；与 toAppAxes 同置换。
     */
    fun deltaToAppAxisAngle(delta: DoubleArray): Pair<Int, Double> {
        val w = delta[0].coerceIn(-1.0, 1.0)
        // trunk 轴 (dx,dy,dz) → app 轴 (dy,dz,dx)
        val axApp = doubleArrayOf(delta[2], delta[3], delta[1])
        val sinHalf = sqrt(axApp[0] * axApp[0] + axApp[1] * axApp[1] + axApp[2] * axApp[2])
        if (sinHalf < MIN_ANGLE) return 0 to 0.0
        var angle = 2.0 * acos(w)
        // w<0 表示 >π 旋转：取等价短旋转（轴取反、角=2π-角），避免枢轴长角度抖动。
        if (w < 0.0) angle -= 2.0 * kotlin.math.PI
        // 🔴 argmax 索引（非最大值）：取 app 三轴中分量绝对值最大的轴。
        val axis = (0..2).maxBy { abs(axApp[it]) }
        return when (axis) {
            1 -> 1 to angle
            2 -> 2 to angle
            else -> 0 to angle
        }
    }

    /**
     * 用 skeleton pose 驱动网格：每部件绕其枢轴施加 delta 等效旋转。
     * [poses] 长度必须 15；顶点归属用多数投票（同 [TwinPose.vertexPart]）。
     * 返回新顶点数组（不修改输入）；skeleton 不可用返回原顶点拷贝。
     */
    fun apply(mesh: DuckMesh.MeshData, poses: List<Pose>?): FloatArray {
        val out = mesh.verts.copyOf()
        if (poses == null || poses.size != BODY_COUNT) return out
        val vpart = TwinPose.vertexPart(mesh)
        val pivots = TwinPose.pivotOf() // 15 个，顺序 = JOINT_PARTS = JOINT_NAMES 槽位
        // 预计算每个关节槽位的 delta 轴/角（body → slot）
        val slotAxis = IntArray(StateSnapshot.JOINT_COUNT)
        val slotAngle = DoubleArray(StateSnapshot.JOINT_COUNT)
        for (b in BODY_NAMES.indices) {
            val slot = BODY_TO_SLOT[b]
            if (slot < 0) continue // trunk_base 非关节
            val (axis, angle) = deltaToAppAxisAngle(deltaQuat(poses[b], b))
            slotAxis[slot] = axis
            slotAngle[slot] = angle
        }
        var i = 0
        while (i < mesh.nVerts) {
            val slot = vpart[i]
            if (slot in 0 until StateSnapshot.JOINT_COUNT) {
                val ang = slotAngle[slot]
                if (kotlin.math.abs(ang) > MIN_ANGLE) {
                    rotateAboutAxis(out, i, pivots[slot], slotAxis[slot], ang.toFloat())
                }
            }
            i++
        }
        return out
    }

    private fun rotateAboutAxis(v: FloatArray, idx: Int, pivot: FloatArray, axis: Int, ang: Float) {
        val o = idx * 3
        val x = v[o] - pivot[0]
        val y = v[o + 1] - pivot[1]
        val z = v[o + 2] - pivot[2]
        val c = kotlin.math.cos(ang); val s = kotlin.math.sin(ang)
        when (axis) {
            1 -> { // 绕 Y（app 竖轴）
                v[o] = pivot[0] + x * c + z * s
                v[o + 1] = pivot[1] + y
                v[o + 2] = pivot[2] - x * s + z * c
            }
            2 -> { // 绕 Z（app 喙轴）
                v[o] = pivot[0] + x * c - y * s
                v[o + 1] = pivot[1] + x * s + y * c
                v[o + 2] = pivot[2] + z
            }
            else -> { // 绕 X（app 左右轴）
                v[o] = pivot[0] + x
                v[o + 1] = pivot[1] + y * c - z * s
                v[o + 2] = pivot[2] + y * s + z * c
            }
        }
    }

    /** 该 body 是否是关节（非 root）。 */
    fun isJointBody(bodyIndex: Int): Boolean =
        bodyIndex in BODY_NAMES.indices && BODY_TO_SLOT[bodyIndex] >= 0

    /**
     * 缓存签名：把 skeleton 的 delta 四元数量化到 1°，供 View 判断是否需要重渲染。
     * 与 [TwinPose.applyTwin] 消费同一批 pose，保证「数据变了签名必变」。
     */
    fun signature(poses: List<Pose>?): Int {
        if (poses == null || poses.size != BODY_COUNT) return 17
        var sig = 17
        for (b in BODY_NAMES.indices) {
            if (!isJointBody(b)) continue
            val dq = deltaQuat(poses[b], b)
            // 用四元数四个分量各量化到 1/16，避免 acos 在边界抖动
            for (k in 0 until 4) sig = sig * 31 + (dq[k] * 16).toInt()
        }
        return sig
    }

    private fun abs(x: Double) = if (x >= 0.0) x else -x
}
