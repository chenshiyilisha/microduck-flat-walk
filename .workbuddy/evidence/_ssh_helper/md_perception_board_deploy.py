#!/usr/bin/env python3
"""Deploy perception ring v3 (with frame completeness gate) + decision bridge onto board.

No robotd write, no intent, no physical action. Autonomous must be OFF (fail-closed).
  --selftest   local file sha / py_compile / unit selftests
  --preflight  board read-only sha + service + autonomous gate
  --pack       offline flash-ready manifest; never SSH / never apply
  --apply      backup -> upload staged -> py_compile -> atomic replace -> restart ring
               -> sha readback + journal ok rounds + state.json new-field verify (rollback on fail)
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import md_control69_clients as c  # noqa: E402  (paramiko ssh/sudo_sh/password)

REMOTE_DIR = "/usr/local/lib/md-perception-ring"
SERVICE = "md-perception-ring.service"

FILES = {
    "md_perception_ring_v3.py": "aa5ee0023bacbfd70e70b23dcc7e922bb09d6fa8f89e1421dfe9dcf53782de5f",
    "md_frame_completeness.py": "9adf08ed334676c9ae44a14c62af0c4de5196bc3a46543c983f401d31f28c4a7",
    "md_perception_decision_bridge.py": "0837af108f319b940e3aa686d5117dda10956ebac80dd6a2d4c22b63750bf1d9",
    "verify_head_imu_stream.py": "12a7eee4d8ecb53380e3c4fd5094f97d674d8e22860bea5116e05f7095079bac",
    "probe_sit_backfall.py": "4bca684e5988b10cf6f21755b16e36957f65c1705af2f08859cd99a6045bd3fb",
    "md_active_perception_l1.py": "6c4c987cd4b3981bc0f7eef72d46e6f7f1ffe220a70872cc652c76a7d166f3e2",
    "md_active_perception_stack.py": "10b8a333e9abfc1b2d453039544435f8bf60ca6642e8ffa31f49e8bff0904205",
    "md_tof_nav_onnx.py": "d9d371f89092d55d5820d9960df508995825f7de8239222bb5e17e52294d725e",
    "md_head_exit_guard.py": "54ddeb4328e49b98ff9111678a3cbea6e094067d5c06d640fa7d57cf4eb40db4",
    "md_tof_floor_model.py": "3a6b03583c4d6bd6f798ab24d09f1c77706dd8b7a4b4513e1d0076892a91d85c",
    "md_auto_bringup.py": "888194ffd642ba2b6474b2ed7e80a1a6800c6c24f6cf8202e8bd7dfcf5d1b975",
    # 12-23 19:4x: remaining research assets + real-time 15 Hz plan-only consumer
    "md_realtime_intent_consumer.py": "bc4237009cffad2adf16a3474b83cf9f349b5aa95775042bcef47f9f8c8912bc",
    "md_workbuddy_gateway.py": "ee86ea3b0348667f46444bf66fb62bc268da6c57c6a83804902602067be826e6",
    "md_imu_mount_calib.py": "1d215261dc6f77823a49fabe18c251fbf26c7486df2b2d303bdf0bfb5c6762ad",
    "md_head_imu_mount_adapt.py": "81b0935ed51ed3008a7175d46b9f6a542a43249215595ba2c9c33d6a04666bc0",
    "md_head_imu_mount_cal.py": "64eff2b404cfc960759e04c8bb2499a756790d02b3e7574923053ffc617db334",
    "md_policy_swap_guard.py": "bd0de206790967c0098f593fc1517bc8d9bfdd261f182a7d8e99bdf5a7c465eb",
    "md_head_imu_pose_probe.py": "e158782255cb5ccd16d238e63507693178f4548645fa435fc39e2271e608b630",
    # 12-23 20:0x: HOME-pose head-chain FK + MOUNT calibration
    "md_home_mount_calib.py": "840c1e943da1ffd8b5c7c853fb7530e974c469a20ba2457ac298c31144a6d925",
    "md_home_mount_probe.py": "27ca7fa3952bb056c2c380b8067550a9a9ba0a118fadf91d6cd811cff02fa1cb",
    # 12-23 21:xx: 5-pose robot.calibrationHead + dual-reference MOUNT + evidence gate
    "md_mount_calibration_gate.py": "0852f8a1889031bf3308b0b589786729bd5ee8d9007aa620ca6f5e4c824cb8c8",
    "md_calib_head_multipose.py": "e45b6c4b38660fd7201577700e1880f98bda0d6cec35c80ed4954a751f3ee5f3",
    "md_calib_head_solve.py": "4deeebdbaf4dc8b24031e621bb36fa33ee786dd8951a79f59f3c67aa48fa8269",
    "md_geom_mount_solve.py": "c0a353a08f71550f49b59ee3339ce9346b531997f60feb209f7fd6b629819e61",
    "md_mount_multipose_eval.py": "453447e42ffa94118b0ff7d18a02aae9ef44fe7e8a563fa6522085cff8524813",
}
RING_FIELDS = ("ranges_mm", "valid", "valid_count", "center_min_m", "age_s")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def selftest() -> dict:
    checks = []

    def ck(name, cond, detail=""):
        checks.append({"name": name, "ok": bool(cond), "detail": detail})

    for name, want in FILES.items():
        p = HERE / name
        got = sha256_file(p) if p.exists() else None
        ck("sha_" + name, got == want, f"want={want[:16]} got={(got or 'MISSING')[:16]}")
    for name in FILES:
        r = subprocess.run([sys.executable, "-m", "py_compile", str(HERE / name)],
                           capture_output=True, text=True)
        ck("compile_" + name, r.returncode == 0, r.stderr.strip()[:160])
    for name, expect in (("md_frame_completeness.py", "15/15"),
                         ("md_perception_ring_v3.py", "22/22"),
                         ("md_perception_decision_bridge.py", "70/70"),
                         ("md_realtime_intent_consumer.py", "23/23"),
                         ("md_workbuddy_gateway.py", "32/32"),
                         ("md_imu_mount_calib.py", "17/17"),
                         ("md_head_imu_mount_adapt.py", "10/10"),
                         ("md_head_imu_mount_cal.py", "5/5"),
                         ("md_policy_swap_guard.py", "11/11"),
                         ("md_auto_bringup.py", "7/7"),
                         ("md_home_mount_calib.py", "9/9"),
                         ("md_mount_calibration_gate.py", "10/10")):
        r = subprocess.run([sys.executable, str(HERE / name), "--selftest"],
                           capture_output=True, text=True)
        ck("unit_" + name, r.returncode == 0 and expect in (r.stdout + r.stderr),
           (r.stdout + r.stderr).strip().splitlines()[-1:] and
           (r.stdout + r.stderr).strip().splitlines()[-1][:160])
    ok = all(x["ok"] for x in checks)
    return {"ok": ok, "checks": len(checks), "passed": sum(x["ok"] for x in checks),
            "failed": [x for x in checks if not x["ok"]]}


def preflight() -> dict:
    out = {"online": False, "autonomous": None, "service": None, "sha": {}, "errors": [], "ok": False}
    p = subprocess.run(["ping", "-n", "1", "-w", "1200", c.BOARD], capture_output=True)
    if p.returncode != 0:
        out["errors"].append("BOARD_OFFLINE")
        return out
    out["online"] = True
    out["autonomous"] = not c.autonomous_off()
    if out["autonomous"]:
        out["errors"].append("AUTONOMOUS_ON_REFUSE")
    rc, o, _ = c.ssh(f"systemctl is-active {SERVICE}; systemctl show {SERVICE} -p MainPID --value")
    out["service"] = o.strip().splitlines()[0] if o.strip() else None
    out["pid"] = o.strip().splitlines()[-1] if o.strip() else None
    rc, o, _ = c.ssh("sha256sum " + " ".join(f"{REMOTE_DIR}/{n}" for n in FILES))
    for line in o.splitlines():
        m = re.match(r"^\s*([0-9a-fA-F]{64})\s+(\S+)$", line)
        if m:
            out["sha"][Path(m.group(2)).name] = m.group(1)
    out["stale"] = [n for n, want in FILES.items() if out["sha"].get(n) != want]
    out["ok"] = not out["errors"] and out["service"] == "active"
    return out


def apply() -> dict:
    st = selftest()
    if not st["ok"]:
        raise RuntimeError("LOCAL_SELFTEST_FAIL: " + json.dumps(st["failed"], ensure_ascii=False))
    pf = preflight()
    if pf["errors"]:
        raise RuntimeError("PREFLIGHT_REFUSE: " + ",".join(pf["errors"]))
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    stage = f"{REMOTE_DIR}/.stage-{ts}"
    backup = f"{REMOTE_DIR}/backup-{ts}"
    import paramiko

    cl = paramiko.SSHClient()
    cl.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cl.connect(c.BOARD, username=c.USER, password=c.password(), timeout=12,
               allow_agent=False, look_for_keys=False)
    try:
        sftp = cl.open_sftp()
        sftp.mkdir(stage)
        for name in FILES:
            sftp.put(str(HERE / name), f"{stage}/{name}")
        sftp.close()
        # 编译失败硬中止：不碰在役文件
        rc, o, e = c.ssh(f"cd {stage} && python3 -m py_compile {' '.join(FILES)} "
                         f"&& python3 md_frame_completeness.py --selftest >/dev/null "
                         f"&& python3 md_perception_ring_v3.py --selftest >/dev/null "
                         f"&& python3 md_perception_decision_bridge.py --selftest >/dev/null "
                         f"&& python3 md_auto_bringup.py --selftest >/dev/null "
                         f"&& python3 md_realtime_intent_consumer.py --selftest >/dev/null "
                         f"&& python3 md_workbuddy_gateway.py --selftest >/dev/null "
                         f"&& python3 md_imu_mount_calib.py --selftest >/dev/null "
                         f"&& python3 md_head_imu_mount_adapt.py --selftest >/dev/null "
                         f"&& python3 md_head_imu_mount_cal.py --selftest >/dev/null "
                         f"&& python3 md_policy_swap_guard.py --selftest >/dev/null "
                         f"&& python3 md_home_mount_calib.py --selftest >/dev/null "
                         f"&& python3 md_mount_calibration_gate.py --selftest >/dev/null")
        if rc != 0:
            c.ssh(f"rm -rf {stage}")
            raise RuntimeError(f"BOARD_COMPILE_OR_UNIT_FAIL rc={rc} err={(o + e)[-600:]}")
        # 备份 + 原子替换
        rc, o, e = c.ssh(
            f"mkdir -p {backup} && "
            + " && ".join(f"[ ! -f {REMOTE_DIR}/{n} ] || cp -p {REMOTE_DIR}/{n} {backup}/{n}"
                          for n in FILES)
            + " && "
            + " && ".join(f"cp -p {stage}/{n} {REMOTE_DIR}/{n}.new && "
                          f"mv -f {REMOTE_DIR}/{n}.new {REMOTE_DIR}/{n}" for n in FILES)
            + f" && rm -rf {stage} && echo INSTALLED"
        )
        if rc != 0 or "INSTALLED" not in o:
            raise RuntimeError(f"INSTALL_FAIL rc={rc} {(o + e)[-600:]}")
        try:
            rc, o, e = c.sudo_sh(f"systemctl restart {SERVICE} && systemctl is-active {SERVICE}")
            if rc != 0 or "active" not in o:
                raise RuntimeError(f"RESTART_FAIL rc={rc} {(o + e)[-600:]}")
            # sha 回读
            rc, o, _ = c.ssh("sha256sum " + " ".join(f"{REMOTE_DIR}/{n}" for n in FILES))
            shas = {}
            for line in o.splitlines():
                m = re.match(r"^\s*([0-9a-fA-F]{64})\s+(\S+)$", line)
                if m:
                    shas[Path(m.group(2)).name] = m.group(1)
            mismatch = [n for n, want in FILES.items() if shas.get(n) != want]
            if mismatch:
                raise RuntimeError("SHA_READBACK_MISMATCH: " + ",".join(mismatch))
            # 等新进程至少 2 轮 ok=True
            rc, o, _ = c.ssh(f"systemctl show {SERVICE} -p MainPID --value")
            new_pid = o.strip().splitlines()[0]
            rounds = []
            for _ in range(20):
                rc, o, _ = c.ssh(rf"journalctl -u {SERVICE} -n 60 --no-pager | "
                                 rf"grep 'python3\[{new_pid}\]' | grep 'RING_DAEMON' | tail -3")
                rounds = [l for l in o.splitlines() if "ok=True" in l and "errors=[]" in l]
                if len(rounds) >= 2:
                    break
                time.sleep(1)
            if len(rounds) < 2:
                raise RuntimeError("RING_DAEMON_NO_OK_ROUNDS")
            rc, o, _ = c.ssh("cat /tmp/md-perception-ring/state.json")
            state = json.loads(o)
            tof_entries = state.get("tof") or []
            missing = [f for f in RING_FIELDS if not (tof_entries and f in tof_entries[0])]
            if missing:
                raise RuntimeError("STATE_NEW_FIELDS_MISSING: " + ",".join(missing))
            return {"ok": True, "backup": backup, "new_pid": new_pid,
                    "rounds": rounds[-2:], "sha": {k: v[:16] for k, v in shas.items()},
                    "state_tof_keys": sorted(tof_entries[0].keys()),
                    "state_ok": state.get("ok"), "state_errors": state.get("errors")}
        except Exception as exc:
            # 回滚文件 + 重启服务
            c.ssh(" && ".join(f"[ ! -f {backup}/{n} ] || cp -p {backup}/{n} {REMOTE_DIR}/{n}"
                              for n in FILES))
            c.sudo_sh(f"systemctl restart {SERVICE}")
            raise RuntimeError(f"POST_INSTALL_VERIFY_FAIL_ROLLED_BACK: {exc}")
    finally:
        cl.close()


def pack() -> dict:
    """Offline flash-ready manifest. Never SSH, never apply, never treat board as online."""
    st = selftest()
    consumer = HERE / "md_realtime_intent_consumer.py"
    rollback = HERE.parent / "control69-flash-backups" / "md_realtime_intent_consumer.py.bak-pre-subscribe-20261224"
    out_path = HERE.parent / "err113-intent-consumer-flash-ready-20261224.json"
    payload = {
        "kind": "err113_intent_consumer_flash_ready",
        "date": "2026-12-24",
        "board_written": False,
        "apply_ran": False,
        "live": "UNVERIFIED",
        "ship_verdict": "NOT_SHIPPABLE",
        "reason": "error 113: robot.state is a notification on robot.subscribe, not an RPC method",
        "consumer": str(consumer),
        "consumer_sha256": sha256_file(consumer) if consumer.is_file() else None,
        "rollback": str(rollback),
        "rollback_sha256": sha256_file(rollback) if rollback.is_file() else None,
        "selftest": st,
        "board_online_required": True,
        "forbidden_now": ["--apply", "--preflight against expired IP", "autonomous on", "physical intent"],
        "when_board_online": [
            "confirm live IP from net.status or user; do not use 192.168.50.216",
            "md_duck_ai.py --status must not be UNVERIFIED",
            "python md_perception_board_deploy.py --selftest",
            "python md_perception_board_deploy.py --preflight",
            "python md_perception_board_deploy.py --apply",
            "sha readback + 15Hz plan-only observe; fallen/pad_driving must not be fake-unknown",
        ],
    }
    payload["ok"] = bool(st.get("ok")) and payload["consumer_sha256"] is not None and rollback.is_file()
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    payload["pack_path"] = str(out_path)
    return payload


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--preflight", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--pack", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        r = selftest()
    elif a.pack:
        r = pack()
    elif a.preflight:
        r = preflight()
    elif a.apply:
        r = apply()
    else:
        ap.print_help()
        return 2
    print(json.dumps(r, ensure_ascii=False, indent=2) if a.json else
          json.dumps(r, ensure_ascii=False, separators=(",", ":")))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
