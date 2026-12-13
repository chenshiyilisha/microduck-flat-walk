#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""F02 IMU 冻结提示·预备判据（离线、零板写、零固件改动）。

背景：用户要求"把能落地的落地"。候选功能审计里 F02（IMU 冻结提示）是
一手判据源最完整的一项：上游 duck-control/bus.rs 有 STALE_RUN_WARN=25 与
"orientation is frozen" 日志；duck-ipc-proto/lib.rs 有 ImuHealth::FROZEN_RUN=25
和 frozen() 判据。但上游**只记日志、不发声**；发声是新增行为，改固件需独立拍板。

本工具把 F02 做成与已落地低电判据同构的"预备判据"，三件独立检查：
  1. SOURCE ANCHOR：bus.rs / lib.rs 的 sha + 定义阈值与日志的精确片段；
  2. DERIVED THRESHOLD：从 50Hz 与 0.5s 派生 25 读，并核对两处常量一致；
  3. BEHAVIOUR SPEC：Python 复刻 frozen/提示状态机（触发/一次性/迟滞恢复/
     冷却门/未知值 no-op）真值表。

诚实边界（最重要）：
  - 这是**预备判据**，不是已实现功能：没有改 main.rs、没有刷机、没有发声。
  - item 3 跑的是 Python 复刻 SPEC，不是 Rust 二进制；真机 IMU 冻结发声
    仍 UNVERIFIED（需拍板改固件+注入冻结样本）。
  - COLLECTED/REPLICA_OK ≠ PASS；本工具不接 intent、不碰电机写句柄。

真判 IMU_FROZEN_PREP_OK 表示"预备判据自洽且源码锚仍匹配"，不表示功能已上线。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os

UP = ("Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b"
      "/microduck-hd1910/firmware")
BUS_REL = UP + "/duck-control/src/bus.rs"
IPC_REL = UP + "/duck-ipc-proto/src/lib.rs"
DEFAULT_UPSTREAM = "E:/WorkBuddy/2026-10-23-08-26-15/.upstream/control48-full"

EXPECT_BUS_SHA = "a3b7ea94f22e3bdcbd6076bb867771e83e48b8d003f6483621ecb47dcafe47ab"
EXPECT_IPC_SHA = "44bbc8e240fec7733d5ac0dfe982217a01d676fa7a984aef91d66139fefe33f6"

# 精确源码片段：删/改任一规则必红。
FRAGMENTS = {
    "bus_stale_const": "const STALE_RUN_WARN: u64 = 25;",
    "bus_half_second_doc": "25 reads is half a second at 50 Hz",
    "bus_kept_in_step": "Kept in step with `ImuHealth::FROZEN_RUN`",
    "bus_warn_log": '"imu board has returned the same sample {run} reads running — orientation is frozen"',
    "bus_observe": "if run == STALE_RUN_WARN || (run > STALE_RUN_WARN && run.is_multiple_of(500))",
    "ipc_frozen_const": "pub const FROZEN_RUN: u64 = 25;",
    "ipc_stale_field": "pub consecutive_stale_blocks: u64,",
    "ipc_frozen_cmp": "self.consecutive_stale_blocks >= Self::FROZEN_RUN",
}

CTRL_HZ = 50          # bus.rs 文档明示 50Hz
HALF_SECOND_S = 0.5   # bus.rs 文档明示 "half a second"
EXPECT_RUN = 25       # 两处常量
COOLDOWN_READS = 500  # bus.rs: run > STALE_RUN_WARN && run.is_multiple_of(500)
U64_MAX = 2**64 - 1


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def derive_run(ctrl_hz=CTRL_HZ, half_second_s=HALF_SECOND_S):
    """从 50Hz / 0.5s 派生 25 读；核对整数且与常量一致。"""
    derived = ctrl_hz * half_second_s
    return {
        "derived": derived,
        "is_integer": abs(derived - round(derived)) < 1e-9,
        "run": int(round(derived)),
        "matches_const": int(round(derived)) == EXPECT_RUN,
    }


def frozen_step(stale_run, active, last_warn_run, now_run,
                run_threshold=EXPECT_RUN, cooldown=COOLDOWN_READS):
    """Python 复刻：IMU 冻结提示状态机（首次触发/一次性/恢复/冷却/未知 no-op）。

    输入 stale_run=当前连续 stale 读计数；None/NaN 视为未知 no-op。
    返回 (active, last_warn_run, action)  action ∈ Emit/Clear/None。
    """
    if (stale_run is None
            or (isinstance(stale_run, float) and not math.isfinite(stale_run))
            or stale_run < 0):
        return (active, last_warn_run, "None")
    if stale_run >= run_threshold:
        never_warned = last_warn_run == U64_MAX
        cooldown_due = (stale_run > run_threshold and stale_run % cooldown == 0)
        if not active and (never_warned or cooldown_due):
            return (True, now_run, "Emit")
        return (active, last_warn_run, "None")
    # 恢复到非冻结：清除 active
    return (False, last_warn_run, "Clear" if active else "None")


