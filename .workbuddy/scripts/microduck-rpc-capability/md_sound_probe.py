#!/usr/bin/env python3
"""写类发声/表情探测主控：判定 + 证据落盘 + 离线 selftest。

用法：
  PY md_sound_probe.py --run PATH     # 判定已有 board facts（runner 落盘后）
  PY md_sound_probe.py --judge-file F # 离线判定
  PY md_sound_probe.py --selftest      # 负对照 + CLI 真跑
"""
import argparse
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def judge(facts):
    calls = facts.get("calls") or []
    if not calls:
        return {"verdict": "UNVERIFIED_EMPTY", "reason": "no calls"}
    accepts = [c for c in calls if c.get("expect") == "ACCEPT"]
    rejects = [c for c in calls if c.get("expect") == "REJECT"]
    accept_ok = all(c.get("match") for c in accepts) if accepts else False
    reject_ok = all(c.get("match") for c in rejects) if rejects else False
    detail = {c.get("label"): {"status": c.get("status"), "code": c.get("code"),
                               "accepted": (c.get("result") or {}).get("accepted")
                               if isinstance(c.get("result"), dict) else None,
                               "match": c.get("match")} for c in calls}
    if accept_ok and reject_ok:
        verdict = "SOUND_MOUTH_PROBE_PASS"
    elif reject_ok and not accept_ok:
        verdict = "WRITE_PATH_REJECTED"
    elif accept_ok and not reject_ok:
        verdict = "NEGATIVE_CONTROL_FAIL"
    else:
        verdict = "INCONCLUSIVE"
    return {"verdict": verdict, "detail": detail,
            "accept_count": len(accepts), "reject_count": len(rejects),
            "source_note": "合法写须 accepted!=false，负对照须 RPC_ERROR 或 accepted=false；两者都过才算 PASS"}


def baseline_facts():
    def r(label, status, accepted=None, code=None, expect="ACCEPT"):
        c = {"label": label, "expect": expect, "status": status,
             "result": {"accepted": accepted} if accepted is not None else {}, "match": None}
        if code is not None:
            c["code"] = code
        return c
    calls = [
        r("sound_greet_ok", "OK", accepted=True),
        r("sound_chirp_ok", "OK", accepted=True),
        r("mouth_half_ok", "OK", accepted=True),
        r("sound_bogus_tag", "RPC_ERROR", code=-32602, expect="REJECT"),
        r("sound_extra_field", "RPC_ERROR", code=-32602, expect="REJECT"),
        r("mouth_bad_type", "RPC_ERROR", code=-32602, expect="REJECT"),
    ]
    # 计算 match 与板侧脚本同口径
    for c in calls:
        st, acc, exp = c["status"], (c.get("result") or {}).get("accepted"), c["expect"]
        c["match"] = ((st == "RPC_ERROR") or (acc is False)) if exp == "REJECT" \
            else ((st == "OK") and (acc is not False))
    return {"calls": calls}


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %r (want %r)" % (name, got, want)))

    ck("baseline_pass", judge(baseline_facts())["verdict"], "SOUND_MOUTH_PROBE_PASS")

    # 负对照1：合法调用被拒 → WRITE_PATH_REJECTED
    b1 = copy.deepcopy(baseline_facts())
    b1["calls"][0]["match"] = False
    ck("accept_broken", judge(b1)["verdict"], "WRITE_PATH_REJECTED")

    # 负对照2：负对照没被拒 → NEGATIVE_CONTROL_FAIL
    b2 = copy.deepcopy(baseline_facts())
    b2["calls"][3]["match"] = False
    ck("neg_control_broken", judge(b2)["verdict"], "NEGATIVE_CONTROL_FAIL")

    # 负对照3：accepted=false 的合法调用不能算 PASS
    b3 = copy.deepcopy(baseline_facts())
    b3["calls"][0]["result"] = {"accepted": False}
    b3["calls"][0]["match"] = False
    ck("accepted_false_rejected", judge(b3)["verdict"], "WRITE_PATH_REJECTED")

    ck("empty_unverified", judge({"calls": []})["verdict"], "UNVERIFIED_EMPTY")

    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "f.json"
        f.write_text(json.dumps(baseline_facts()), encoding="utf-8")
        p = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                            "--judge-file", str(f)], capture_output=True, text=True, timeout=30)
        ck("cli_judge", p.returncode == 0 and "SOUND_MOUTH_PROBE_PASS" in p.stdout, True)

    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run")
    ap.add_argument("--judge-file")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    src = args.run or args.judge_file
    if not src:
        print("MISSING_INPUT", file=sys.stderr)
        return 2
    facts = json.loads(Path(src).read_text(encoding="utf-8"))
    judged = judge(facts)
    print(json.dumps(judged, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
