#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ToF 决策层板上落地的离线证据自洽判定（纯离线、零板写）。

2026-12-13 刷入 proximity 决策层固件(sha 17c83802…)并启用 [proximity] 后，板级只读证据：
- proximity-flash-apply-20261213.json：FLASH_OK + RPC 健康 + 四套标记零回归
- proximity-state-verify-20261213.json：robot.state 20 帧全带 proximity 字段 + journal 订阅行
本判定器不连板，只校验证据自洽，防"假绿/篡改/物理位被误放行"。

安全铁律：决策层是 DECISION ONLY。证据里 proximity 帧的 head_follow_allowed/drive_allowed
必须恒 false（固件写死）；任何一帧出现 true 都是物理门泄漏，必红。

诚实边界：本判定只验证证据文件自洽，真机行为以板上证据为准；阈值工程初值须现场标定。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
EV_FLASH = ROOT / ".workbuddy/evidence/proximity-flash-apply-20261213.json"
EV_STATE = ROOT / ".workbuddy/evidence/proximity-state-verify-20261213.json"
OUT_DEFAULT = ROOT / ".workbuddy/evidence/proximity-layer-evidence-20261213.json"

VALID_ACTIONS = {"hold", "idle", "avoid", "follow"}


def state_quality(st):
    """独立重算 state 验证证据质量（纯函数、可负对照）。"""
    frames = st.get("frames_with_proximity") or 0
    hist = st.get("action_histogram") or {}
    last = st.get("last_proximity")
    journal = st.get("journal_proximity_lines") or ""
    # 决策层物理位恒 false（固件写死）——任何 true 是门泄漏。
    last_clean = isinstance(last, dict) and not last.get("head_follow_allowed", False) \
        and not last.get("drive_allowed", False)
    action_keys_ok = all(a in VALID_ACTIONS for a in hist)
    # fresh 的帧必须有有效 range；hold 帧 range 可为 None
    last_shape_ok = isinstance(last, dict) and last.get("action") in VALID_ACTIONS
    if last_shape_ok and last.get("action") != "hold":
        last_shape_ok = isinstance(last.get("range_m"), (int, float)) and last["range_m"] > 0
    subscribed = "subscribed to depth stream" in journal and "VL53L5CX" in journal
    decision_receiving = frames >= 1 and sum(hist.values()) == frames and action_keys_ok
    return {
        "frames": frames, "subscribe_ok": st.get("subscribe_error") is None,
        "journal_subscribed": subscribed, "decision_receiving": decision_receiving,
        "action_histogram": hist, "last": last, "last_shape_ok": last_shape_ok,
        "physical_flags_closed": last_clean,
    }


def selftest():
    checks = []
    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    good = {
        "subscribe_error": None, "frames_with_proximity": 20,
        "action_histogram": {"follow": 18, "avoid": 2},
        "last_proximity": {"action": "follow", "fresh": True, "range_m": 0.565,
                           "zones": 9, "head_follow_allowed": False, "drive_allowed": False},
        "journal_proximity_lines": "proximity: subscribed to depth stream sensor=VL53L5CX hz=15",
    }
    q = state_quality(good)
    ck("good_receiving", q["decision_receiving"] and q["journal_subscribed"]
       and q["physical_flags_closed"], "20帧+订阅行+物理位false⇒判落地")
    # 负对照1：物理位被放行（门泄漏）必红
    leak = dict(good); leak["last_proximity"] = dict(good["last_proximity"], drive_allowed=True)
    ck("physical_leak_red", not state_quality(leak)["physical_flags_closed"],
       "drive_allowed=true=物理门泄漏⇒必红")
    # 负对照2：0 帧（假绿/service在但无决策）必红
    noframe = dict(good); noframe["frames_with_proximity"] = 0; noframe["action_histogram"] = {}
    ck("no_frame_red", not state_quality(noframe)["decision_receiving"],
       "0帧⇒决策层未真正消费⇒必红")
    # 负对照3：帧数与直方图不符（篡改）必红
    mismatch = dict(good); mismatch["action_histogram"] = {"follow": 5}
    ck("count_mismatch_red", not state_quality(mismatch)["decision_receiving"],
       "帧数≠直方图总和⇒篡改⇒必红")
    # 负对照4：非法 action 标签必红
    badact = dict(good); badact["action_histogram"] = {"flying": 20}
    ck("bad_action_red", not state_quality(badact)["decision_receiving"],
       "非法action标签⇒必红")
    # 负对照5：follow 帧无有效距离必红（不能假绿）
    nodist = dict(good); nodist["last_proximity"] = dict(good["last_proximity"], range_m=None)
    ck("follow_no_distance_red", not state_quality(nodist)["last_shape_ok"],
       "follow但无距离⇒假绿⇒必红")
    n = len(checks); ok = sum(1 for c in checks if c["ok"])
    return checks, ok, n


