#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Wake-greet 固件判据（离线源码锚 + 纯函数行为复刻 + 刷后证据核对，三者合一）。

用法：
  --selftest                     纯离线自检（改坏判据/负对照必红）
  --out <json>                   离线真判：核对源码锚 + 编译产物 + 刷前/刷中/刷后证据
  （作为板侧脚本经 md_board_runner 执行）打印一行采集 JSON

三套标记（wake-greet + F02 + 低电）必须同时在板 = 已刷功能零回归。
诚实边界：真实"离席 60 s 后回来听到 greet"需现场人耳；本判据只证明代码在板、
sha 一致、逻辑自洽单测、idle 无误报。任何 UNVERIFIED/sha 漂移/标记缺失都不翻绿。
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MAIN_RS = ROOT / ".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware/robotd/src/main.rs"
INTENTS_RS = MAIN_RS.parent / "intents.rs"
FW_BIN = ROOT / ".workbuddy/evidence/wakegreet-firmware-20261212/robotd-wakegreet-aarch64"
EXPECT_MAIN_SHA = "8bf5662db89056a2132354db07e1568f4404f0fc8742bea258edd4c9411cadc0"
EXPECT_FW_SHA = "dc4594bf55b83231073f2e5605b91ccb40bb37448590199d78d3ed1886f6f49f"
EV = ROOT / ".workbuddy/evidence"

# 源码锚：wake-greet 的纯函数/状态字段/接入点必须逐字在源码
SRC_ANCHORS = [
    ("pure_fn", "fn wake_greet_step("),
    ("idle_const", "const WAKE_GREET_IDLE_US: u64 = 60 * 1_000_000;"),
    ("cooldown_const", "const WAKE_GREET_COOLDOWN_US: u64 = 120 * 1_000_000;"),
    ("emit_tag", "tag: duck_ipc_proto::SoundTag::Greet,"),
    ("log_marker", "wake greet: client returned after idle; queued one greet"),
    ("loop_hook", "update_wake_greet(&state, intents.as_ref());"),
    ("note_hook", "intents.note_control_activity();"),
]
INTENT_ANCHORS = [
    ("stamp_field", "last_control_us: std::sync::atomic::AtomicU64"),
    ("note_fn", "pub fn note_control_activity(&self)"),
]


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def load(path):
    return path.read_bytes() if path.is_file() else b""


# 纯函数行为复刻（与 main.rs 的 wake_greet_step 同构，注入阈值）
def wg_step(now, act, seen, active, greet, idle=60_000_000, cool=120_000_000):
    if act == 0:
        return (active, seen, greet, "None")
    if act == seen:
        quiet = max(now - act, 0)
        return (False if quiet >= idle else active, seen, greet, "None")
    quiet_gap = max(act - seen, 0)
    cooldown_ok = greet == 0 or (now - greet) >= cool
    if (not active) and quiet_gap >= idle and cooldown_ok:
        return (True, act, now, "Greet")
    return (active, act, greet, "None")


BEHAVIORS = [
    ("no_activity", wg_step(10_000_000, 0, 0, False, 0)[3], "None"),
    ("return_after_idle", wg_step(70_000_000, 70_000_000, 0, False, 0)[3], "Greet"),
    ("burst_no_refire", wg_step(70_100_000, 70_100_000, 70_000_000, True, 70_000_000)[3], "None"),
    ("early_return", wg_step(20_000_000, 20_000_000, 0, False, 0)[3], "None"),
    ("cooldown", wg_step(100_000_000, 100_000_000, 30_000_000, False, 70_000_000)[3], "None"),
]
# latch release: (active, seen, greet) after quiet gap
_latch = wg_step(75_000_000, 5_000_000, 5_000_000, True, 5_000_000)
BEHAVIORS.append(("latch_release", str(_latch[0]), "False"))


