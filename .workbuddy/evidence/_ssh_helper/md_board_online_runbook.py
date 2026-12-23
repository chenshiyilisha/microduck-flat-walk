#!/usr/bin/env python3
"""Board-online runbook for phase-1 'adapt then walk through' (offline ready, 2026-12-23).

Modes:
  --selftest   verify step coverage and guardrails, no network
  --plan       print ordered execution steps with exact commands, no network
  --preflight  read-only board probe via mdssh.sh (never writes, never sends intent)

Guardrails encoded in every step:
  read-state-before-write, backup/rollback, ExecStart+/_proc_exe_sha verification,
  compile-failure aborts, no stand_test/init/enable proxy, plan-only intent default.
"""
import argparse
import json
import subprocess
import sys

HELPER = "E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/_ssh_helper"
MJLAB_PY = "E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
MDSSH = HELPER + "/mdssh.sh"
PREFLIGHT_SHA_WARNING = (
    "ExecStart 与 /proc/<pid>/exe sha 必须先与现役基线核对；升级 control.69 后以终版 sha "
    "aec7eb71 为落盘/运行一致判据，不一致先停，勿刷"
)

STEPS = [
    {"id": "S0", "tag": "preflight", "guard": ["read_only", "execstart", "proc_exe_sha"],
     "desc": "板上线只读基线：连通性、生效 ExecStart、/proc/<pid>/exe sha、服务清单、autonomous 状态",
     "cmd": "python %s/md_board_online_runbook.py --preflight" % HELPER},
    {"id": "S1", "tag": "R1_rate", "guard": ["read_only", "fix_error79"],
     "desc": "复测 head_imu.stream 实收帧率：取 60 帧按 seq/t_ns 间隔算 Hz（verify_head_imu_stream.py 取 5 帧即退出）",
     "cmd": "bash %s/mdssh.sh 'python3 /tmp/verify_head_imu_stream.py --frames 60 --dump-frames /tmp/head_imu_frames.json' && cp <board:/tmp/head_imu_frames.json> ./head_imu_frames.json" % HELPER},
    {"id": "S0b", "tag": "control69_upgrade", "guard": ["read_state_before_write", "backup", "execstart", "proc_exe_sha", "compile_abort"],
     "desc": "control.69 新版适配固件已离线编译（ARM aarch64 ELF sha aec7eb71，9000960 B，65D Family::Mouth + 本板 head_imu gate + audio.capture_device 麦克风共享 + [safety] auto_recover + robotd-side head clamp + robot.calibrationHead commissioning RPC + 五姿态双参考收敛 MOUNT [0.761953,-0.119995,-0.590199,-0.238105]；host 单测全绿）；默认只备份+落盘不重启，物理门全过后 --restart --physical-gate-ok 回读 /proc/<pid>/exe sha",
     "cmd": "python %s/md_control69_flash.py --preflight && python %s/md_control69_flash.py --apply && python %s/md_control69_flash.py --restart --physical-gate-ok" % (HELPER, HELPER, HELPER)},
    {"id": "S2", "tag": "R1_mount", "guard": ["backup", "dry_run", "unique_match", "compile_abort", "execstart", "proc_exe_sha"],
     "desc": "物理扶正采水平+90°点头两姿态 -> md_head_imu_mount_adapt.py 解算 MOUNT 并 dry-run -> 唯一匹配改 control.69 副本 -> WSL 交叉编译 -> 按 fanhao ExecStart 刷板 -> 验帧",
     "cmd": "python %s/md_head_imu_mount_adapt.py --level '<level_g>' --nod '<nod_g>' --apply-to '<b-control69-65d-20261223>/robotd/src/head_imu.rs' --dry-run" % HELPER},
    {"id": "S3", "tag": "R1_consistency", "guard": ["physical_gate", "dg_dt"],
     "desc": "head_imu.stream 连续帧喂 md_head_imu_consistency.py（dg/dt=-ω×g + θ<6°），通过后才允许进决策",
     "cmd": "python %s/md_head_imu_consistency.py --check 'head_imu_frames.json'" % HELPER},
    {"id": "S4", "tag": "R3_manifest", "guard": ["schema2", "board_mouth_policy", "onnx_single_file"],
     "desc": "按官方 policy-manifest.md schema 2 生成并校验 65D manifest.json（obs=65/act=15/model_api=3/mouth=policy；control.69 原生 control.rs 15 维 action 驱动 mouth），并按官方 ToF nav README 检查 ONNX 单文件自包含（save_as_external_data=False）",
     "cmd": "python %s/md_65d_manifest.py --generate '<bundle>/manifest.json' --onnx-sha256 '<sha>' --mouth-driver policy --mouth-policy-supported && python %s/md_65d_manifest.py --validate '<bundle>/manifest.json' --mouth-policy-supported && python %s/md_65d_manifest.py --check-onnx '<bundle>/policy.onnx'" % (HELPER, HELPER, HELPER)},
    {"id": "S5", "tag": "physical_gate", "guard": ["no_proxy_intent", "read_state_before_write"],
     "desc": "物理扶正/上力/三轴 gate：确认 policy_enabled ∧ homed ∧ ¬fallen ∧ source≠pad；禁代发 stand_test/init/enable",
     "cmd": "# 现场人工/既定流程，本脚本不代发任何物理动作"},
    {"id": "S6", "tag": "W1_autonomous", "guard": ["after_physical_gate", "read_state_before_write"],
     "desc": "物理门全过后才开 autonomous（官方 autod 开即 robot.enable 起身，不可提前）",
     "cmd": "bash %s/mdssh.sh 'robotctl autonomous on'" % HELPER},
    {"id": "S7", "tag": "R2_plan_only", "guard": ["plan_only", "wire_normalize", "fail_closed", "tof_age_guard", "centre_brake", "nav_onnx_1343", "active_gaze_l1", "active_stack_l2_l3", "fixed_head_ab"],
     "desc": "统一用 .venv-mjlab python：导航 ONNX 17/17 + L1 主动感知 14/14 + L2/L3 栈 22/22（L3 端云 intent 契约/schema/TTL/置信度/包络门控 + L2 LoGo 1343->5 与 DISaM 1343->4/2 合成 ONNX 管线、真权重不随包发布）+ 感知决策桥 68/68（含 L1/L2/L3 降级链、--no-active-gaze 固定头 A/B、head 退出归零+TTL、地板反射剔除 fail-closed），再 plan-only 观察三帧 wire（robot.state/policies/mode）+ 感知环 state.json；已适配官方 ToF 护栏（status{5,9}/0.12-4m/age≤0.25s/中心四列排底两行(6,7)<0.20m 刹车/CAP[0.15,0.05,0.75]/缺网格或超期零命令），零物理动作；真权重就绪后加 --nav-onnx / --l2-logo-onnx 或 --l2-disam-*-onnx / --l3-hint <board-trained>；head-ttl 与 floor-ref-m 须板在线标定后用",
     "cmd": "%s %s/md_tof_nav_onnx.py --selftest && %s %s/md_active_perception_l1.py --selftest && %s %s/md_active_perception_stack.py --selftest && %s %s/md_perception_decision_bridge.py --selftest && %s %s/md_perception_decision_bridge.py --ring-state /tmp/md-perception-ring/state.json --state-frame '<state.json>' --policies-frame '<policies.json>' --mode-frame '<mode.json>' --mount-calibrated --json && %s %s/md_perception_decision_bridge.py --ring-state /tmp/md-perception-ring/state.json --state-frame '<state.json>' --policies-frame '<policies.json>' --mode-frame '<mode.json>' --mount-calibrated --no-active-gaze --json" % (MJLAB_PY, HELPER, MJLAB_PY, HELPER, MJLAB_PY, HELPER, MJLAB_PY, HELPER, MJLAB_PY, HELPER, MJLAB_PY, HELPER)},
    {"id": "S8", "tag": "policy_swap_seated", "guard": ["sit_before_swap", "read_only_gate", "no_proxy_intent", "authoritative_sitting", "backup", "loaded_models_sha"],
     "desc": "换 HD-1910 定版 ONNX 前必走安全装载序列：只读回读 robot.state/policies/mode，权威字段 robot.policies.sitting 存在且 fallen=false 且非 autonomous 才放行（held=未上力 HOME 保持，不等于坐下）；先备份配置/ONNX/模型槽，写一次、超时记 UNKNOWN 不重放，回读 loaded_models 路径+sha 二次确认，禁代理物理动作（⑦下检查清单第7条 + 错误51）",
     "cmd": "%s %s/md_policy_swap_guard.py --selftest && python %s/md_policy_swap_guard.py --state-frame '<state.json>' --policies-frame '<policies.json>' --mode-frame '<mode.json>' --json" % (sys.executable, HELPER, HELPER)},
]


