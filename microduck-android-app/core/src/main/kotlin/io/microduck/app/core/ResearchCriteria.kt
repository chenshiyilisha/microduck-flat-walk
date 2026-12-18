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

        // ── 外部参照判据（2026-12-18）：从 7 仓调研借鉴的机制骨架，非本项目真机判据 ──
        // 一律 SOURCE_ONLY：只证明"理解了对手机型的结构"，阈值是它机型的工程值，
        // 换机须现场标定；不得因"参考模型自检全绿"就暗示本项目已验收。
        // 一手来源 + file:line 见 .workbuddy/evidence/seven-repos-review-20261218.json。
        Criterion("借鉴·摔倒预测门控",
            "wonderduck fall.rs: 先安静直立1s才arm+ġz=−(ωxgy−ωygx)外推+60ms debounce；起点起身不算摔（仅结构/阈值非本机）",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·执行延迟归因",
            "wonderduck execution_timing.rs: getrusage 分 user/system/非自愿切换/缺页，区分计算慢与被调度（本项目无此计数）",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·低电断连续性",
            "wonderduck low_voltage.rs: 非有限/≤0过滤+采样间隔>250ms断链+warning1s先于protection（对照本项目F02）",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·NaN拒绝与相对限位",
            "wonderduck safety.rs NaN拒绝不clamp + lerobot max_relative_target 相对限位（与绝对限位两道独立闸门）",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·契约显式化",
            "gr00t embodiment tag / openpi server metadata 握手：与本项目 61D/14D manifest schema 措辞对照，不引入代码",
            Verifiability.SOURCE_ONLY),

        // ── 全方位二轮（2026-12-18）：FullStackBorrows 五类机制，仍一律 SOURCE_ONLY ──
        // 证据见 .workbuddy/evidence/full-stack-borrows-20261218.json。
        // 这些是外部工程的一手判据骨架；本项目无实体机器人/无板端写，只验证结构理解。
        Criterion("借鉴·遥操作单一权限与急停",
            "ROS teleop deadman+timeout 停 / 4ws_robot 单一权限+latch ESTOP+模式切换零速锁：非 owner 命令丢弃，ESTOP 须显式 reset",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·OTA 已安装≠已确认",
            "Android SDV READY→PREPARE→ACTIVATE→COMMIT + RAUC 兼容闸门 + Mender 授权超时默认 fail：未 commit 按启动次数回退",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·终端凭证分级",
            "Android Keystore 私钥不可导出 / ConnectBot passphrase≠Keystore / xterm 主屏有回滚备屏无 / OSC52 长度上限：软件密钥不得冒充硬件保护",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·配网握手状态机",
            "Nordic 双回执(Response+异步 Result) / ESP-IDF 失败原因+reprov / Noise rev34 握手失败即销毁+临时密钥不复用+显式 nonce 拒重放",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·训练选点证据纪律",
            "rsl_rl 强制写 final / robomimic 验证损失与成功率反向(差 57-100%) / rliable IQM+bootstrap CI：选点必须外层闭环 sweep，最后一步≠最优",
            Verifiability.SOURCE_ONLY),

        // ── 自动起身深研（2026-12-18）：GetUpMechanisms 四条，仍一律 SOURCE_ONLY ──
        // 一手证据见 .workbuddy/evidence/autonomous-getup-deep-dive-20261218.json。
        // 官方 92% 是 xl330 仿真数，本板 hd1910；跨 plant 不得互认，须现场自采。
        Criterion("借鉴·起身跨plant诚实口径",
            "官方 velstand 恢复率 92% 是 xl330+rough+backlash 仿真；本板 hd1910 不得跨 plant 宣称，缺证据即不可判定",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·起身up-for-a-while判据",
            "autod getup.rs hold=1s：fallen=false 连续≥1s 才算起身；单帧 upright 是回弹。现场起身判定统一走此口径",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·起身自愈看门狗",
            "autod getup.rs timeout5s→cut2s→归位再试→GAVE_UP latch：恢复失败兜底，须现场标定阈值，非本机定值",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·起身蒸馏门控与课程",
            "TurinTech PR#54(未合并/仿真)低角速度才克隆stand expert + 官方standup四姿态reset/face-up课程后期引入：是训练时机非加奖励",
            Verifiability.SOURCE_ONLY),

        // ── 真机部署三项能力（2026-12-18）：AutonomyDeployment 部署侧判据，仍一律 SOURCE_ONLY ──
        // 一手证据见 .workbuddy/evidence/autonomy-deployment-research-20261218.json。
        Criterion("借鉴·起身部署统计口径",
            "UniReLo SR/TTS/TTF：TTS只统计成功样本、TTF只统计二倒样本、连续直立判据；急停移除平衡控制可能比跌倒更危险——缺证据即不可判定",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·自主决策部署分级",
            "Nav2换BT不算抢占须cancel+新goal、PX4电量三级与失联三段取最严、bond心跳0.25/4s、抢占后重置黑板：模式权限FSM/任务编排BT分层",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·自动避障部署安全层",
            "Nav2 Collision Monitor四动作取最激进+制动区d=v·tr+v²/(2a)+dm+VelocityPolygon stopped兜底+fail-safe；双足减速到站姿非急停；感知失效是sim2real最大单因素",
            Verifiability.SOURCE_ONLY),
        Criterion("借鉴·避障航向可控硬门",
            "HD1910 cmd0.4 彩排 yawΔ=-149°：obs无yaw误差项致开环随机游走；closed_loop标志不算证明，须见误差收敛+漂移在界内才允许转向绕行，否则降级不转；缺证据不可判定",
            Verifiability.SOURCE_ONLY),
    )

    /** 状态汇总：按可验证性分组计数（UI 可显示"X 项需 50Hz / Y 项需板"）。 */
    fun summary(): Map<Verifiability, Int> =
        ALL.groupingBy { it.status }.eachCount()

    /** 是否存在任何"真机已验收"判据（无则 UI 不得暗示整套已验证）。 */
    fun hasOnDeviceVerified(): Boolean = ALL.any { it.status == Verifiability.ON_DEVICE }
}
