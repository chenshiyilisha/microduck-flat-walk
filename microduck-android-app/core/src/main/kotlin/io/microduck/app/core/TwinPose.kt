package io.microduck.app.core

import kotlin.math.cos
import kotlin.math.sin

/**
 * 真数字孪生的**顶点位姿**：把一帧关节角作用到静态外观网格上（纯 JVM，可自检真跑）。
 *
 * ── 在做什么 ──
 * `duck_mesh.bin` 的顶点是「静止姿态烘焙的世界坐标」，每个三角形带 partIndex(0..20)，
 * 结构件的 partIndex = JOINT_ORDER.index(joint)，与 [RobotParts.JOINT_PARTS] /
 * `RobotState.joints[15]` 严格同序。本类对**每个顶点按其所属部件的关节角**绕关节枢轴
 * [DuckModelGeometry.NODES] 做刚体旋转，输出新的顶点数组交给 [HoloRenderer] 渲染。
 * 于是鸭子会随真机关节角实时摆腿、点头、转头 —— 这就是「真孪生」。
 *
 * ── 诚实边界（不可冒充运动学精确解）──
 *  · MJCF 每个 hinge 的局部轴是 (0,0,1) 但各 body 有独立 quat，世界轴不同。
 *    本类用**近似 app 坐标语义轴**（见 [axisFor]）而非解析 FK 链，是分段刚体可视化近似，
 *    不是 mjlab/kinematics 的精确正运动学；不得据此推算足端位置或碰撞。
 *  · 精确位姿在 `RobotState.skeleton[]`（每 body 的 pos+quat，板端已算好）。将来要做
 *    毫米级孪生应改用 skeleton + 网格绑定，而不是在本类堆 quat 链。
 *  · 只有 [TwinState.jointsDrivable]=true（真机 + joints 齐全）才调用；否则 View 保持
 *    静态基准姿态，绝不把全 0 当「站立正常」动画。
 *  · 顶点被多部件共享时取「该顶点出现在哪些三角形里」的多数部件（见 [vertexPart]），
 *    避免关节缝撕裂；无部件归属(NO_PART/系统件)的顶点不旋转。
 */
object TwinPose {

    /**
     * 统一位姿入口：skeleton 优先（板端精确 FK），缺失/不可驱动时退回关节角近似。
     * View 只调本函数，不自己判断优先级；纯 JVM 可自检真跑。
     * 返回新顶点数组；twin 为 null / 不可驱动时返回原顶点拷贝（静态基准，绝不造假）。
     */
    fun applyTwin(mesh: DuckMesh.MeshData, twin: TwinState?): FloatArray {
        if (twin == null) return mesh.verts.copyOf()
        if (twin.skeletonDrivable && twin.skeletonPoses != null) {
            val poses = skeletonPoses(twin.skeletonPoses)
            if (poses != null) return SkeletonBind.apply(mesh, poses)
        }
        if (twin.jointsDrivable && twin.jointAnglesRad != null) {
            return apply(mesh, twin.jointAnglesRad)
        }
        return mesh.verts.copyOf()
    }

    /** [StateSnapshot.skeleton] 的 DoubleArray(7) → [SkeletonBind.Pose] 列表；结构不对返回 null。 */
    fun skeletonPoses(raw: List<DoubleArray>?): List<SkeletonBind.Pose>? {
        if (raw == null || raw.size != SkeletonBind.BODY_COUNT) return null
        val out = ArrayList<SkeletonBind.Pose>(raw.size)
        for (v in raw) {
            if (v.size != 7) return null
            out += SkeletonBind.Pose(v[0], v[1], v[2], v[3], v[4], v[5], v[6])
        }
        return out
    }