def preflight():
    """Read-only board probe. Never writes, never sends any intent."""
    try:
        ping = subprocess.run(["ping", "-n", "1", "-w", "800", "192.168.50.216"],
                              capture_output=True, timeout=6)
        raw = ping.stdout
        ping_out = ""
        # Windows 中文系统 ping 输出为 GBK/MBCS；严格 UTF-8 解码失败则回退
        for enc in ("utf-8", "mbcs", "gbk", "cp936"):
            try:
                ping_out = raw.decode(enc)
                break
            except (LookupError, UnicodeDecodeError):
                continue
    except Exception as e:
        return {"verdict": "BOARD_OFFLINE", "detail": str(e)}
    if ping.returncode != 0 or "TTL=" not in ping_out or not (
            "0% loss" in ping_out or "丢失 = 0" in ping_out):
        return {"verdict": "BOARD_OFFLINE", "detail": "ping failed / loss"}
    cmd = ("systemctl show robotd -p ExecStart -p MainPID; "
           "echo PROC_SHA; P=$(pidof robotd); [ -n \"$P\" ] && sha256sum /proc/$P/exe; "
           "echo UNITS; systemctl list-units --type=service --all | grep -E 'robotd|autod|tofd|mediad|padd|perception-ring'")
    try:
        # Windows 上不能直接 exec .sh，须经 Git Bash 解释器
        r = subprocess.run(["bash", MDSSH, cmd], capture_output=True, timeout=30)
        stdout = r.stdout.decode("utf-8", "replace")
        stderr = r.stderr.decode("utf-8", "replace")
    except Exception as e:
        return {"verdict": "BOARD_OFFLINE", "detail": "ssh failed: %s" % e}
    if r.returncode != 0:
        return {"verdict": "PREFLIGHT_ERROR", "rc": r.returncode, "stderr": stderr[-1000:]}
    return {"verdict": "BOARD_ONLINE_READONLY", "raw": stdout.strip(),
            "warning": PREFLIGHT_SHA_WARNING}


