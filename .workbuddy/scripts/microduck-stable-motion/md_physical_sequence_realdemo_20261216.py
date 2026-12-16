#!/usr/bin/env python3
"""真实无板 demo：从归档证据抽取三项 verdict/时间戳/电压/指纹，喂给三项顺序判据（2026-12-16）。

与既有 demo 的区别
------------------
`.workbuddy/evidence/physical-sequence-20261216/demo-*.json` 是 `_synth()` 造的
**合成**证据（SYNTHETIC_DEMO_NO_BOARD），时间戳是未来日期、verdict 是理想值。
本工具不造数据：每项字段都从**真实归档文件**读取，并记录来源 provenance：

  - rezero verdict  <- evidence/rezero-offset-math-20261209.json      （真 OFFSET_MATH_CONSISTENT）
  - rezero at       <- 该文件 report_path 里的 20261202-190255        （真 0x0B 应用时刻）
  - zero_fingerprint<- evidence/rezero-.../*.toml.pre-rezero 的 joint20 zero_raw（真 2281=样机指纹）
  - walk verdict    <- evidence/upright-walk-fresh-20261213.json     （真 NOT_UPRIGHT_WALK）
  - walk at         <- 该 ndjson 文件名里的 20261213                   （真录帧日）
  - lowbat verdict  <- evidence/lowbat-real-emit-20261213.json       （真 ...FULL_LOOP_UNVERIFIED）
  - lowbat at       <- 该文件 collected_at_utc                        （真 UTC 时刻）
  - voltage_v       <- docs/active/...状态卡-板不可达-2026-12-15.md §0c 的 8.01 V（真板读数）

诚实结论（恒定，取决于真实证据）
--------------------------------
真实归档里 walk 从未达 UPRIGHT_WALK_OK、lowbat 从未达 LOW_BAT_TRIGGER_OK，
所以三项顺序判据**必然**给 PHYSICAL_SEQUENCE_VIOLATION（S1 verdict FAIL）。
这不是判据坏了，而是真实世界三项物理动作从未在板上做完——正是不能假绿的地方。
输入标 input_source=REAL_ARCHIVED_EVIDENCE_NO_BOARD：无板、只读归档、不冒充现场已做。

用法
----
  python md_physical_sequence_realdemo_20261216.py --selftest
  python md_physical_sequence_realdemo_20261216.py --build [--out FIELD.json] [--json]
  python md_physical_sequence_realdemo_20261216.py --run [--out RESULT.json] [--json]
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EV = ROOT / ".workbuddy" / "evidence"
DOCS = ROOT / "docs" / "active"
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import md_physical_sequence_judge as seq  # noqa: E402

REZERO = "rezero-offset-math-20261209.json"
WALK = "upright-walk-fresh-20261213.json"
LOWBAT = "lowbat-real-emit-20261213.json"
PRE_TOML = ("rezero-20261202-190255/"
            "hd1910-calibration.toml.pre-rezero-20261202-190126")
STATE_CARD = "microduck-三项物理现场执行状态卡-板不可达-2026-12-15.md"


def _j(rel):
    return json.loads((EV / rel).read_text(encoding="utf-8"))


def _str_in(txt, pat):
    m = re.search(pat, txt)
    return m.group(1) if m else None


def build():
    """从真实归档文件组装 field 输入；每项带 provenance，绝不硬编码 verdict。"""
    rz = _j(REZERO)
    wk = _j(WALK)
    lb = _j(LOWBAT)

    # rezero at：报告自身 report_path 内的 20261202-190255
    rp = rz.get("report_path", "")
    stamp = _str_in(rp, r"rezero-(\d{8}-\d{6})")
    rezero_at = None
    if stamp:
        d, t = stamp.split("-")
        rezero_at = "%s-%s-%sT%s:%s:%s" % (d[:4], d[4:6], d[6:8],
                                           t[:2], t[2:4], t[4:6])

    # zero_fingerprint：pre-rezero TOML 里 joint20 的真实 zero_raw
    pre = (EV / PRE_TOML).read_text(encoding="utf-8", errors="replace")
    j20 = _str_in(pre, r'"name"\s*=\s*"left_hip_yaw"[^\n]*?"zero_raw"\s*=\s*(\d+)')
    fp = j20  # 2281 = 样机指纹（judge 的 SAMPLE_FPS 会命中 -> S3a FAIL，诚实）

    # walk at：ndjson 文件名里的 20261213
    wk_path = ""
    if wk.get("segments"):
        wk_path = wk["segments"][0].get("path", "")
    wd = _str_in(wk_path.replace("\\", "/"), r"walk-fresh-(\d{8})")
    walk_at = "%s-%s-%sT12:00:00" % (wd[:4], wd[4:6], wd[6:8]) if wd else None

    # lowbat at：真实 collected_at_utc；自然放电属静止态，mode=independent
    lowbat_at = lb.get("collected_at_utc")
    lowbat_mode = "independent"

    # voltage：状态卡 §0c 的真板读数 8.01 V
    card = (DOCS / STATE_CARD).read_text(encoding="utf-8", errors="replace")
    volts = _str_in(card, r"电池 \*\*([\d.]+) V")

    payload = {
        "rezero": {
            "verdict": rz.get("verdict"),
            "persist_pass": None,   # 归档未记录 -> 不猜
            "at": rezero_at,
            "zero_fingerprint": fp,
        },
        "walk": {"verdict": wk.get("verdict"), "at": walk_at},
        "lowbat": {
            "verdict": lb.get("verdict"),
            "at": lowbat_at,
            "mode": lowbat_mode,
        },
        "precondition": {
            "voltage_v": float(volts) if volts else None,
            "homed_before_rezero": None,  # 归档在线探针 homed=false，但非同刻，不填
        },
        "_provenance": {
            "rezero.verdict": "%s:verdict" % REZERO,
            "rezero.at": "%s:report_path:rezero-YYYYMMDD-HHMMSS" % REZERO,
            "rezero.zero_fingerprint": "%s:joint20.left_hip_yaw.zero_raw" % PRE_TOML,
            "walk.verdict": "%s:verdict" % WALK,
            "walk.at": "%s:segments[0].path:walk-fresh-YYYYMMDD" % WALK,
            "lowbat.verdict": "%s:verdict" % LOWBAT,
            "lowbat.at": "%s:collected_at_utc" % LOWBAT,
            "lowbat.mode": "natural-discharge-static-observation (independent)",
            "precondition.voltage_v": "%s §0c 板 health 读数" % STATE_CARD,
            "input_source": "REAL_ARCHIVED_EVIDENCE_NO_BOARD",
        },
    }
    return payload


def run():
    payload = build()
    r = seq.judge(payload)
    r["input_source"] = "REAL_ARCHIVED_EVIDENCE_NO_BOARD"
    r["demo_note"] = ("真实归档证据无板回放：rezero=OFFSET_MATH_CONSISTENT、"
                      "walk=NOT_UPRIGHT_WALK、lowbat=...FULL_LOOP_UNVERIFIED，"
                      "三项从未在板上做完，判据拒绝假绿。此证据只验证判据对真实数据的诚实反应。")
    r["field_input"] = payload
    return r


def selftest():
    checks = []

    def add(name, cond):
        checks.append((name, bool(cond)))

    p = build()
    add("rezero_verdict_real", p["rezero"]["verdict"] == "OFFSET_MATH_CONSISTENT")
    add("rezero_at_real", p["rezero"]["at"] == "2026-12-02T19:02:55")
    add("fingerprint_is_sample_2281", p["rezero"]["zero_fingerprint"] == "2281")
    add("walk_verdict_real_not_ok", p["walk"]["verdict"] == "NOT_UPRIGHT_WALK")
    add("walk_at_real", (p["walk"]["at"] or "").startswith("2026-12-13"))
    add("lowbat_verdict_real_not_ok", "UNVERIFIED" in (p["lowbat"]["verdict"] or ""))
    add("lowbat_at_real", p["lowbat"]["at"] == "2026-12-13T06:22:00+00:00")
    add("voltage_real_8_01", p["precondition"]["voltage_v"] == 8.01)
    add("provenance_marked", p["_provenance"]["input_source"] == "REAL_ARCHIVED_EVIDENCE_NO_BOARD")

    r = run()
    add("verdict_violation_honest", r["verdict"] == "PHYSICAL_SEQUENCE_VIOLATION")
    add("s1_walk_fail", any(c["name"] == "S1_walk_verdict" and c["status"] == "FAIL"
                            for c in r["checks"]))
    add("s1_lowbat_fail", any(c["name"] == "S1_lowbat_verdict" and c["status"] == "FAIL"
                              for c in r["checks"]))
    add("s3a_sample_fail", any(c["name"] == "S3a_zero_not_sample" and c["status"] == "FAIL"
                               for c in r["checks"]))
    add("claims_false", all(not r[k] for k in (
        "can_claim_rezero_done", "can_claim_stands", "can_claim_walks",
        "can_claim_sequence_shippable")))
    add("ship_not_shippable", r["ship_verdict"] == "NOT_SHIPPABLE")

    ok = sum(1 for _n, v in checks if v)
    for name, v in checks:
        print("  %-4s %s" % ("PASS" if v else "FAIL", name))
    print("SELFTEST %d/%d %s" % (ok, len(checks),
                                 "ALL_PASS" if ok == len(checks) else "FAILED"))
    return 0 if ok == len(checks) else 2


def main():
    ap = argparse.ArgumentParser(description="真实归档证据无板 demo 跑三项顺序判据")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--build", action="store_true", help="输出 field 输入 JSON")
    ap.add_argument("--run", action="store_true", help="跑判据并输出结果 JSON")
    ap.add_argument("--out", help="结果落盘路径")
    ap.add_argument("--json", action="store_true", help="stdout 打印完整 JSON")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.build:
        obj = build()
    elif a.run:
        obj = run()
    else:
        print("需 --selftest/--build/--run", file=sys.stderr)
        return 1
    text = json.dumps(obj, ensure_ascii=False, indent=2)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    if a.json or a.out:
        if a.json:
            print(text)
    else:
        if "verdict" in obj:
            print("VERDICT %s PASS %d FAIL %d UNVERIFIED %d" %
                  (obj["verdict"], obj["n_pass"], obj["n_fail"], obj["n_unverified"]))
        else:
            print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