    /**
     * 旋转后的顶点数组（长度 = mesh.verts.size），不修改输入。
     * [anglesRad] 必须与 15 关节同序；长度不符返回原顶点拷贝（整帧退化，不部分应用）。
     */
    fun apply(mesh: DuckMesh.MeshData, anglesRad: List<Double>?): FloatArray {
        val out = mesh.verts.copyOf()
        if (anglesRad == null || anglesRad.size != StateSnapshot.JOINT_COUNT) return out

        // 顶点 → 部件槽位（多数投票）；只在 0..14（15 关节）范围内驱动。
        val vpart = vertexPart(mesh)
        val pivots = pivotOf()
        var i = 0
        while (i < mesh.nVerts) {
            val part = vpart[i]
            if (part in 0 until StateSnapshot.JOINT_COUNT) {
                val ang = anglesRad[part].toFloat()
                if (ang != 0f) {
                    val p = pivots[part]
                    rotateAboutAxis(out, i, p, part, ang)
                }
            }
            i++
        }
        return out
    }

    /** 关节槽位 → app 坐标枢轴（取 NODES 锚点，顺序即 JOINT_PARTS）。 */
    fun pivotOf(): List<FloatArray> =
        DuckModelGeometry.NODES
            .filter { it.part.kind == RobotPart.PartKind.JOINT }
            .map { floatArrayOf(it.p.x, it.p.y, it.p.z) }
            .also { require(it.size == StateSnapshot.JOINT_COUNT) }

    /**
     * 部件 → 近似旋转轴（app 坐标，0=X 1=Y 2=Z）：
     * 偏航(yaw) 绕竖直 Y；俯仰(pitch) 绕左右 X；滚转(roll) 绕朝前 Z；膝/踝按 pitch。
     * 与 [axisFor] 一致的语义映射，自检锁「yaw 用 Y / pitch 用 X / roll 用 Z」。
     */
    fun axisFor(partIndex: Int): Int {
        val name = RobotParts.JOINT_NAMES.getOrNull(partIndex) ?: return -1
        return when {
            name.endsWith("_yaw") -> 1
            name.endsWith("_pitch") || name == "left_knee" || name == "right_knee" ||
                name == "left_ankle" || name == "right_ankle" -> 0
            name.endsWith("_roll") -> 2
            else -> 0
        }
    }

    /** 顶点 → 多数部件槽位：遍历三角形，对每个顶点计票，取票最多的合法关节槽位。 */
    fun vertexPart(mesh: DuckMesh.MeshData): IntArray {
        val votes = Array(mesh.nVerts) { IntArray(StateSnapshot.JOINT_COUNT + 1) }
        val t = mesh.tris
        val p = mesh.partIndices
        for (tri in 0 until mesh.nTris) {
            val slot = p[tri].toInt() and 0xFF
            if (slot !in 0..StateSnapshot.JOINT_COUNT) continue // 只统计 0..15
            val b = tri * 3
            votes[t[b]][slot]++
            votes[t[b + 1]][slot]++
            votes[t[b + 2]][slot]++
        }
        val out = IntArray(mesh.nVerts) { NO_PART }
        for (v in votes.indices) {
            var best = NO_PART
            var bestN = 0
            for (s in 0..StateSnapshot.JOINT_COUNT) {
                if (votes[v][s] > bestN) { bestN = votes[v][s]; best = s }
            }
            out[v] = if (bestN > 0) best else NO_PART
        }
        return out
    }

    private fun rotateAboutAxis(v: FloatArray, idx: Int, pivot: FloatArray, part: Int, ang: Float) {
        val o = idx * 3
        val x = v[o] - pivot[0]
        val y = v[o + 1] - pivot[1]
        val z = v[o + 2] - pivot[2]
        val c = cos(ang); val s = sin(ang)
        when (axisFor(part)) {
            1 -> { // 绕 Y
                v[o] = pivot[0] + x * c + z * s
                v[o + 1] = pivot[1] + y
                v[o + 2] = pivot[2] - x * s + z * c
            }
            2 -> { // 绕 Z
                v[o] = pivot[0] + x * c - y * s
                v[o + 1] = pivot[1] + x * s + y * c
                v[o + 2] = pivot[2] + z
            }
            else -> { // 绕 X
                v[o] = pivot[0] + x
                v[o + 1] = pivot[1] + y * c - z * s
                v[o + 2] = pivot[2] + y * s + z * c
            }
        }
    }

    const val NO_PART: Int = -1
}