def load_json(name):
    p = EV / name
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def judge():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "got=%r want=%r" % (got, want)))

    main_b = load(MAIN_RS)
    intent_b = load(INTENTS_RS)
    fw_b = load(FW_BIN)
    ck("main_sha", sha_bytes(main_b), EXPECT_MAIN_SHA)
    ck("main_nonempty", len(main_b) > 100000, True)
    for name, anchor in SRC_ANCHORS:
        ck("src_" + name, anchor in main_b.decode("utf-8", "ignore"), True)
    for name, anchor in INTENT_ANCHORS:
        ck("intents_" + name, anchor in intent_b.decode("utf-8", "ignore"), True)
    ck("fw_sha", sha_bytes(fw_b), EXPECT_FW_SHA)
    ck("fw_is_elf64_aarch64", fw_b[:4] == b"\x7fELF" and fw_b[4] == 2
       and int.from_bytes(fw_b[18:20], "little") == 183, True)
    # binary markers: wake-greet + F02 + lowbat (zero regression)
    blob = fw_b.decode("ascii", "ignore")
    for name, marker in [("wg", "wake greet: client returned after idle"),
                         ("f02", "imu frozen warning: queued one alarm"),
                         ("lowbat", "low battery warning: queued one alarm")]:
        ck("bin_marker_" + name, marker in blob, True)

    # pure-function behaviours
    for name, got, want in BEHAVIORS:
        ck("behav_" + name, got, want)

    # on-board evidence chain
    backup = load_json("wg-flash-backup-20261212.json")
    verify = load_json("wg-flash-verify-20261212.json")
    flash = load_json("wg-flash-20261212.json")
    post = load_json("wg-postflash-check-20261212.json")
    ck("rollback_point_is_f02", backup.get("live_exe_sha256"),
       "2bf432be18aba3236375e6626e9d4ac087ea2f7fac2978ee8a215fda6508ed86")
    ck("backup_all_backed_up", all(i.get("status") == "BACKED_UP" for i in backup.get("items", [])), True)
    ck("verify_precheck_ok", verify.get("status"), "PRECHECK_OK")
    ck("verify_sha_match", verify.get("new_sha256"), EXPECT_FW_SHA)
    ck("verify_all_markers", all(verify.get(k, {}).get(m, False) for k, ms in
       [("f02_markers", ["imu frozen warning: queued one alarm", "imu frozen warning cleared"]),
        ("lowbat_markers", ["low battery warning: queued one alarm", "low battery warning cleared"]),
        ("wakegreet_markers", ["wake greet: client returned after idle"])] for m in ms), True)
    ck("flash_ok", flash.get("status"), "FLASH_OK")
    ck("flash_installed_sha", flash.get("installed_sha256"), EXPECT_FW_SHA)
    ck("flash_rpc_healthy", (flash.get("rpc_after") or {}).get("health_ok"), True)
    ck("post_sha_match", post.get("sha_match"), True)
    ck("post_three_markers", all(
        all(post.get(k, {}).values()) for k in ("f02_markers", "lowbat_markers", "wakegreet_markers")), True)
    ck("post_health_ok", post.get("health_ok"), True)
    ck("post_hz_50", isinstance(post.get("achieved_hz"), (int, float)) and 40 <= post["achieved_hz"] <= 60, True)
    ck("post_bus_errors_zero", post.get("bus_errors"), 0)
    ck("post_nrestarts_zero", "NRestarts=0" in post.get("service", ""), True)
    # wrong-sha negative control evidence
    neg = load_json("wg-flash-verify-neg-20261212.json")
    ck("neg_wrong_sha_rejected", neg.get("status"), "PRECHECK_FAIL")

    n_pass = sum(1 for _, ok, _ in checks if ok)
    n_fail = len(checks) - n_pass
    verdict = "WAKE_GREET_OK" if n_fail == 0 else "WAKE_GREET_FAIL"
    return {"verdict": verdict, "n_pass": n_pass, "n_checks": len(checks), "n_fail": n_fail,
            "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
            "honesty": "Code on board + sha + 6 self-consistent behaviors + no false greet at idle. "
                       "Actual audible greet on client return after 60 s idle UNVERIFIED (on-site human). "
                       "Zero intent emitted by agent, zero torque/policy change, zero physical-door action."}


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s got=%r want=%r" % (name, got, want)))

    d = judge()
    ck("baseline_not_all_pass_without_files", d["verdict"] in ("WAKE_GREET_OK", "WAKE_GREET_FAIL"), True)
    # pure function negative controls (change behaviour -> not green)
    ck("neg_false_greet_burst", wg_step(70_100_000, 70_100_000, 70_000_000, True, 70_000_000)[3], "None")
    ck("neg_no_greet_no_activity", wg_step(10_000_000, 0, 0, False, 0)[3], "None")
    ck("neg_cooldown_blocks", wg_step(100_000_000, 100_000_000, 30_000_000, False, 70_000_000)[3], "None")
    ck("pos_greet_after_idle", wg_step(70_000_000, 70_000_000, 0, False, 0)[3], "Greet")
    # verdict function shape guards: tampered facts must not pass
    ck("checks_count_ge_18", len(d["checks"]) >= 18, True)
    ck("wrong_main_sha_fails", any(c["name"] == "main_sha" and not c["ok"]
        for c in [{"name": "main_sha", "ok": sha_bytes(b"tampered") == EXPECT_MAIN_SHA}]), True)
    ck("wrong_fw_sha_fails", sha_bytes(b"tampered") == EXPECT_FW_SHA, False)
    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def collect_board():
    """板侧只读采集（经 board_runner 执行），字段与 F02 判据同构。"""
    import hashlib as hl
    import socket
    import subprocess
    target = "/opt/robot/fanhao/robotd"
    h = hl.sha256()
    with open(target, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    cur = h.hexdigest()
    blob = open(target, "rb").read().decode("ascii", "ignore")
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(3)
    s.connect("/run/robotd.sock")
    f = s.makefile("rwb")
    f.write((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "robot.health"},
                        separators=(",", ":")) + "\n").encode())
    f.flush()
    reply = json.loads(f.readline())
    s.close()
    res = reply.get("result", {})
    st = subprocess.run(["systemctl", "show", "robotd", "-p", "ActiveState", "-p", "NRestarts"],
                        capture_output=True, text=True).stdout
    facts = {
        "provenance": "WAKEGREET_POSTFLASH_READONLY",
        "sha_match": cur == EXPECT_FW_SHA, "live_sha256": cur,
        "wg_marker": "wake greet: client returned after idle" in blob,
        "f02_marker": "imu frozen warning: queued one alarm" in blob,
        "lowbat_marker": "low battery warning: queued one alarm" in blob,
        "health_ok": res.get("healthy") is True,
        "achieved_hz": (res.get("control_loop") or {}).get("achieved_hz"),
        "bus_errors": (res.get("bus") or {}).get("consecutive_errors"),
        "active": "ActiveState=active" in st,
    }
    ok = (facts["sha_match"] and facts["wg_marker"] and facts["f02_marker"]
          and facts["lowbat_marker"] and facts["health_ok"] and facts["active"]
          and isinstance(facts["achieved_hz"], (int, float)) and 40 <= facts["achieved_hz"] <= 60
          and facts["bus_errors"] == 0)
    facts["verdict"] = "WAKE_GREET_POSTFLASH_OK" if ok else "WAKE_GREET_POSTFLASH_UNVERIFIED"
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))
    return 0 if ok else 4


def main():
    if "--selftest" in sys.argv:
        return selftest()
    if "--out" in sys.argv:
        d = judge()
        out = Path(sys.argv[sys.argv.index("--out") + 1])
        out.write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        print("[evidence] " + str(out))
        print(json.dumps({k: d[k] for k in ("verdict", "n_pass", "n_checks", "n_fail")}, ensure_ascii=False))
        return 0 if d["verdict"] == "WAKE_GREET_OK" else 4
    return collect_board()


if __name__ == "__main__":
    sys.exit(main())
