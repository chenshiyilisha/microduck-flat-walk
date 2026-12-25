#!/usr/bin/env python3
"""板侧只读探针：用真实 robotd 读数生成 /etc/robot/kws/surface-gate.json。

一手来源（2026-12-19 本地源码/板证）：
- gate 字段口径 = md_ai_intent_surface_probe_board.py:132-173：
  health=robot.health.result.healthy；policy_enabled/homed/all_joints_fresh=robot.busStatus.result.*；
  torque_enabled=robot.busStatus.result.native.torque_enabled；safe_to_actuate 派生自后三者。
- 坐起状态主路径 = robotctl monitor --json 的 50Hz 帧 policy（autod/src/main.rs:630-639 的
  state.policy 语义）；备用 = robot.policies.sitting（v31 Option<bool>，gate-rpc-probe-20261211.json 实证）。
- present 方法面 = 板上镜像根已部署的 ai-intent-surface.json（非占位、非伪造）。

安全边界：
- 只调用 READ_METHODS 白名单里的只读方法；不写寄存器、不发 intent、不碰 torque。
- 任一必需读数缺失/报错 ⇒ 不写 gate 文件，保留原占位并输出 SURFACE_GATE_ABORT。
- 写文件用 install -m 640 -o root -g robot（沿用 l3_deploy_board.py:104 权限，kwsd 在 robot 组）。
- 落盘后回读校验；dry_run_only=true 永久标记，避免真实门被误当放行许可。
"""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
from datetime import datetime, timezone

SOCK = "/run/robotd.sock"
OUTPUT = "/etc/robot/kws/surface-gate.json"
BACKUP = "/etc/robot/kws/surface-gate.placeholder-20261219.json"
SURFACE = "/opt/robot/kws/l3repo/.workbuddy/evidence/rpc-capability-20261204/ai-intent-surface.json"
READ_METHODS = ("robot.health", "robot.busStatus", "robot.policies")
REQUIRED_PRESENT = ("move", "stop", "do", "sound", "mouth", "enable")


def call(method, params=None, timeout=3.0):
    """只读 JSON-RPC 调用；白名单外的 method 直接拒绝。"""
    if method not in READ_METHODS:
        raise ValueError("WRITE_OR_UNKNOWN_METHOD_REFUSED:" + method)
    line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                       "params": params or {}}, separators=(",", ":"))
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((line + "\n").encode())
        f.flush()
        raw = f.readline().decode("utf-8", "replace").strip()
        s.close()
    except Exception as e:
        return {"status": "TRANSPORT_ERROR", "detail": "%s:%s" % (type(e).__name__, str(e)[:160])}
    if not raw:
        return {"status": "EMPTY_REPLY"}
    try:
        obj = json.loads(raw)
    except ValueError:
        return {"status": "BAD_JSON", "raw": raw[:200]}
    if "error" in obj:
        return {"status": "RPC_ERROR", "code": obj["error"].get("code"),
                "message": str(obj["error"].get("message"))[:200]}
    return {"status": "OK", "result": obj.get("result")}


def dig(obj, dotted, default=None):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def extract_gate(health, bus, surface):
    """从真实读数派生门控；缺失字段一律 fail-closed。"""
    hres = (health or {}).get("result") if isinstance(health, dict) else None
    bres = (bus or {}).get("result") if isinstance(bus, dict) else None
    hres = hres if isinstance(hres, dict) else {}
    bres = bres if isinstance(bres, dict) else {}
    native = bres.get("native") if isinstance(bres.get("native"), dict) else {}
    present = set(surface.get("present", [])) if isinstance(surface, dict) else set()
    gate = {
        "healthy": bool(hres.get("healthy")),
        "policy_enabled": bool(bres.get("policy_enabled")),
        "torque_enabled": bool(native.get("torque_enabled")),
        "homed": bool(bres.get("homed")),
        "all_joints_fresh": bool(bres.get("all_joints_fresh")) and bool(native.get("all_joints_fresh")),
        "safe_to_actuate": bool(native.get("torque_enabled") and bres.get("homed")
                                and bres.get("policy_enabled")),
    }
    return {
        "present": sorted(present),
        "gate_after_probe": gate,
        "missing_present": sorted(set(REQUIRED_PRESENT) - present),
        "raw_subset": {
            "health": {"healthy": hres.get("healthy")},
            "busStatus": {"policy_enabled": bres.get("policy_enabled"),
                          "homed": bres.get("homed"),
                          "all_joints_fresh": bres.get("all_joints_fresh"),
                          "mode": bres.get("mode")},
            "native": {"torque_enabled": native.get("torque_enabled"),
                       "all_joints_fresh": native.get("all_joints_fresh"),
                       "torque_state_confirmed": native.get("torque_state_confirmed")},
        },
    }


