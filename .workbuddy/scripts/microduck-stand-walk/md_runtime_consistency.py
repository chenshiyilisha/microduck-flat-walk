#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
md_runtime_consistency.py — 板载策略运行时一致性只读取证（2026-12-02）

一手依据：
  - duck-control/src/obs.rs:1-58：obs 是 61 维扁平数组，OBS_LEN=61 / ACTION_LEN=14，
    编译期断言 == duck_ipc_proto::POLICY_OBS_LEN/ACTION_LEN。含 gyro/gravity/
    joint_pos−home/joint_vel/previous_action/command 13 维；body x/y/yaw 硬编码 0，
    head targets 在 command 块里而非叠加到策略输出。
  - duck-control/src/deployment.rs:278-284：合约校验 schema / task_adapter /
    input_dim=61 / output_dim=14 / obs_normalizer=baked_in_onnx，否则加载即拒。
  - duck-ipc-proto/src/lib.rs:2410-2495 PoliciesResult/PoliciesResult.slots：
    slot.path=实际运行文件（唯一权威）、origin=official/community/local、
    overridden=配置覆盖、error=override 失败回退默认。homed/sitting 是可选字段。

能力边界（必须说清）：
  monitor 帧只有 policy/safety/joints/targets，**不含** joint_vel/previous_action/
  command 块 → 离线或仅靠 monitor **无法重建 61D 观测向量**。本工具只能证明：
  (1) 仓内合约自洽（manifest 61/14 与 obs.rs 断言一致）；
  (2) 板载 policy list 报的实际加载 slot/path/origin 与官方 manifest 一致。
  真正的「策略实际吃到的 obs」是否与训练一致，源码自洽 ≠ 板载运行时一致，
  必须上板 policy list 回读 + 站内观测录制；本工具对这一项恒标 UNVERIFIED。

用法：
  $PY md_runtime_consistency.py --selfcheck
  $PY md_runtime_consistency.py --manifest <official manifest.json>          # 只报合约基线
  $PY md_runtime_consistency.py --manifest <m.json> --policy-list <back.json> # 判板载一致
  # 板在线时只抓取包（固定 SSH 指纹锚 + radxa 用户，口令走 stdin）：
  printf '%s\\n' '<口令>' | MD_HOST=<host> $PY md_runtime_consistency.py \
    --capture --out E:/tmp/board-policy-list.json