def truth_table():
    cases = [
        ("first freeze at threshold", EXPECT_RUN, False, U64_MAX, EXPECT_RUN, True, "now", "Emit"),
        ("freeze above threshold", 30, False, U64_MAX, 30, True, "now", "Emit"),
        ("once-only: still frozen, no repeat", 30, True, 30, 31, True, "kept", "None"),
        ("recover to non-frozen -> clear", 5, True, 30, 40, False, "kept", "Clear"),
        ("clear is no-op when not active", 5, False, 30, 40, False, "kept", "None"),
        ("cooldown: 500 not frozen -> no emit", 200, False, 30, 200, False, "kept", "None"),
        ("cooldown block at 600 (not multiple of 500)", 600, False, 30, 600, False, "kept", "None"),
        ("cooldown re-emit at 1000 (2*500)", 1000, False, 30, 1000, True, "now", "Emit"),
        ("unknown stale (None) -> no-op", None, True, 30, 500, True, "kept", "None"),
        ("NaN stale -> no-op", float("nan"), True, 30, 500, True, "kept", "None"),
        ("inf stale -> no-op", float("inf"), True, 30, 500, True, "kept", "None"),
        ("below threshold never-warned -> no-op", 10, False, U64_MAX, 10, False, "kept", "None"),
    ]
    rows = []
    for name, run, active, last, now, exp_a, exp_lk, exp_act in cases:
        a, l, act = frozen_step(run, active, last, now)
        last_ok = (l == now) if exp_lk == "now" else (l == last)
        ok = (a == exp_a) and last_ok and (act == exp_act)
        rows.append({"case": name,
                     "stale_run": ("nan" if isinstance(run, float) and math.isnan(run) else run),
                     "got": [a, "now" if l == now else "kept", act],
                     "want": [exp_a, exp_lk, exp_act], "ok": ok})
    return rows


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %r (want %r)" % (name, got, want)))

    d = derive_run()
    ck("derive_integer", d["is_integer"], True)
    ck("derive_25", d["run"], 25)
    ck("derive_matches_const", d["matches_const"], True)
    ck("derive_bad_hz", derive_run(ctrl_hz=40)["matches_const"], False)
    ck("derive_bad_window", derive_run(half_second_s=0.4)["matches_const"], False)

    rows = truth_table()
    ck("truth_table_all_ok", all(r["ok"] for r in rows), True)
    ck("truth_table_size", len(rows), 12)

    # 负数 stale 应视为 unknown no-op（防御）
    ck("negative_noop", frozen_step(-1, True, 30, 500) == (True, 30, "None"), True)

    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def source_check(upstream):
    result = {"upstream": upstream, "files": {}}
    for key, rel, expect in (("bus", BUS_REL, EXPECT_BUS_SHA),
                             ("ipc", IPC_REL, EXPECT_IPC_SHA)):
        path = os.path.join(upstream, rel.replace("/", os.sep))
        if not os.path.isfile(path):
            result["files"][key] = {"exists": False, "sha_match": False, "fragments": {}}
            continue
        sha = _sha(path)
        text = open(path, encoding="utf-8", errors="replace").read()
        frags = {name: (frag in text) for name, frag in FRAGMENTS.items()
                 if (key == "bus" and name.startswith("bus_")) or
                    (key == "ipc" and name.startswith("ipc_"))}
        result["files"][key] = {
            "exists": True, "sha": sha, "sha_match": sha == expect,
            "expect_sha": expect, "fragments": frags,
            "fragments_all_ok": all(frags.values()),
        }
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--upstream", default=DEFAULT_UPSTREAM)
    ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    src = source_check(args.upstream)
    d = derive_run()
    rows = truth_table()
    bus_ok = src["files"]["bus"]["sha_match"] and src["files"]["bus"]["fragments_all_ok"]
    ipc_ok = src["files"]["ipc"]["sha_match"] and src["files"]["ipc"]["fragments_all_ok"]
    ok = (bus_ok and ipc_ok and d["matches_const"] and d["is_integer"]
          and all(r["ok"] for r in rows))
    facts = {
        "provenance": "F02_IMU_FROZEN_WARN_PREPARATORY_JUDGE",
        "kind": "PREPARATORY_JUDGE_NOT_IMPLEMENTED",
        "source": src,
        "derived": d,
        "truth_table": rows,
        "n_truth_rows": len(rows),
        "n_truth_ok": sum(1 for r in rows if r["ok"]),
        "safety": {
            "firmware_changed": False,
            "flashed": False,
            "intent_sent": False,
            "sound_emitted": False,
            "motor_write": False,
            "upstream_only_logs_no_sound": True,
        },
        "honesty": ("Python replica of SPEC + source anchor, NOT the Rust binary. "
                    "Real frozen-IMU audible warning is UNVERIFIED (needs approval to "
                    "change firmware + inject frozen samples). COLLECTED/REPLICA_OK != PASS."),
        "verdict": "IMU_FROZEN_PREP_OK" if ok else "IMU_FROZEN_PREP_UNVERIFIED",
    }
    text = json.dumps(facts, ensure_ascii=False, indent=2, sort_keys=True)
    if args.out:
        p = __import__("pathlib").Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print("[evidence] %s" % p)
    print(text[:2600])
    return 0 if ok else 4


if __name__ == "__main__":
    raise SystemExit(main())