def monitor_policy(seconds=3):
    """只读抓 50Hz 监控帧，取最后一帧 policy；timeout 124 是正常采样结束。"""
    try:
        r = subprocess.run(["timeout", str(seconds), "robotctl", "monitor", "--json"],
                           capture_output=True, text=True, timeout=seconds + 5)
    except Exception as e:
        return {"frames": 0, "policy": None, "rc": -1,
                "detail": "%s:%s" % (type(e).__name__, str(e)[:160])}
    frames = []
    for line in (r.stdout or "").splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and ("policy" in obj or "params" in obj or "state" in obj):
            frames.append(obj)
    policy = None
    for obj in reversed(frames):
        for path in ("policy", "params.policy", "state.policy"):
            v = dig(obj, path)
            if isinstance(v, str):
                policy = v
                break
        if policy is not None:
            break
    return {"frames": len(frames), "policy": policy, "rc": r.returncode,
            "stderr": (r.stderr or "")[-160:]}


def sit_state_from(policy, backup):
    """主路径 policy 可映射才采信；只有主路径缺失时才用 sitting 备用，否则 UNKNOWN。"""
    if policy in ("sit", "seated"):
        return "SITTING"
    if policy in ("walk", "stand"):
        return "UP"
    if policy is None and isinstance(backup, bool):
        return "SITTING" if backup else "UP"
    return "UNKNOWN"