"""
import argparse
import json
import re
import sys

EXPECT_OBS = 61
EXPECT_ACTION = 14
EXPECT_API = 1
WALK_EXPECT_FILE = "velstand.onnx"
# fanhao 部署把策略放在 hash 目录、文件名统一 policy.onnx，不能按文件名判 velstand。
# 改按「策略自带 manifest 的 name/slot/obs/action + onnx_sha256 与目录名一致」判——
# 比原来的字符串包含更硬，不是放宽。一手：板载 1cbf873.../manifest.json 实测。
WALK_EXPECT_NAME = "velstand"
WALK_EXPECT_TASK = "Mjlab-VelStand-Rough-Backlash-MicroDuck"
# 工具台统一 SSH 用户名与指纹锚（与 md_preflight_rezero / md_capture_busstatus 一致）
SSH_USER = "radxa"
SSH_ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"


def capture_policy_list(host, pw, out):
    """只读抓 robotctl policy list --json 原始回包；固定指纹锚，口令仅内存一次。"""
    import base64
    import hashlib
    import os
    import paramiko

    class Pinned(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            raw = base64.b64decode(key.get_base64())
            got = "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
            if got != SSH_ANCHOR:
                raise paramiko.SSHException("HOSTKEY_MISMATCH")

    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(Pinned())
    try:
        c.connect(host, username=SSH_USER, password=pw, look_for_keys=False,
                  allow_agent=False, timeout=12, banner_timeout=12, auth_timeout=12)
        _, so, se = c.exec_command("robotctl policy list --json", timeout=12)
        body = so.read().decode("utf-8", "replace")
        err = se.read().decode("utf-8", "replace")
        rc = so.channel.recv_exit_status()
    finally:
        c.close()
    path = os.path.abspath(out)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body)
    return {"verdict": "CAPTURED" if body.strip() else "CAPTURED_EMPTY",
            "host": host, "out": path, "bytes": len(body), "rc": rc,
            "stderr_head": err[:200]}


def judge_manifest(m):
    """官方 manifest 合约自洽性。"""
    if not isinstance(m, dict):
        return {"verdict": "UNVERIFIED", "why": "manifest 非对象"}
    obs, act = m.get("obs_len"), m.get("action_len")
    api = m.get("model_api", m.get("schema_version"))
    checks = {
        "obs_len_61": obs == EXPECT_OBS,
        "action_len_14": act == EXPECT_ACTION,
        "model_api_1": api == EXPECT_API,
    }
    files = [p.get("file") for p in m.get("policies", []) if isinstance(p, dict)]
    walk = [p for p in m.get("policies", []) if isinstance(p, dict)
            and p.get("slot") == "walk"]
    checks["velstand_in_set"] = WALK_EXPECT_FILE in files
    checks["walk_slot_velstand"] = bool(walk) and all(
        p.get("file") == WALK_EXPECT_FILE for p in walk)
    ok = all(checks.values())
    return {"verdict": "CONTRACT_OK" if ok else "CONTRACT_MISMATCH",
            "checks": checks, "walk_entry": [p.get("entry_pose") for p in walk],
            "note": "manifest 是策略集合约基线；61/14 与 obs.rs 编译期断言同源。"}


def unwrap_policy_list(pl):
    """兼容 robotctl 回包两种嵌套：老版顶层直给 / fanhao 版包在 policies 里。

    一手：板载 `robotctl policy list --json` 实测返回
    {"policies":{"enabled":...,"slots":[...]},"skills":{...}}；老自检夹具顶层直给。
    """
    if not isinstance(pl, dict):
        return pl
    inner = pl.get("policies")
    if isinstance(inner, dict) and ("slots" in inner or "enabled" in inner):
        return inner
    return pl


def judge_walk_deploy(path, deploy_manifest):
    """判 fanhao hash 目录部署的 walk 是否真为 velstand（不按文件名，按一手 manifest）。

    一手（板载 1cbf873.../manifest.json 实测，三处 sha 自洽）：
      name/slot/task/obs_len/action_len + onnx_sha256 == path 末段目录名。
    缺 manifest 或缺字段 → False（UNVERIFIED 口径，绝不默认 PASS）。
    """
    if not isinstance(path, str) or not path.strip():
        return False, "walk_path_missing"
    if not isinstance(deploy_manifest, dict):
        return False, "deploy_manifest_missing"
    checks = {
        "name_velstand": deploy_manifest.get("name") == WALK_EXPECT_NAME,
        "slot_walk": deploy_manifest.get("slot") == "walk",
        "task_velstand": deploy_manifest.get("task") == WALK_EXPECT_TASK,
        "obs_61": deploy_manifest.get("obs_len") == EXPECT_OBS,
        "action_14": deploy_manifest.get("action_len") == EXPECT_ACTION,
        # fanhao 部署目录名取 onnx_sha256 前 32 位（16 字节截断），不是完整 64 位。
        "sha_matches_dir": (str(deploy_manifest.get("onnx_sha256") or "").lower()[:32]
                            == path.rstrip("/").split("/")[-2].lower()),  # -1 是 policy.onnx，-2 才是 hash 目录
    }
    ok = all(checks.values())
    return ok, ("deploy_manifest_ok" if ok else
                "deploy_manifest_mismatch:" + ",".join(k for k, v in checks.items() if not v))


def judge_policy_list(m, pl, deploy_manifest=None):
    """板载 policy list 回包 vs manifest。四态 + slot 实际加载比对。

    deploy_manifest: 板载 walk slot 目录下的 manifest.json。fanhao hash 部署必给；
    老部署按文件名即可认出 velstand.onnx，可不给。
    """
    base = judge_manifest(m)
    rep = {
        "verdict": "UNVERIFIED",
        "manifest": base["verdict"],
        "four_states": {},
        "slots": [],
        "obs_runtime_consistency": {"state": "UNVERIFIED",
            "why": "monitor 无 joint_vel/previous_action/command；61D obs 无法离线/仅靠 monitor 重建"},
    }
    if base["verdict"] != "CONTRACT_OK":
        rep["why"] = "manifest 合约不自洽，不做板载比对"
        return rep
    pl = unwrap_policy_list(pl)
    if not isinstance(pl, dict):
        rep["why"] = "policy list 回包非对象"
        return rep
    enabled = pl.get("enabled")
    slots = pl.get("slots") if isinstance(pl.get("slots"), list) else []
    change_error = pl.get("change_error")
    homed = pl.get("homed", None)
    sitting = pl.get("sitting", None)
    rep["four_states"] = {
        "enabled": enabled,
        "mode": pl.get("mode"),
        "homed": homed,
        "sitting": sitting,
        "change_error": change_error,
        "degraded": bool(change_error) or any(
            isinstance(s, dict) and s.get("error") for s in slots),
    }
    for s in slots:
        if not isinstance(s, dict):
            continue
        item = {"slot": s.get("slot"), "path": s.get("path"),
                "origin": s.get("origin"), "overridden": s.get("overridden"),
                "error": s.get("error")}
        if s.get("slot") == "walk":
            path = s.get("path")
            by_name = bool(path) and WALK_EXPECT_FILE in str(path)
            if by_name:
                item["walk_velstand_ok"] = True
                item["walk_basis"] = "filename"
            else:
                ok, why = judge_walk_deploy(path, deploy_manifest)
                item["walk_velstand_ok"] = ok
                item["walk_basis"] = "deploy_manifest"
                item["walk_deploy_detail"] = why
        rep["slots"].append(item)
    walk = [x for x in rep["slots"] if x["slot"] == "walk"]
    # F3 判据口径：policy 脱离 held —— enabled + walk slot 有实际 path 且确为 velstand
    walk_ok = bool(walk) and all(x.get("walk_velstand_ok") for x in walk)
    if enabled is True and walk_ok and not rep["four_states"]["degraded"]:
        rep["verdict"] = "POLICY_CONSISTENT"
    elif enabled is False:
        rep["verdict"] = "POLICY_DISABLED"   # 合法 bench 配置，不是故障
    else:
        rep["verdict"] = "POLICY_MISMATCH"
    return rep


def selfcheck():
    m = {
        "schema_version": 2, "model_api": 1, "obs_len": 61, "action_len": 14,
        "policies": [{"file": "velstand.onnx", "slot": "walk", "entry_pose": "standing"},
                     {"file": "alpha_stand.onnx"}],
    }
    checks = []
    checks.append(("manifest_contract_ok", judge_manifest(m)["verdict"] == "CONTRACT_OK"))
    bad = dict(m); bad["obs_len"] = 54
    checks.append(("neg_wrong_obs_len", judge_manifest(bad)["verdict"] == "CONTRACT_MISMATCH"))
    bad2 = dict(m); bad2["policies"] = [{"file": "alpha_walking.onnx", "slot": "walk"}]
    checks.append(("neg_walk_not_velstand", judge_manifest(bad2)["verdict"] == "CONTRACT_MISMATCH"))

    pl_ok = {"mode": "walk", "enabled": True, "homed": True, "sitting": False,
             "slots": [{"slot": "walk", "path": "/opt/robot/policies/current/velstand.onnx",
                        "origin": "official", "overridden": False, "error": None}]}
    r = judge_policy_list(m, pl_ok)
    checks.append(("runtime_consistent", r["verdict"] == "POLICY_CONSISTENT"))
    checks.append(("obs_runtime_unverified",
                   r["obs_runtime_consistency"]["state"] == "UNVERIFIED"))
    pl_off = dict(pl_ok); pl_off["enabled"] = False
    checks.append(("neg_policy_disabled", judge_policy_list(m, pl_off)["verdict"] == "POLICY_DISABLED"))
    pl_err = {"mode": "walk", "enabled": True,
              "slots": [{"slot": "walk", "path": "/opt/robot/policies/current/velstand.onnx",
                         "origin": "local", "error": "override failed"}]}
    checks.append(("neg_degraded", judge_policy_list(m, pl_err)["verdict"] == "POLICY_MISMATCH"))
    pl_empty = {"mode": "walk", "enabled": True,
                "slots": [{"slot": "walk", "path": None, "origin": None}]}
    checks.append(("neg_empty_walk_slot", judge_policy_list(m, pl_empty)["verdict"] == "POLICY_MISMATCH"))
    checks.append(("neg_non_dict", judge_policy_list(m, [])["verdict"] == "UNVERIFIED"))
    # fanhao hash 目录部署：按 manifest 一手证据判，不按文件名（改坏必红）
    dm_ok = {"name": "velstand", "slot": "walk",
             "task": "Mjlab-VelStand-Rough-Backlash-MicroDuck",
             "obs_len": 61, "action_len": 14,
             "onnx_sha256": "1cbf8730eadd75a5704332c9f3c10f60bfa9412135b907831c9dbd731ce1795f"}
    pl_hash = {"mode": "walk", "enabled": True,
               "slots": [{"slot": "walk",
                          "path": "/opt/robot/feetech-ft5-r5/models/1cbf8730eadd75a5704332c9f3c10f60/policy.onnx",
                          "origin": "local", "overridden": True, "error": None}]}
    checks.append(("wrapped_policies_layer",
                   judge_policy_list(m, {"policies": pl_ok, "skills": {}}, dm_ok)["verdict"]
                   == "POLICY_CONSISTENT"))
    checks.append(("fanhao_hash_dir_consistent",
                   judge_policy_list(m, pl_hash, dm_ok)["verdict"] == "POLICY_CONSISTENT"))
    bad_name = dict(dm_ok); bad_name["name"] = "alpha_walking"
    checks.append(("neg_hash_wrong_name",
                   judge_policy_list(m, pl_hash, bad_name)["verdict"] == "POLICY_MISMATCH"))
    bad_sha = dict(dm_ok); bad_sha["onnx_sha256"] = "0" * 64
    checks.append(("neg_hash_wrong_sha",
                   judge_policy_list(m, pl_hash, bad_sha)["verdict"] == "POLICY_MISMATCH"))
    checks.append(("neg_hash_manifest_missing",
                   judge_policy_list(m, pl_hash, None)["verdict"] == "POLICY_MISMATCH"))
    checks.append(("hash_detail_has_sha_check",
                   judge_walk_deploy(pl_hash["slots"][0]["path"], dict(dm_ok, onnx_sha256="0"*64))[1]
                   == "deploy_manifest_mismatch:sha_matches_dir"))

    # 静态守卫：抓取通道的用户名/命令必须与工具台一致（避免手写出错的 ssh 命令）
    try:
        src = open(__file__, encoding="utf-8").read()
    except Exception:
        src = ""
    u = re.search(r'^SSH_USER\s*=\s*["\']([^"\']+)["\']', src, re.M)
    checks.append(("capture_channel_guard",
                   bool(u) and u.group(1) == "radxa" and
                   "username=SSH_USER" in src and
                   ("robotctl policy list " + "--json") in src))
    passed = sum(1 for _, p in checks if p)
    print("SELFCHECK %d/%d" % (passed, len(checks)))
    for n, p in checks:
        if not p:
            print("  FAIL:", n)
    return 0 if passed == len(checks) else 3


def main(argv):
    ap = argparse.ArgumentParser(description="板载策略运行时一致性只读取证")
    ap.add_argument("--manifest", help="官方 policy manifest.json")
    ap.add_argument("--policy-list", help="robotctl policy list --json 回包")
    ap.add_argument("--deploy-manifest",
                    help="板载 walk slot 目录下的 manifest.json（fanhao hash 部署必给）")
    ap.add_argument("--capture", action="store_true", help="SSH 只读抓 robotctl policy list --json")
    ap.add_argument("--out", help="--capture 落盘路径")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args(argv)
    if a.selfcheck:
        return selfcheck()
    if a.capture:
        pw = sys.stdin.readline().rstrip("\r\n")
        if not pw:
            print("NO_PASSWORD", file=sys.stderr)
            return 2
        import os
        host = os.environ.get("MD_HOST", "192.168.50.216")
        try:
            rep = capture_policy_list(host, pw, a.out or "E:/tmp/board-policy-list.json")
        except Exception as e:
            print(json.dumps({"verdict": "CAPTURE_FAIL",
                              "error": "%s: %s" % (type(e).__name__, str(e)[:200])},
                             ensure_ascii=False))
            return 4
        print(json.dumps(rep, ensure_ascii=False))
        return 0 if rep["verdict"] == "CAPTURED" else 4
    if not a.manifest:
        ap.print_usage(sys.stderr)
        return 2
    try:
        m = json.load(open(a.manifest, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"verdict": "UNVERIFIED", "error": "manifest: %s" % e},
                         ensure_ascii=False))
        return 3
    if not a.policy_list:
        print(json.dumps(judge_manifest(m), ensure_ascii=False, indent=2))
        return 0
    try:
        pl = json.load(open(a.policy_list, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"verdict": "UNVERIFIED", "error": "policy list: %s" % e},
                         ensure_ascii=False))
        return 3
    dm = None
    if a.deploy_manifest:
        try:
            dm = json.load(open(a.deploy_manifest, encoding="utf-8"))
        except Exception as e:
            print(json.dumps({"verdict": "UNVERIFIED",
                              "error": "deploy manifest: %s" % e}, ensure_ascii=False))
            return 3
    rep = judge_policy_list(m, pl, dm)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["verdict"] != "POLICY_MISMATCH" else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
