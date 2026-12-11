#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""policy 槽修复判定器：只读证据判定「健康修好、但可走仍 BLOCKED」。

输入目录需含：robotd-config-baseline / policy-slot-dryrun / policy-slot-apply /
robotd-restart / online-probe-post-repair / velstand-contract-read（均 json）。
selftest 含负对照，CLI --run <dir> 真跑。
"""
import copy
import json
import sys
from pathlib import Path

OLD_SHA = "339f4cad94215565fb8cda0fbf2ad11ce6e979d15214ba3a5ea9df3ffc57eb55"
NEW_SHA = "9a00a14d80311eeaa0651fef0f98cd5e74e5fb631cc732e234e43a6e6074914d"
NEW_WALK = ("/opt/robot/feetech-ft5-r5/models/"
            "1cbf8730eadd75a5704332c9f3c10f60/policy.onnx")
NEW_SHA256 = "1cbf8730eadd75a5704332c9f3c10f60bfa9412135b907831c9dbd731ce1795f"
NEW_STAND = "none"
CHANGED = ['"walk" = "%s"' % NEW_WALK, '"stand" = "none"']
FILES = {
    "baseline": "robotd-config-baseline.json",
    "dry": "policy-slot-dryrun.json",
    "apply": "policy-slot-apply.json",
    "restart": "robotd-restart.json",
    "post": "online-probe-post-repair.json",
    "contract": "velstand-contract-read.json",
    "cli": "cli-health-post-repair.json",
    "tomlfiles": "robotd-toml-files.json",
    "padd": "padd-restart.json",
}


def judge(e):
    b, d, a, r, p, c = (e[k] for k in ("baseline", "dry", "apply", "restart", "post", "contract"))
    ck = []

    def add(name, ok):
        ck.append((name, bool(ok)))

    add("baseline_sha", b.get("sha256") == OLD_SHA)
    pol = b.get("policy", {})
    add("baseline_old_slots", pol.get("walk", "").endswith("seed-v5/alpha_stand.onnx")
        and pol.get("stand", "").endswith("seed-v5/alpha_stand.onnx"))
    add("baseline_custom_only_enabled", pol.get("custom_only") is True and pol.get("enabled") is True)
    add("dry_run_ok", d.get("result") == "DRY_RUN_OK" and d.get("config_sha_before") == OLD_SHA
        and d.get("config_sha_after") == NEW_SHA)
    add("apply_ok", a.get("result") == "APPLY_OK" and a.get("config_sha_before") == OLD_SHA
        and a.get("config_sha_after") == NEW_SHA and a.get("config_sha_verified") == NEW_SHA)
    add("apply_only_two_lines", a.get("changed_lines") == CHANGED)
    add("backup_created", bool(a.get("backup_path")))
    add("restart_ok", r.get("result") == "RESTART_OK" and r.get("systemctl_rc") == 0
        and r.get("safeToRestart") is True)
    add("before_unhealthy_named", not r.get("before", {}).get("healthy")
        and "seed-v5" in (r.get("before", {}).get("reason") or ""))
    after = r.get("after", {})
    add("after_healthy_named", after.get("healthy") is True and after.get("reason") is None)
    add("still_not_armed", after.get("policy_enabled") is False and after.get("torque_enabled") is False
        and after.get("homed") is False and after.get("home_start_guard_ready") is False)
    lm = after.get("loaded_models", {})
    walk = lm.get("walk") if isinstance(lm, dict) else None
    add("correct_walk_loaded", isinstance(walk, dict) and walk.get("path") == NEW_WALK
        and walk.get("sha256") == NEW_SHA256)
    add("stand_none", isinstance(lm, dict) and lm.get("stand") is None)
    hp = p.get("rpc", {}).get("robot.health", {}).get("result", {})
    bs = p.get("rpc", {}).get("robot.busStatus", {}).get("result", {})
    nat = bs.get("native", {}) if isinstance(bs, dict) else {}
    joints = nat.get("joints", []) if isinstance(nat, dict) else []
    add("post_healthy", hp.get("healthy") is True and hp.get("reason") is None)
    add("post_servo_online", len(joints) == 15
        and all(j.get("feedback_fresh") for j in joints if isinstance(j, dict))
        and nat.get("all_joints_fresh") is True)
    add("post_gate_still_blocked", not bs.get("homed")
        and not (bs.get("home_start_guard") or {}).get("ready"))
    zj = (((c.get("contract") or {}).get("hardware_calibration") or {}).get("data") or {}).get("joints") or []
    zvals = [j.get("zero_raw") for j in zj if isinstance(j, dict)]
    add("zero_still_sample", any(v in zvals for v in (2176, 1372, 1599)))
    cli = e.get("cli") or {}
    if cli:
        hcli = cli.get("commands", {}).get("health", {})
        pcli = cli.get("commands", {}).get("policy list", {})
        add("cli_healthy_rc0", hcli.get("rc") == 0 and (cli.get("health_parsed") or {}).get("healthy") is True)
        add("cli_walk_path", NEW_WALK in (pcli.get("out") or ""))
        add("cli_stand_off", "stand" in (pcli.get("out") or "") and "off" in (pcli.get("out") or ""))
    tf = e.get("tomlfiles") or {}
    if tf:
        by_path = {x.get("path"): x for x in tf.get("files", []) if isinstance(x, dict)}
        main = by_path.get("/etc/robot/feetech-ft5/robotd.toml", {})
        saved = by_path.get("/etc/robot/feetech-ft5/robotd.saved.toml", {})
        add("two_toml_synced", bool(main.get("sha256")) and main.get("sha256") == saved.get("sha256"))
        for key, one in (("main", main), ("saved", saved)):
            po = one.get("policy", {})
            add("two_toml_%s_slots" % key, po.get("walk") == NEW_WALK and po.get("stand") == NEW_STAND)
    padd = e.get("padd") or {}
    if padd:
        after = padd.get("after", {})
        add("padd_recovered", padd.get("result") == "PADD_RESTART_OK"
            and (after.get("state") or {}).get("active") is True)

    failed = [n for n, ok in ck if not ok]
    out = {"verdict": "POLICY_SLOT_REPAIR_PASS" if not failed else "POLICY_SLOT_REPAIR_FAIL",
           "checks": len(ck), "passed": len(ck) - len(failed), "failed": failed,
           "claim": "healthy_fixed_but_walk_still_blocked"}
    return out


def good_evidence():
    walk_loaded = {"path": NEW_WALK, "sha256": NEW_SHA256}
    joints = [{"feedback_fresh": True, "consecutive_missing": 0, "volts": 8.0} for _ in range(15)]
    return {
        "baseline": {"sha256": OLD_SHA, "policy": {"walk": "/opt/robot/policies/releases/seed-v5/alpha_stand.onnx",
                                                    "stand": "/opt/robot/policies/releases/seed-v5/alpha_stand.onnx",
                                                    "custom_only": True, "enabled": True}},
        "dry": {"result": "DRY_RUN_OK", "config_sha_before": OLD_SHA, "config_sha_after": NEW_SHA},
        "apply": {"result": "APPLY_OK", "config_sha_before": OLD_SHA, "config_sha_after": NEW_SHA,
                  "config_sha_verified": NEW_SHA, "changed_lines": list(CHANGED),
                  "backup_path": "/etc/robot/feetech-ft5/robotd.toml.bak"},
        "restart": {"result": "RESTART_OK", "systemctl_rc": 0, "safeToRestart": True,
                    "before": {"healthy": False, "reason": "policy unavailable: seed-v5/... missing"},
                    "after": {"healthy": True, "reason": None, "policy_enabled": False,
                              "torque_enabled": False, "homed": False, "home_start_guard_ready": False,
                              "loaded_models": {"walk": walk_loaded, "stand": None}}},
        "post": {"rpc": {"robot.health": {"status": "OK", "result": {"healthy": True, "reason": None}},
                         "robot.busStatus": {"status": "OK", "result": {
                             "homed": False, "home_start_guard": {"ready": False},
                             "native": {"all_joints_fresh": True, "joints": joints}}}}},
        "contract": {"contract": {"hardware_calibration": {"data": {"joints": [
            {"zero_raw": 1599}, {"zero_raw": 1372}, {"zero_raw": 2176}]}}}},
        "cli": {"health_parsed": {"healthy": True},
                "commands": {"health": {"rc": 0, "out": "robot healthy"},
                             "policy list": {"rc": 0, "out": "* walk local %s\n* stand off\n" % NEW_WALK}}},
        "tomlfiles": {"files": [
            {"path": "/etc/robot/feetech-ft5/robotd.toml", "sha256": NEW_SHA,
             "policy": {"walk": NEW_WALK, "stand": NEW_STAND}},
            {"path": "/etc/robot/feetech-ft5/robotd.saved.toml", "sha256": NEW_SHA,
             "policy": {"walk": NEW_WALK, "stand": NEW_STAND}},
        ]},
        "padd": {"result": "PADD_RESTART_OK", "after": {"state": {"active": True}}},
    }


def selftest():
    good = good_evidence()
    checks = [("base_pass", judge(good)["verdict"] == "POLICY_SLOT_REPAIR_PASS")]
    mutations = [
        ("neg_apply_not_applied", lambda e: e["apply"].update(result="NO_ACTION")),
        ("neg_after_unhealthy", lambda e: e["restart"]["after"].update(healthy=False)),
        ("neg_gate_became_ready", lambda e: (
            e["post"]["rpc"]["robot.busStatus"]["result"].update(homed=True),
            e["post"]["rpc"]["robot.busStatus"]["result"]["home_start_guard"].update(ready=True))),
        ("neg_baseline_sha", lambda e: e["baseline"].update(sha256="deadbeef")),
        ("neg_extra_config_line", lambda e: e["apply"].update(
            changed_lines=list(CHANGED) + ['"gain" = 999'])),
        ("neg_unknown_walk", lambda e: e["restart"]["after"]["loaded_models"]["walk"].update(path="/tmp/x.onnx")),
    ]
    for name, mut in mutations:
        bad = copy.deepcopy(good)
        mut(bad)
        checks.append((name, judge(bad)["verdict"] == "POLICY_SLOT_REPAIR_FAIL"))
    ok = all(p for _, p in checks)
    for n, p in checks:
        print("  [%-4s] %s" % ("PASS" if p else "FAIL", n))
    print("SELFTEST %d/%d %s" % (sum(1 for _, p in checks if p), len(checks), "ALL_PASS" if ok else "FAILED"))
    return 0 if ok else 2


def main():
    args = sys.argv[1:]
    if "--selftest" in args:
        return selftest()
    if "--run" not in args or len(args) < args.index("--run") + 2:
        print("usage: --selftest | --run <evidence-dir>")
        return 2
    d = Path(args[args.index("--run") + 1])
    e = {}
    for k, fn in FILES.items():
        f = d / fn
        e[k] = json.load(open(f, encoding="utf-8")) if f.exists() else {}
    r = judge(e)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r["verdict"] == "POLICY_SLOT_REPAIR_PASS" else 3


if __name__ == "__main__":
    sys.exit(main())
