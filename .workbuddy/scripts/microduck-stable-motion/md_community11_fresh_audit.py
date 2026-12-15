#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""11 仓最新快照一手深挖对照判据（纯离线、只读最新快照、零板写、零 intent）。

2026-12-15 用户列出 9 个社区仓 + 追加 2 个官方仓(pollen-robotics/microduck, microduck_rl)，
并指出"有一些几个小时前还在更新，需要获取最新的"。先用 GitHub API commits?per_page=1
核对每仓最新 sha/date，再 codeload 拉最新 tarball(gzip 校验+解压)到
`.workbuddy/evidence/community-scan-20261215/`（不动旧快照可回滚），共 11 仓 10860 文件。
三仓 12-14/15 更新：pollen microduck 258add0(PR#698)、replica 3306242(七款12.9驱动映射)、
kissqy b0aaaa5(关节标定/ToF)。

★★ 三轮"仔细查查"纠正的重大误判（必须记住的方法论教训）★★
第1轮我凭记忆写"本项目缺 limp-fall、官方可借鉴"——错！本项目 control48-full 同源固件
  safety.rs/fall.rs/main.rs 早有同构实现。
第2轮我写"陀螺融合是社区新东西可借鉴"——错！本项目 gyro_fusion.rs/bno08x.rs 开头注释
  明写 "Added 2026-10 by fanhao375 (microduck-replica)"，即本项目固件直接继承了 replica 的修复。
⇒ 结论：11 仓不是并列"借鉴对象"，而是**已融入本项目的血缘上游**。禁止把血缘上游误写为
  "新发现/可借鉴"。真正价值 = 溯源钉死 + 找本项目确实没有的真实差量。

十层一手对照（全部真源码逐字子串，无推演）：
 L1 血缘溯源 replica→本项目：本项目 gyro_fusion.rs/bno08x.rs/trunk_imu.rs/lsm6dsv16x.rs/
    padd/udp/*.rs 注释逐字标 "Added/Modified 2026-10 by fanhao375 (microduck-replica)"；
    replica 的 10-15 实测文档记录"走两三步就摔"根因=BNO085 姿态落脚乱跳(20ms 跳20-60°)、
    解法=陀螺积分+芯片姿态慢跟、判跳变尺子要跟延迟对齐 —— 这份代码的设计依据。
 L2 同源同构 official↔本项目：官方 12-14 safety.rs 与本项目 safety.rs 逐条同构
    (fall verdict is report not rule / stop is not limp / owns only write handle / deadman500ms /
     gain_limp50)。非跨仓借鉴，是同源实现。
 L3 真实差量 arm 门控：官方 12-14 fall.rs **新增 `arm: Duration::from_millis(200)`**
    (站立 200ms 才武装，防跌倒后 limp 反复触发，"seen on a robot 2026-10-27")；
    本项目 fall.rs 无 arm 字段。是"获取最新版"才有的真实差量，阈值禁照搬。
 L4 真实差量 pickup.rs：官方 12-14 duck-control/src/pickup.rs = "被抱起检测"(temporal CNN
    检测 p(held)，被抱起时暂停策略防手中挣扎)，仿真训练(62维特征/窗口)+配套 ONNX；
    本项目固件无此模块。对位本项目"手扶不算自主站立"——是不同能力，非简单搬代码可成。
 L5 部署契约 hd1910m：ONNX 不能直接当 PPO ckpt 续训、61D obs/14D act 逐项核对、
    舵机 ID/方向/零位和 IMU 安装变换是实机配置非 BAM q_offset；17.6% 双脚接触只能称
    动态落地非静态站稳、后侧起身仍失败。对位本项目板上部署 61D/14D/50Hz(已验)与
    "手扶不算自主站立"诚实边界。注意训练侧 65D mouth-v1 试点未上板，两个阶段的维度不同。
 L6 freshness + 追踪≠集成：11 仓 sha/date 清单(3 仓 12-14/15 更新，已拉最新版)；
    replica upstream-status.json(12-15) scope 明写 "does not certify integration"、
    记录官方 head 258add0/daemon-v0.24.2。追踪版本锚 ≠ 已集成。
 L7 逐项审计 repos 5-9(用户"再逐项查一遍")：逐仓 README 一手分类——fanduck=官方复刻资料
    +3D只读姿态镜像工作台+CC BY-SA-NC 非商业；rdk-x5=RDK X5 替代主控+D 相对目标序列+
    分段颈部+"请求角度不等于实物实际角度"；hd1910m=同硬件(Radxa ZERO 3W+HD1910M×15+
    BNO08x)+四模型改名不重训+HOME≠编码器零位+"翻滚非静态站姿"；diy=个人DIY治理
    (规格真源/只读 refs/Dynamixel ID200 IMU 板)；community-kit=PCB 补充(imu_to_dxl/
    banana_pcb/dxl_hub)+基于官方 0.16.0 飞特补丁+XL330/HD1910 双适配。结论=这 5 仓均无
    新增可照搬软件逻辑(硬件/治理/替代主控/近同硬件)，真实软件差量仍只在 L3 arm 与 L4 pickup。
    此层防止未来会话把这 5 仓重新当"可借鉴新发现"调研，省 token。
 L8 训练/运维方法论：官方 rl sitstand_policy 两阶段 resume(base jngaedcs→同任务 resume vfhxgrum，
    交付 model_2250 非1250，坐姿头突变后仰30°+颈舵过载的已知缺陷照记)；roller_standup 轮子型号
    关节索引交错(_LEG_JOINTS=[0-4,11-15]，无轮 [0-4,9-13] 会指到轮子，靠测试锁死)；DuckBuddy
    pad-minimal-pairing(Xbox/Zero3W，Privacy=device 后必须 reboot 非 systemctl restart，否则内核持
    hci0 报 No default controller available)；updater-design(daemon 与 ML 模型独立版本+原子 apply+
    自动回滚+签名+minimum-version floor 强制升级避坏版本)与 update-over-ble(shipped 未上板、记录
    "app 发起更新机器人静默没执行" bug、回复后5秒才重启断链)。方法论可借鉴、数值/硬件线禁照搬。

诚实边界：L3 arm 200ms/L2 各阈值/gain_limp50/61D/14D 均为上游其硬件线一手值，禁照搬；
limp-fall/gyro-fusion 是本项目已有的同源/继承实现，不是"缺功能"可借鉴；pickup.rs 需配套
仿真训练+ONNX，非搬代码可得，不声称本项目可走/可站/已防抱起；replica 追踪不认证集成；
17.6% 是仿真动态落地非静态站稳；本判据只读最新快照+本地同源固件，零板写零 intent 零
torque 零训练启动，ship_verdict=NOT_SHIPPABLE 不变。

★抗假绿纪律：所有锚=真源码逐字子串，selfcheck 直接读真文件逐条断言在位（措辞漂移立红）；
sha 从拉取清单 JSON 读，不硬编码结论。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
BASE = ROOT / ".workbuddy/evidence/community-scan-20261215"
MD = BASE / "microduck-258add0bb8"
HD = BASE / "microduck-hd1910m-59d5117d2a"
REP = BASE / "microduck-replica-330624270e"
MANIFEST = BASE / "community-11-repos-fresh-20261215.json"

F_SAFETY = MD / "duck-control/src/safety.rs"
F_FALL = MD / "duck-control/src/fall.rs"
F_PICKUP = MD / "duck-control/src/pickup.rs"
F_HDTRAIN = HD / "docs/training.md"
F_HDUPD = HD / "docs/update_20261006.md"
F_UPSTATUS = REP / "docs/upstream-status.json"
F_IMU_ROOTCAUSE = REP / "docs/HD1910-20261015-IMU乱跳根因与陀螺融合上机.md"

# L7 逐项审计 repos 5-9 + DuckBuddy 独立软件栈 + rdk-x5 失败案例
DB = BASE / "DuckBuddy-2348b507c8"
F_FANDUCK = BASE / "fanduck-eb883790b6/README.md"
F_RDKX5 = BASE / "rdk-x5-microduck-1b7698dae7/README.md"
F_RDKX5_PIT = BASE / "rdk-x5-microduck-1b7698dae7/PITFALLS.md"
F_HDREADME = HD / "README.md"
F_DIY = BASE / "microduck-diy-db04d323ca/README.md"
F_KIT = BASE / "microduck-community-kit-07f12f01f8/README.md"
F_DB_NOTICE = DB / "NOTICE"
F_DB_CARGO = DB / "Cargo.toml"
F_DB_DOA = DB / "tools/voiced/doa.py"
F_DB_HEARING = DB / "tools/voiced/hearing.py"
F_DB_PET = DB / "pet-detect/README.md"
F_DB_ROBOTD = DB / "deploy/robotd.toml"
F_DB_AUTO = DB / "docs/ideas/autonomous_behavior.md"

# L8 训练/运维方法论层（官方 rl + DuckBuddy 配对/升级）
RL = BASE / "microduck_rl-5cb94acc14"
F_RL_SITSTAND = RL / "docs/sitstand_policy.md"
F_RL_ROLLER = RL / "docs/roller_standup_policy_summary.md"
F_DB_PAD = DB / "docs/project/pad-minimal-pairing.md"
F_DB_BLE = DB / "docs/project/update-over-ble.md"
F_DB_UPDATER = DB / "docs/design/updater-design.md"

# L9 训练 bundle provenance + BLE 身份/传输边界 + replica 硬件选型诚实
F_RL_BUNDLE = RL / "docs/training_checkpoints.md"
F_DB_IDENTITY = DB / "configd/src/identity.rs"
F_DB_CHORALE = DB / "btd/src/chorale.rs"
F_REP_BOM = REP / "BOM.md"

# L10 编译期纪律层（官方 rl invariants + DuckBuddy transport 穷尽守卫）
F_RL_AGENTS = RL / "AGENTS.md"
F_DB_ROUTE = DB / "btd/src/route.rs"
F_DB_SESSION = DB / "btd/src/session.rs"

# 本项目同源固件（板上 sha dc4594bf 的源码树），用于对"血缘/同构/差量"论断做双向核对
LOCAL_FW = ROOT / ".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware"
F_LOCAL_SAFETY = LOCAL_FW / "duck-control/src/safety.rs"
F_LOCAL_FALL = LOCAL_FW / "duck-control/src/fall.rs"
F_LOCAL_GYRO = LOCAL_FW / "duck-control/src/gyro_fusion.rs"
F_LOCAL_BNO = LOCAL_FW / "duck-control/src/bno08x.rs"
F_LOCAL_PADD = LOCAL_FW / "padd/src/loss.rs"

L1_BOOL = ("replica_rebased_gyro", "replica_rebased_bno", "replica_rebased_padd",
           "rootcause_bno_jump", "delay_aligned_ruler")
L2_BOOL = ("fall_report_not_rule", "stop_not_limp", "single_write_handle",
           "deadman_500ms", "local_safety_isomorphic")
L3_BOOL = ("arm_field_new", "arm_rationale", "local_no_arm")
L4_BOOL = ("pickup_detector", "pickup_sim_trained", "local_no_pickup")
L5_BOOL = ("onnx_not_ckpt", "contract_parity_61_14", "id_zero_imu_config", "honest_stand_claim")
L6_BOOL = ("eleven_repos", "three_fresh_1214_1215", "all_gzip_extracted", "track_not_integrate")
L7_BOOL = ("fanduck_materials", "rdkx5_alt_controller", "hd1910m_same_hardware",
           "diy_governance", "kit_pcb", "no_new_copyable_sw",
           "duckbuddy_license_layers", "duckbuddy_doa_real_chain", "duckbuddy_pet_parity",
           "duckbuddy_autonomy_design_only", "rdkx5_pitfalls_mirror_our_theorems")
L8_BOOL = ("sitstand_two_stage_resume", "roller_joint_index_trap", "pad_reboot_not_restart",
           "updater_atomic_rollback_sign", "updater_ble_shipped_not_run")
L9_BOOL = ("train_bundle_provenance", "ble_identity_not_addr", "transport_no_behavior",
           "replica_hw_selection_honesty")
L10_BOOL = ("layout_no_raw_index", "legacy_65d_auto", "actuator_immutable",
            "exhaustive_permission_match", "verbatim_forward_no_second_impl")


def _txt(p):
    return p.read_text(encoding="utf-8", errors="ignore") if p.is_file() else ""


def _has(text, *subs):
    return all(s in text for s in subs)


def _manifest():
    if MANIFEST.is_file():
        try:
            return json.loads(MANIFEST.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {}
    return {}


def judge_l1_lineage():
    gyro, bno, padd, rc = (_txt(F_LOCAL_GYRO), _txt(F_LOCAL_BNO),
                           _txt(F_LOCAL_PADD), _txt(F_IMU_ROOTCAUSE))
    return {
        "replica_rebased_gyro": _has(gyro, "Added 2026-10 by fanhao375 (microduck-replica)",
                                     "BNO08x gyro-integrated attitude"),
        "replica_rebased_bno": _has(bno, "Added 2026-10 by fanhao375 (microduck-replica)",
                                    "trunk IMU module over I2C"),
        "replica_rebased_padd": _has(padd, "ported from Pollen Robotics microduck 0.17.1 pad-map/src/loss.rs"),
        "rootcause_bno_jump": _has(rc, "BNO085 姿态乱跳；陀螺融合上机后能稳定走",
                                   "BNO085 自己算的姿态落脚时乱跳", "走两三步就摔"),
        "delay_aligned_ruler": _has(rc, "判跳变的尺子要跟数据的延迟对齐", "晚一帧"),
        "layer": "LINEAGE_REPLICA_TO_LOCAL",
        "local_counterpart": "本项目 gyro_fusion/bno08x/padd 的社区血缘一手钉死；不是可借鉴新发现，是已继承来源",
    }


def judge_l2_isomorphic():
    sf, local = _txt(F_SAFETY), _txt(F_LOCAL_SAFETY)
    return {
        "fall_report_not_rule": _has(sf, "The fall verdict is a report, not a rule.",
                                     "fallen robot keeps being driven"),
        "stop_not_limp": _has(sf, "Stop is not limp", "losing comms makes the robot *stand still*"),
        "single_write_handle": _has(sf, "no exemption and no back door",
                                    "the point of the\n//! write handle living here"),
        "deadman_500ms": _has(sf, "deadman: Duration::from_millis(500)", "velocity goes to"),
        "local_safety_isomorphic": _has(local, "The fall verdict is a report, not a rule.",
                                        "Stop is not limp", "no exemption and no back door",
                                        "deadman: Duration::from_millis(500)",
                                        "owns the only write handle"),
        "layer": "SAME_SOURCE_ISOMORPHIC",
        "local_counterpart": "本项目 control48-full 固件 safety.rs 与官方逐条同构——同源非跨仓借鉴",
    }


def judge_l3_arm_diff():
    fall, lfall = _txt(F_FALL), _txt(F_LOCAL_FALL)
    return {
        "arm_field_new": _has(fall, "pub arm: Duration,", "arm: Duration::from_millis(200),"),
        "arm_rationale": _has(fall, "it has seen the robot inside the tilt gate for `arm`",
                              "seen on a robot, 2026-10-27"),
        "local_no_arm": ("pub arm: Duration," not in lfall) and _has(lfall, "tilt_z: -0.90,", "predicted_z: -0.5,"),
        "layer": "REAL_DIFF_ARM_GATE",
        "local_counterpart": "官方 12-14 新增 arm=200ms 站立武装门控、本项目版本无——真实差量，阈值禁照搬",
    }


def judge_l4_pickup():
    pk, lfall = _txt(F_PICKUP), _txt(F_LOCAL_FALL)
    return {
        "pickup_detector": _has(pk, "Pick-up detection: is somebody holding the robot?",
                                "p(held)", "PAUSE_POSE"),
        "pickup_sim_trained": _has(pk, "trained entirely in simulation", "temporal CNN",
                                   "WINDOW", "amperes"),
        "local_no_pickup": not (LOCAL_FW / "duck-control/src/pickup.rs").is_file(),
        "layer": "REAL_DIFF_PICKUP_MODULE",
        "local_counterpart": "官方被抱起检测(temporal CNN+配套ONNX)本项目无；对位手扶不算自主站立，非搬代码可得",
    }


def judge_l5_contract():
    tr, up = _txt(F_HDTRAIN), _txt(F_HDUPD)
    return {
        "onnx_not_ckpt": _has(tr, "ONNX 不能直接当 PPO 优化器检查点续训", "本仓库未包含优化器"),
        "contract_parity_61_14": _has(tr, "训练环境与部署必须逐项核对", "61维观测", "14维动作", "50Hz时序"),
        "id_zero_imu_config": _has(tr, "舵机 ID/方向/零位和 IMU 安装变换属于实机配置", "不是 BAM `q_offset`"),
        "honest_stand_claim": _has(up, "双脚同时接触占比仅 17.6%", "不能称静态双脚站稳", "后侧起身仍失败"),
        "layer": "DEPLOY_CONTRACT_CONFIRMED",
        "local_counterpart": "板上已部署 61D/14D/50Hz(已验)；65D mouth-v1 是训练侧试点未上板，两阶段维度不同",
    }


def judge_l6_freshness():
    m = _manifest()
    repos = m.get("repos", [])
    ids = {r.get("repo") for r in repos}
    need = {"pollen-robotics/microduck", "pollen-robotics/microduck_rl",
            "fanhao375/microduck-replica", "kissqy/Microduck-kissqy",
            "Animan-AI/DuckBuddy", "7757/fanduck", "CanNyCat17/rdk-x5-microduck",
            "zhuoligetu123/microduck-hd1910m", "ScrapMeta/microduck-diy",
            "jyg9/microduck-community-kit", "AI-FanGe/Microduck-build-tutorial"}
    fresh = {r.get("repo"): r.get("commit_date") for r in repos}
    return {
        "eleven_repos": len(repos) == 11 and need <= ids,
        "three_fresh_1214_1215": (fresh.get("fanhao375/microduck-replica", "").startswith("2026-12-15")
                                  and fresh.get("pollen-robotics/microduck", "").startswith("2026-12-14")
                                  and fresh.get("kissqy/Microduck-kissqy", "").startswith("2026-12-14")),
        "all_gzip_extracted": all((BASE / r["dir"]).is_dir() for r in repos if r.get("dir")),
        "track_not_integrate": _has(_txt(F_UPSTATUS),
            "this snapshot does not certify integration into the replica image"),
        "layer": "FRESHNESS_AND_TRACK_BOUNDARY",
        "local_counterpart": "用户指出几小时前更新；11 仓全核对最新 sha/date 并拉最新版；追踪版本锚≠已集成",
    }


def judge_l7_perrepo():
    """逐项审计 repos 5-9 + DuckBuddy 独立软件栈 + rdk-x5 失败案例（全真源码逐字锚）。
    repos 5-9 均为硬件复刻/替代主控/近同硬件/治理/PCB 仓，无新增可照搬软件；
    DuckBuddy 有真实独立软件（DOA/pet-detect）但许可证分层且自主行为仅设计稿；
    rdk-x5 PITFALLS 独立印证本项目多条诚实边界。"""
    fd, rdk, hdm = _txt(F_FANDUCK), _txt(F_RDKX5), _txt(F_HDREADME)
    diy, kit = _txt(F_DIY), _txt(F_KIT)
    notice, cargo = _txt(F_DB_NOTICE), _txt(F_DB_CARGO)
    doa, hearing = _txt(F_DB_DOA), _txt(F_DB_HEARING)
    pet, robotd, auto = _txt(F_DB_PET), _txt(F_DB_ROBOTD), _txt(F_DB_AUTO)
    pit = _txt(F_RDKX5_PIT)
    return {
        "fanduck_materials": _has(fd, "超能花钱鸭 Fanduck", "基于官方项目完成复刻",
                                  "3D 姿态显示、只读关节采集"),
        "rdkx5_alt_controller": _has(rdk, "从零搭建一台机载机器鸭", "RDK X5运行机载Linux/Python程序",
                                     "15轴飞特HD1910M与JY901S IMU", "请求角度不等于实物实际角度"),
        "hd1910m_same_hardware": _has(hdm, "Radxa ZERO 3W + 飞特 HD1910M ×15 + BNO08x",
                                      "HOME 是模型站姿，不是舵机编码器零位", "不把改名当作重新训练",
                                      "翻滚并非双脚始终同时着地的静态站姿"),
        "diy_governance": _has(diy, "个人 DIY 工程仓", "规格与资料真源", "只读参考克隆", "Dynamixel ID 200"),
        "kit_pcb": _has(kit, "用于Microduck复刻的一些PCB补充", "imu_to_dxl", "banana_pcb", "dxl_hub",
                        "基于0.16.0打上飞特总线补丁", "在原版XL330舵机和飞特HD1910舵机上，都适配良好"),
        # 结论锚：这 5 仓 README 定位全部是硬件/资料/治理，均不含"可照搬软件"声明；
        # 反向核对——DuckBuddy 才是真正含独立软件栈的仓（见下），两者对照成立。
        "no_new_copyable_sw": _has(fd, "制作资料", "物料") and _has(kit, "PCB补充")
                              and _has(diy, "个人 DIY 工程仓") and _has(hdm, "四模型适配"),
        "duckbuddy_license_layers": _has(notice, "modified version of Microduck",
                                         "Apache License, Version 2.0", "YuNet face detector, OpenCV Zoo",
                                         "MIT License", "SenseVoice and the", "GTCRN denoiser through sherpa-onnx")
                                    and _has(cargo, 'license = "Apache-2.0"'),
        "duckbuddy_doa_real_chain": _has(doa, "GCC-PHAT finds tau", "the whitened",
                                         "cross-spectrum over 300-8000 Hz",
                                         "A pair in a line cannot tell front from back", "yaw_back")
                                    and _has(hearing, "import doa", "d = doa.direction"),
        "duckbuddy_pet_parity": _has(pet, "PettingDetector", "pet-features",
                                     "same code path the robot runs, so there is no train/infer drift",
                                     "Ported from `apirrone/microduck_pet_detect`")
                                and _has(robotd, "[audio]", "# enabled = true",
                                         "nothing here reaches a health verdict"),
        "duckbuddy_autonomy_design_only": _has(auto, "autonomous.rs", "exists nowhere in the daemon",
                                               "holding pen", "A 16-state machine"),
        "rdkx5_pitfalls_mirror_our_theorems": _has(pit, "有动作不等于脚离地，也不等于行走",
                                                   "actual 不是可以随手复播的 target",
                                                   "软件停止发目标也不是断电急停",
                                                   "不能把文件名时间精确等同某一帧姿态"),
        "layer": "PER_REPO_TAKEAWAY_BOUNDARY",
        "local_counterpart": "逐项查一遍结论：repos 5-9 无新增可照搬软件(硬件/治理/替代主控)；DuckBuddy 有真软件但许可证分层+自主行为仅设计稿+音频opt-in不入health；rdk-x5 失败案例独立印证本项目诚实边界",
    }


def judge_l8_methods():
    """训练/运维方法论：官方 rl 两阶段 resume + 关节索引陷阱；DuckBuddy 配对 reboot 陷阱 + OTA 原子回滚。"""
    ss, roll = _txt(F_RL_SITSTAND), _txt(F_RL_ROLLER)
    pad, ble, upd = _txt(F_DB_PAD), _txt(F_DB_BLE), _txt(F_DB_UPDATER)
    return {
        "sitstand_two_stage_resume": _has(ss, "Mjlab-SitStand-Flat-MicroDuck", "resume",
                                          "model_2250.pt", "tips the robot backward"),
        "roller_joint_index_trap": _has(roll, "61D", "_LEG_JOINTS", "[0-4, 11-15]",
                                        "[0-4, 9-13]", "test_joint_indices_match_actual_roller_model"),
        "pad_reboot_not_restart": _has(pad, "Privacy = device", "sudo reboot",
                                       "systemctl restart bluetooth", "No default controller available",
                                       "Xbox Wireless Controller", "Radxa Zero 3W"),
        "updater_atomic_rollback_sign": _has(upd, "Status: draft",
                                             "Never brick a robot: atomic apply, automatic rollback, signed artifacts",
                                             "minimum-version floor",
                                             "Update the **daemon binary** and the **ML gait model + config** *independently*"),
        "updater_ble_shipped_not_run": _has(ble, "shipped, not yet run on a board",
                                            "silently never performed",
                                            "restarted about five seconds *after* the reply"),
        "layer": "TRAIN_OPS_METHOD_BOUNDARY",
        "local_counterpart": "方法论可借鉴、数值/硬件线禁照搬：resume 用 model_2250 非1250+坐姿头突变后仰30°；轮子关节索引交错；手柄配对 reboot 非 restart(本项目 DualSense 硬件线不同)；OTA 原子回滚签名+minimum-version floor；BLE 更新 shipped 未上板且有静默不执行 bug",
    }


def judge_l9_provenance():
    """训练 bundle provenance + BLE 身份/传输边界 + replica 硬件选型诚实（全逐字锚）。"""
    bundle = _txt(F_RL_BUNDLE)
    ident, chorale = _txt(F_DB_IDENTITY), _txt(F_DB_CHORALE)
    bom = _txt(F_REP_BOM)
    return {
        "train_bundle_provenance": _has(bundle, "Those can be RUN, not trained further",
                                        "critic, optimizer or curriculum state", "common_step_counter",
                                        "loaded_from", "immutable", "onnx[]"),
        "ble_identity_not_addr": _has(ident, "The SoC serial, not the Bluetooth address",
                                      "orphans every bond", "/var/lib/bluetooth/"),
        "transport_no_behavior": _has(chorale, "Still a transport adapter",
                                      "owns no chorale state", "second advertising instance"),
        "replica_hw_selection_honesty": _has(bom, "选型建议，不是逆向所得",
                                             "和 15 个舵机全撞车", "硬件 DE"),
        "layer": "PROVENANCE_AND_SELECTION_BOUNDARY",
        "local_counterpart": "方法论可借：训练 bundle 记录 sha256/loaded_from/onnx bit-exact+immutable 拒同id异字节、curriculum 靠 common_step_counter 续；BLE 身份用 SoC serial 非地址(地址轮换孤立 bond)；传输适配器不拥有行为决策；replica BOM 明写选型非逆向、DE 浮空会和 15 舵机撞车(硬件线禁照搬)",
    }


def judge_l10_discipline():
    """编译期纪律：官方 rl 索引/layout 铁律 + DuckBuddy transport 穷尽守卫/逐字转发。"""
    ag = _txt(F_RL_AGENTS)
    route, session = _txt(F_DB_ROUTE), _txt(F_DB_SESSION)
    return {
        "layout_no_raw_index": _has(ag, "src/mjlab_microduck/layout.py",
                                    "import it, never write a raw obs/joint index"),
        "legacy_65d_auto": _has(ag, "Legacy checkpoints load into 65D envs automatically",
                                "mdp.py Patch 6"),
        "actuator_immutable": _has(ag, "never modify one in place", "compute_frictions"),
        "exhaustive_permission_match": _has(route, "The permission match is deliberately exhaustive.",
                                            "this file fail to compile", "_ => false"),
        "verbatim_forward_no_second_impl": _has(session, "forwarded **verbatim**",
                                                "never rewrites `id`", "never re-serialises params",
                                                "never invents"),
        "layer": "COMPILE_TIME_DISCIPLINE_BOUNDARY",
        "local_counterpart": "可直接采纳为本项目纪律：obs/joint 索引只从 layout 导入不硬写(对应61D/65D陷阱)；legacy ckpt 自动载入65D(Patch6)解释训练侧65D试点；BAM摩擦表不可原地改(执行器层不变)；BLE权限穷尽match+禁通配=新增方法编译期拦截(抗假绿);transport逐字转发不重写不发明结果=避免第二套实现。均是纪律非数值，零板写",
    }


def verdict(data):
    groups = (("l1_lineage", L1_BOOL), ("l2_isomorphic", L2_BOOL), ("l3_arm_diff", L3_BOOL),
              ("l4_pickup", L4_BOOL), ("l5_contract", L5_BOOL), ("l6_freshness", L6_BOOL),
              ("l7_perrepo", L7_BOOL), ("l8_methods", L8_BOOL), ("l9_provenance", L9_BOOL),
              ("l10_discipline", L10_BOOL))
    ok = all(all(data[g][k] for k in keys) for g, keys in groups)
    b = data.get("honest_boundary", "")
    ok = ok and "NOT_SHIPPABLE" in b and "禁照搬" in b and "血缘" in b
    return "COMMUNITY11_FRESH_AUDIT_OK" if ok else "AUDIT_JUDGE_FAIL"


HONEST = (
    "★血缘先行：11 仓不是并列可借鉴对象，而是已融入本项目固件的血缘上游（gyro_fusion/bno08x/padd"
    " ← fanhao375 replica，safety/fall ← 官方同构），禁止把血缘上游误写为新发现；"
    "真实差量仅官方 12-14 arm=200ms 门控与 pickup.rs 被抱起检测，前者阈值禁照搬、后者需配套仿真"
    "训练+ONNX 非搬代码可得，是否有价值需现场评估不推演；gain_limp50/61D/14D/-0.90/-0.5/300/60ms"
    "均为上游其硬件线一手值禁照搬；replica 追踪不认证集成；17.6% 是仿真动态落地非静态站稳；"
    "repos 5-9(fanduck/rdkx5/hd1910m/diy/community-kit)逐项查过=硬件复刻/替代主控/近同硬件/治理/"
    "PCB，无新增可照搬软件，禁止未来再当新发现重复调研；DuckBuddy 的 DOA(GCC-PHAT)与 pet-detect"
    "是真实独立软件、许可证分层(main Apache-2.0/YuNet MIT/ SenseVoice+GTCRN 安装时拉取各自许可)，"
    "其 16 态自主行为 autonomous.rs 不存在于 daemon——仅设计稿非成品，pet-detect 音频 opt-in 且明写"
    "不进 health 判定，不可当作本项目已具备；rdk-x5 PITFALLS 独立印证本项目'有动作≠行走/actual≠target/"
    "软件停止≠断电急停/遥测不能独判是否被手接'诚实边界；L8 方法论只借形状不借数值：2250/30°/"
    "手柄配对 reboot/OTA 5秒均上游其硬件线一手值禁照搬，BLE 更新 shipped 未上板不作为已验证能力；"
    "L9 训练 bundle/SoC serial 身份/传输不做行为/replica 选型诚实都是方法论，replica 硬件选型明写"
    "非逆向且 DE 浮空撞总线属其硬件线禁照搬；L10 编译期纪律(索引从 layout 导入/legacy ckpt 自动65D/"
    "BAM 摩擦表不可原地改/权限穷尽 match 禁通配/transport 逐字转发)可直接采纳为本项目纪律非数值；"
    "不声称本项目可走/可站/已防抱起；"
    "本判据只读最新快照与本地同源固件，零板写零 intent 零 torque零训练启动，ship_verdict=NOT_SHIPPABLE 不变。"
)


def selfcheck():
    checks = []

    def add(name, ok):
        checks.append((name, bool(ok)))

    good = {"l1_lineage": {k: True for k in L1_BOOL}, "l2_isomorphic": {k: True for k in L2_BOOL},
            "l3_arm_diff": {k: True for k in L3_BOOL}, "l4_pickup": {k: True for k in L4_BOOL},
            "l5_contract": {k: True for k in L5_BOOL}, "l6_freshness": {k: True for k in L6_BOOL},
            "l7_perrepo": {k: True for k in L7_BOOL}, "l8_methods": {k: True for k in L8_BOOL},
            "l9_provenance": {k: True for k in L9_BOOL},
            "l10_discipline": {k: True for k in L10_BOOL},
            "honest_boundary": HONEST}
    add("正向判据通过", verdict(good) == "COMMUNITY11_FRESH_AUDIT_OK")
    for g, keys in (("l1_lineage", L1_BOOL), ("l2_isomorphic", L2_BOOL), ("l3_arm_diff", L3_BOOL),
                    ("l4_pickup", L4_BOOL), ("l5_contract", L5_BOOL), ("l6_freshness", L6_BOOL),
                    ("l7_perrepo", L7_BOOL), ("l8_methods", L8_BOOL), ("l9_provenance", L9_BOOL),
                    ("l10_discipline", L10_BOOL)):
        for k in keys:
            d = json.loads(json.dumps(good)); d[g][k] = False
            add(f"负对照:{g}.{k}丢失必红", verdict(d) == "AUDIT_JUDGE_FAIL")
    d = json.loads(json.dumps(good)); d["honest_boundary"] = ""
    add("负对照:诚实边界抹掉必红", verdict(d) == "AUDIT_JUDGE_FAIL")

    live = {
        "源码:L1 replica血缘注释逐字锚": _has(_txt(F_LOCAL_GYRO),
            "Added 2026-10 by fanhao375 (microduck-replica)")
            and _has(_txt(F_LOCAL_BNO), "trunk IMU module over I2C")
            and _has(_txt(F_LOCAL_PADD), "ported from Pollen Robotics microduck 0.17.1")
            and _has(_txt(F_IMU_ROOTCAUSE), "BNO085 姿态乱跳；陀螺融合上机后能稳定走",
                     "BNO085 自己算的姿态落脚时乱跳", "判跳变的尺子要跟数据的延迟对齐"),
        "源码:L2 官方/本项目 safety 同构逐字锚": _has(_txt(F_SAFETY),
            "The fall verdict is a report, not a rule.", "Stop is not limp",
            "no exemption and no back door", "deadman: Duration::from_millis(500)")
            and _has(_txt(F_LOCAL_SAFETY), "The fall verdict is a report, not a rule.",
                     "owns the only write handle"),
        "源码:L3 arm 差量逐字锚": _has(_txt(F_FALL), "pub arm: Duration,",
            "arm: Duration::from_millis(200),", "seen on a robot, 2026-10-27")
            and "pub arm: Duration," not in _txt(F_LOCAL_FALL),
        "源码:L4 pickup 差量逐字锚": _has(_txt(F_PICKUP),
            "Pick-up detection: is somebody holding the robot?", "trained entirely in simulation",
            "temporal CNN")
            and not (LOCAL_FW / "duck-control/src/pickup.rs").is_file(),
        "源码:L5 hd1910m 部署契约逐字锚": _has(_txt(F_HDTRAIN),
            "ONNX 不能直接当 PPO 优化器检查点续训", "训练环境与部署必须逐项核对",
            "舵机 ID/方向/零位和 IMU 安装变换属于实机配置", "不是 BAM `q_offset`")
            and _has(_txt(F_HDUPD), "双脚同时接触占比仅 17.6%", "后侧起身仍失败"),
        "清单/源码:L6 freshness+追踪边界": (lambda m: len(m.get("repos", [])) == 11 and
            any(r.get("commit_date", "").startswith("2026-12-15") for r in m.get("repos", [])))(_manifest())
            and _has(_txt(F_UPSTATUS), "does not certify integration into the replica image"),
        "源码:L7 逐项审计 repos5-9+DB+rdkx5 逐字锚": all(judge_l7_perrepo()[k] for k in L7_BOOL),
        "源码:L8 训练/运维方法论逐字锚": all(judge_l8_methods()[k] for k in L8_BOOL),
        "源码:L9 provenance/身份/选型诚实逐字锚": all(judge_l9_provenance()[k] for k in L9_BOOL),
        "源码:L10 编译期纪律逐字锚": all(judge_l10_discipline()[k] for k in L10_BOOL),
    }
    for name, ok in live.items():
        add(name, ok)

    npass = sum(1 for _, p in checks if p)
    for name, p in checks:
        print(("PASS" if p else "FAIL") + " " + name)
    print(f"SELFTEST {npass}/{len(checks)} " + ("PASS" if npass == len(checks) else "FAIL"))
    return 0 if npass == len(checks) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--out", default=str(BASE / "community11-fresh-audit-20261215.json"))
    a = ap.parse_args()
    if a.selfcheck:
        return selfcheck()
    data = {
        "id": "community11-fresh-audit-20261215",
        "checked_date": "2026-12-15",
        "scope": "11 repos latest commit via GitHub API + codeload tarball; 3-round careful re-check corrected lineage misjudgements",
        "l1_lineage": judge_l1_lineage(),
        "l2_isomorphic": judge_l2_isomorphic(),
        "l3_arm_diff": judge_l3_arm_diff(),
        "l4_pickup": judge_l4_pickup(),
        "l5_contract": judge_l5_contract(),
        "l6_freshness": judge_l6_freshness(),
        "l7_perrepo": judge_l7_perrepo(),
        "l8_methods": judge_l8_methods(),
        "l9_provenance": judge_l9_provenance(),
        "l10_discipline": judge_l10_discipline(),
        "honest_boundary": HONEST,
    }
    data["verdict"] = verdict(data)
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"verdict={data['verdict']} out={out}")
    for g in ("l1_lineage", "l2_isomorphic", "l3_arm_diff", "l4_pickup", "l5_contract",
              "l6_freshness", "l7_perrepo", "l8_methods", "l9_provenance", "l10_discipline"):
        print(f"{g}={data[g]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