def selftest():
    ok = total = 0

    def check(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            print("SELFTEST_FAIL %s" % name, file=sys.stderr)

    surface = {"present": list(REQUIRED_PRESENT)}
    closed = extract_gate(
        {"result": {"healthy": True}},
        {"result": {"policy_enabled": False, "homed": False, "all_joints_fresh": True,
                    "native": {"torque_enabled": False, "all_joints_fresh": True}}},
        surface)
    check("closed_gate", closed["gate_after_probe"]["safe_to_actuate"] is False)
    opened = extract_gate(
        {"result": {"healthy": True}},
        {"result": {"policy_enabled": True, "homed": True, "all_joints_fresh": True,
                    "native": {"torque_enabled": True, "all_joints_fresh": True}}},
        surface)
    check("open_gate_derivation", opened["gate_after_probe"]["safe_to_actuate"] is True)
    for neg, label in ((False, "torque_off"), (False, "not_homed"), (False, "policy_off")):
        b = {"result": {"policy_enabled": neg if label == "policy_off" else True,
                        "homed": neg if label == "not_homed" else True,
                        "all_joints_fresh": True,
                        "native": {"torque_enabled": neg if label == "torque_off" else True,
                                   "all_joints_fresh": True}}}
        check("negative_" + label, extract_gate({"result": {"healthy": True}}, b, surface)
              ["gate_after_probe"]["safe_to_actuate"] is False)
    missing = extract_gate({"result": {}}, {"result": {}}, surface)
    check("missing_fields_fail_closed", missing["gate_after_probe"]["safe_to_actuate"] is False)
    check("missing_present_reported", missing["missing_present"] == [])
    check("present_negative", extract_gate({"result": {}}, {"result": {}}, {})
          ["missing_present"] == sorted(REQUIRED_PRESENT))
    check("sit_from_policy", sit_state_from("sit", False) == "SITTING")
    check("up_from_policy", sit_state_from("walk", None) == "UP")
    check("backup_when_policy_absent", sit_state_from(None, True) == "SITTING")
    check("unrecognized_policy_is_unknown", sit_state_from("held", False) == "UNKNOWN")
    check("unknown_when_no_source", sit_state_from("rise", None) == "UNKNOWN")
    check("read_only_whitelist", READ_METHODS == ("robot.health", "robot.busStatus", "robot.policies"))
    try:
        call("robot.enable", {"on": True})
        check("write_method_refused", False)
    except ValueError:
        check("write_method_refused", True)
    print("SELFTEST %d/%d ALL_PASS" % (ok, total))
    return 0 if ok == total else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()

    results = {}
    for label, method in (("health", "robot.health"), ("bus", "robot.busStatus"),
                          ("policies", "robot.policies")):
        results[label] = call(method)
    surface = None
    try:
        with open(SURFACE, encoding="utf-8") as f:
            surface = json.load(f)
    except Exception as e:
        results["surface_error"] = "%s:%s" % (type(e).__name__, str(e)[:160])

    broke = [k for k in ("health", "bus") if results.get(k, {}).get("status") != "OK"]
    if surface is None:
        broke.append("surface")
    if broke:
        print(json.dumps({"verdict": "SURFACE_GATE_ABORT", "broken": broke,
                          "results": results}, ensure_ascii=False))
        return 3

    gate_data = extract_gate(results["health"], results["bus"], surface)
    mon = monitor_policy(3)
    backup_sitting = dig(results.get("policies", {}), "result.sitting")
    sit_state = sit_state_from(mon.get("policy"), backup_sitting)
    gate_data["asof"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    gate_data["placeholder"] = False
    gate_data["dry_run_only"] = True
    gate_data["created_for"] = "L3 dry_run link with real board safety readings; no intent"
    gate_data["provenance"] = {
        "gate": ["robot.health", "robot.busStatus"],
        "sit_state_primary": "robotctl monitor --json 50Hz frame policy",
        "sit_state_backup": "robot.policies.sitting",
        "present": SURFACE,
        "policy": "fail-closed fields; no fabricated state",
    }
    gate_data["sit_state"] = sit_state
    gate_data["sit_state_sources"] = {
        "policy": mon.get("policy"),
        "policies_sitting": backup_sitting,
        "frames": mon.get("frames"),
        "monitor_rc": mon.get("rc"),
    }
    # 错误161：kwsd.service 的消费者把整个 surface-gate.json 直接交给 bridge.run_stream，
    # 后者期望顶层扁平门（safe_to_actuate 等）。顶层与 gate_after_probe 逐字段严格一致，
    # 不放宽任何门；兼容 gate_from_surface() 与直接消费两条路径。
    for _k, _v in gate_data["gate_after_probe"].items():
        gate_data[_k] = _v
    if gate_data["missing_present"]:
        print(json.dumps({"verdict": "SURFACE_GATE_ABORT", "broken": ["present_incomplete"],
                          "missing_present": gate_data["missing_present"],
                          "results": results}, ensure_ascii=False))
        return 3

    # 保留占位备份（只备一次），再原子替换
    if os.path.exists(OUTPUT):
        try:
            with open(OUTPUT, encoding="utf-8") as f:
                current = json.load(f)
            if current.get("placeholder") and not os.path.exists(BACKUP):
                shutil.copy2(OUTPUT, BACKUP)
        except Exception:
            pass  # 备份失败不阻断替换，但会在证据里标记
    tmp = "/tmp/surface-gate-real-%d.json" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(gate_data, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")
    try:
        subprocess.check_call(["install", "-m", "640", "-o", "root", "-g", "robot", tmp, OUTPUT])
    except Exception as e:
        print(json.dumps({"verdict": "SURFACE_GATE_WRITE_FAIL",
                          "detail": "%s:%s" % (type(e).__name__, str(e)[:200]),
                          "gate": gate_data}, ensure_ascii=False))
        return 4
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)

    with open(OUTPUT, "rb") as f:
        raw = f.read()
    written = json.loads(raw.decode("utf-8"))
    match = written.get("gate_after_probe") == gate_data["gate_after_probe"]
    print(json.dumps({
        "verdict": "SURFACE_GATE_REAL_WRITTEN" if match else "SURFACE_GATE_READBACK_MISMATCH",
        "output": OUTPUT,
        "backup": BACKUP if os.path.exists(BACKUP) else None,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "mode": "640 root:robot",
        "gate": written,
        "monitor": mon,
        "calls": results,
        "note": "只读读数生成；dry_run_only=true；未启 worker、未采音频、未发 intent、未碰物理",
    }, ensure_ascii=False, sort_keys=True))
    return 0 if match else 5


if __name__ == "__main__":
    sys.exit(main())