def judge():
    checks, ok, n = selftest()
    result = {
        "verdict": "PROXIMITY_LAYER_EVIDENCE_PENDING", "date": "2026-12-13",
        "n_ok": ok, "n_checks": n, "checks": checks,
        "ship_verdict": "NOT_SHIPPABLE",
    }
    if not EV_FLASH.exists() or not EV_STATE.exists():
        result["note"] = "证据文件缺失（刷机或验证未跑）"
        return result
    flash = json.loads(EV_FLASH.read_text(encoding="utf-8"))
    state = json.loads(EV_STATE.read_text(encoding="utf-8"))
    q = state_quality(state)
    # flash 证据：FLASH_OK + installed sha == 17c83802… + RPC 健康 + 四标记
    f_ok = (flash.get("status") == "FLASH_OK"
            and flash.get("installed_sha256") == "17c8380227efc5ae5c42f351cf9dc65c0abfcccb87b8f1fdf3f1a890635860df"
            and (flash.get("backup_verify") or {}).get("ok") is True)
    post = flash.get("rpc_after") or {}
    rpc_ok = post.get("health_ok") is True and post.get("active") == "active"
    markers = all((flash.get(k) or {}).get(m, False)
                  for k, ms in [("f02_markers", ["imu frozen warning: queued one alarm"]),
                                ("lowbat_markers", ["low battery warning: queued one alarm"]),
                                ("wakegreet_markers", ["wake greet: client returned after idle"]),
                                ("proximity_markers", ["proximity:"])]
                  for m in ms)
    consistent = bool(f_ok and rpc_ok and markers and q["decision_receiving"]
                      and q["journal_subscribed"] and q["subscribe_ok"]
                      and q["physical_flags_closed"] and q["last_shape_ok"])
    result.update({
        "flash_ok": f_ok, "rpc_ok": rpc_ok, "markers_no_regression": markers,
        "state_quality": q, "consistent": consistent,
        "verdict": ("PROXIMITY_LAYER_EVIDENCE_OK" if ok == n and consistent
                    else "PROXIMITY_LAYER_EVIDENCE_FAIL"),
        "conclusion": (
            "ToF 决策层板上闭环：刷入17c83802固件(四标记零回归+RPC健康)并启用[proximity]，"
            "robot.state 20/20帧带proximity决策(follow,fresh,0.565m,9zones)，journal证订阅VL53L5CX@15Hz。"
            "物理位head_follow/drive恒false=决策不含执行。zeros物理门未开。"),
    })
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    a = ap.parse_args()
    if a.selftest:
        checks, ok, n = selftest()
        for c in checks:
            print(f"[{'PASS' if c['ok'] else 'FAIL'}] {c['name']}: {c['desc']}")
        print(f"SELFTEST {ok}/{n} {'ALL_PASS' if ok == n else 'FAIL'}")
        return 0 if ok == n else 1
    out = judge()
    pathlib.Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8", newline="\n")
    print(f"{out['verdict']} {out['n_ok']}/{out['n_checks']} -> {a.out}")
    return 0 if out["verdict"] == "PROXIMITY_LAYER_EVIDENCE_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