def selftest():
    checks = []

    def add(name, cond, detail=""):
        checks.append({"name": name, "ok": bool(cond), "detail": detail})

    tags = {s["tag"] for s in STEPS}
    for t in ("preflight", "control69_upgrade", "R1_rate", "R1_mount", "R1_consistency", "R3_manifest",
              "physical_gate", "W1_autonomous", "R2_plan_only", "policy_swap_seated"):
        add("cover_" + t, t in tags)
    add("no_direct_intent_in_plan", not any("robot.move" in s["cmd"] or "robot.enable" in s["cmd"]
                                           for s in STEPS))
    add("explicit_execstart_guard", any("execstart" in s["guard"] for s in STEPS))
    add("explicit_proc_exe_sha_guard", any("proc_exe_sha" in s["guard"] for s in STEPS))
    add("explicit_backup_guard", any("backup" in s["guard"] for s in STEPS))
    add("explicit_plan_only_guard", any("plan_only" in s["guard"] for s in STEPS))
    add("no_proxy_stand_init_enable", not any(("stand_test" in s["cmd"] or "robotctl init" in s["cmd"])
                                             for s in STEPS))
    add("preflight_is_readonly", "read_only" in STEPS[0]["guard"])
    s7 = next(s for s in STEPS if s["tag"] == "R2_plan_only")
    add("s7_runs_bridge_selftest_first", "--selftest" in s7["cmd"]
        and s7["cmd"].index("--selftest") < s7["cmd"].index("--ring-state"))
    add("s7_tof_guards_explicit", all(g in s7["guard"] for g in ("tof_age_guard", "centre_brake"))
        and "0.25s" in s7["desc"] and "0.20m" in s7["desc"])
    s8 = next(s for s in STEPS if s["tag"] == "policy_swap_seated")
    add("s8_sit_before_swap", "sit_before_swap" in s8["guard"]
        and "md_policy_swap_guard.py" in s8["cmd"]
        and "authoritative_sitting" in s8["guard"] and "loaded_models_sha" in s8["guard"])
    s4 = next(s for s in STEPS if s["tag"] == "R3_manifest")
    add("s4_onnx_single_file_guard", "onnx_single_file" in s4["guard"]
        and "--check-onnx" in s4["cmd"])
    add("s7_nav_onnx_1343_guard", "nav_onnx_1343" in s7["guard"]
        and "md_tof_nav_onnx.py --selftest" in s7["cmd"]
        and "--nav-onnx" in s7["desc"])
    add("preflight_warning_uses_final_sha", "aec7eb71" in PREFLIGHT_SHA_WARNING
        and "8d0d1bbe" not in PREFLIGHT_SHA_WARNING)
    add("s7_active_gaze_l1_selftest", "active_gaze_l1" in s7["guard"]
        and "md_active_perception_l1.py --selftest" in s7["cmd"]
        and s7["cmd"].index("md_active_perception_l1.py --selftest")
        < s7["cmd"].index("md_perception_decision_bridge.py --selftest"))
    add("s7_fixed_head_ab_negative_control", "fixed_head_ab" in s7["guard"]
        and "--no-active-gaze" in s7["cmd"])
    add("s7_l2_l3_stack_selftest", "active_stack_l2_l3" in s7["guard"]
        and "md_active_perception_stack.py --selftest" in s7["cmd"]
        and s7["cmd"].index("md_active_perception_stack.py --selftest")
        < s7["cmd"].index("md_perception_decision_bridge.py --selftest"))
    passed = sum(c["ok"] for c in checks)
    return {"verdict": "ALL_PASS" if passed == len(checks) else "FAIL",
            "passed": passed, "total": len(checks), "checks": checks}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--plan", action="store_true")
    p.add_argument("--preflight", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    if a.selftest:
        out = selftest()
    elif a.plan:
        out = {"verdict": "PLAN_READY", "steps": STEPS}
    elif a.preflight:
        out = preflight()
    else:
        p.print_help()
        return 2
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        if "checks" in out:
            for c in out["checks"]:
                print("[%s] %s %s" % ("PASS" if c["ok"] else "FAIL", c["name"], c["detail"]))
            print(out["verdict"], "%d/%d" % (out["passed"], out["total"]))
        elif "steps" in out:
            for s in out["steps"]:
                print("%s [%s] %s\n    %s" % (s["id"], ",".join(s["guard"]), s["desc"], s["cmd"]))
        else:
            print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("verdict") in ("ALL_PASS", "PLAN_READY", "BOARD_ONLINE_READONLY") else 2


if __name__ == "__main__":
    sys.exit(main())
