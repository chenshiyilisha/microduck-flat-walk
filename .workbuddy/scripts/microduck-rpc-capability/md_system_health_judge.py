#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判定器：系统健康 = 无 failed 单元 + 关键服务全 active + 总线连续采样 fresh。

不把 journal 里的偶发 `consecutive=1` 单帧抖动当退化；只有连续采样出现
stale/feedback_fresh=false/consecutive_missing>0 才红。
含 selftest 负对照（改坏 failed 单元/改坏采样/改坏重启结果必须红）。
"""
import argparse
import copy
import json
import os
import shutil
import tempfile

KEY_UNITS = ("robotd", "padd", "gamesir-xboxd", "btd", "configd", "mediad", "md-wifi-qr")
FILES = {
    "health": "system-health-post.json",
    "bus": "bus-stability-probe.json",
    "gamesir": "gamesir-restart.json",
}


def load(d, key):
    p = os.path.join(d, FILES[key])
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def check_all(d):
    ck = []
    add = lambda n, ok: ck.append((n, bool(ok)))
    h = load(d, "health")
    b = load(d, "bus")
    g = load(d, "gamesir")

    add("health_present", isinstance(h, dict))
    add("no_failed_units", isinstance(h, dict) and h.get("failed_services") == [])
    if isinstance(h, dict):
        units = h.get("units") or {}
        for u in KEY_UNITS:
            one = units.get(u) or {}
            add("unit_" + u.replace("-", "_") + "_active",
                "ActiveState=active" in (one.get("out") or ""))
    else:
        for u in KEY_UNITS:
            add("unit_" + u.replace("-", "_") + "_active", False)

    add("bus_present", isinstance(b, dict))
    samples = (b.get("samples") if isinstance(b, dict) else None) or []
    add("bus_8_samples", len(samples) == 8)
    add("bus_all_fresh", bool(samples) and all(
        s.get("all_joints_fresh") is True and s.get("native_all_joints_fresh") is True
        and s.get("stale_joint_ids") == [] and s.get("partial_samples_total") == 0
        and all(j.get("feedback_fresh") is True and (j.get("consecutive_missing") or 0) == 0
                for j in s.get("joints", []))
        for s in samples))

    add("gamesir_present", isinstance(g, dict))
    add("gamesir_restart_ok", isinstance(g, dict) and g.get("result") == "RESTART_OK")
    ok = all(v for _, v in ck)
    return {"verdict": "SYSTEM_HEALTH_PASS" if ok else "SYSTEM_HEALTH_FAIL",
            "checks": [n for n, _ in ck], "failed": [n for n, v in ck if not v],
            "total": len(ck)}


def selftest():
    base = {
        "health": {"failed_services": [], "units": {
            u: {"out": "ActiveState=active\nSubState=running\n"} for u in KEY_UNITS}},
        "bus": {"samples": [{
            "all_joints_fresh": True, "native_all_joints_fresh": True,
            "stale_joint_ids": [], "partial_samples_total": 0,
            "joints": [{"id": 20, "feedback_fresh": True, "consecutive_missing": 0}]
        } for _ in range(8)]},
        "gamesir": {"result": "RESTART_OK"},
    }
    tmp = tempfile.mkdtemp(prefix="md_syshealth_")
    try:
        def write(d):
            for k, v in d.items():
                with open(os.path.join(tmp, FILES[k]), "w", encoding="utf-8") as f:
                    json.dump(v, f)
        write(base)
        good = check_all(tmp)
        muts = []
        for name, mutate in (
            ("failed_unit", lambda d: d["health"].__setitem__("failed_services", ["padd.service"])),
            ("unit_down", lambda d: d["health"]["units"]["robotd"].__setitem__("out", "ActiveState=failed\n")),
            ("bus_stale", lambda d: d["bus"]["samples"][3].__setitem__("stale_joint_ids", [20])),
            ("bus_missing", lambda d: d["bus"]["samples"][5]["joints"][0].__setitem__("feedback_fresh", False)),
            ("gamesir_bad", lambda d: d["gamesir"].__setitem__("result", "RESTART_NEEDS_REVIEW")),
        ):
            d = copy.deepcopy(base)
            mutate(d)
            write(d)
            muts.append((name, check_all(tmp)["verdict"] == "SYSTEM_HEALTH_FAIL"))
        ok = good["verdict"] == "SYSTEM_HEALTH_PASS" and all(v for _, v in muts)
        print(json.dumps({"selftest": ok, "base": good["verdict"],
                          "negative_controls": muts, "total_checks": good["total"]}))
        return 0 if ok else 2
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--run", help="证据目录")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.run:
        print(json.dumps({"verdict": "NO_EVIDENCE"}))
        return 2
    r = check_all(a.run)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r["verdict"] == "SYSTEM_HEALTH_PASS" else 3


if __name__ == "__main__":
    raise SystemExit(main())
