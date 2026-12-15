#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四份 2026-12-15 一手证据口径一致性判据（纯离线，零板写）。

覆盖 SSOT `docs/active/microduck-init卡住与tilt88一手根因订正链-2026-12-15.md` §五
列出的四份证据：
  1. tilt88-semantics-source-resolution-20261215.json
  2. robot-init-ramp-openloop-source-20261215.json
  3. init-stall-localization-20261215.json
  4. init-stall-fanhao-literature-20261215.json

与既有元审计错开维度：
  - evidence-integrity：查任意 JSON 内部 verdict/checks 自洽
  - registry-entry-contract：查台账 entry 可达与 selftest flag
  - 本判据：查这四份证据之间以及它们与 SSOT 的「关键口径」是否漂移。

硬判据（7 条）：
  C1 四文件存在、kind/date 正确、board_actions=ZERO、ship_verdict=NOT_SHIPPABLE
  C2 tilt88：公式 acos(-z/||g||)、tilt=88 是真重力读数、mje 在 tilt 前短路
  C3 init：CLI 是 20ms 开环 interpolate_to、不读反馈、到点不校验物理到位
  C4 定位：mje 排除 id34 mouth、joints 路径为 result.native.joints[]、候选髋 pitch、精确关节 UNVERIFIED
  C5 fanhao：四条一手命中、软 P+承重已知现象、正确处置是平地放手+不加 P
  C6 SSOT §五四份索引齐全，且保留 UNVERIFIED / 零板操作 / NOT_SHIPPABLE 边界
  C7 四证据不含把 UNVERIFIED 升格为 PASS 的措辞（如 "自主站立 PASS"、"精确关节已确认"）

自检 --selftest：真判 PASS；6 组改坏证据/SSOT 负对照必须红。
"""
from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
EV_REL = Path(".workbuddy/evidence")
SSOT_REL = Path("docs/active/microduck-init卡住与tilt88一手根因订正链-2026-12-15.md")

FILES = {
    "tilt88": ("tilt88-semantics-source-resolution-20261215.json",
               "tilt88_semantics_source_resolution"),
    "openloop": ("robot-init-ramp-openloop-source-20261215.json",
                 "robot_init_ramp_openloop_source_resolution"),
    "localization": ("init-stall-localization-20261215.json",
                     "init_mje_1657_stall_localization"),
    "fanhao": ("init-stall-fanhao-literature-20261215.json",
               "init_stall_fanhao_literature_confirmation"),
}
VERDICT_OK = "FOUR_EVIDENCE_CONSISTENCY_OK"
VERDICT_FAIL = "FOUR_EVIDENCE_CONSISTENCY_RED"


def _blob(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _all(blob: str, needles) -> bool:
    return all(n in blob for n in needles)


def evaluate(base: Path = ROOT):
    ev = base / EV_REL
    ssot_path = base / SSOT_REL
    data = {}
    checks = []

    def ck(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL",
                       "detail": str(detail)[:240]})

    for key, (fn, kind) in FILES.items():
        p = ev / fn
        try:
            data[key] = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            data[key] = None
            ck("C1_file_" + key, False, "%s: %s" % (fn, e))
            continue
        d = data[key]
        ok = (d.get("kind") == kind and d.get("date") == "2026-12-15"
              and str(d.get("ship_verdict", "")) == "NOT_SHIPPABLE"
              and "ZERO" in str(d.get("board_actions", "")))
        ck("C1_file_" + key, ok, fn)

    # 四份都成功解析后才做跨文件口径判定，避免 None 再触发异常掩盖真因。
    if all(data.values()):
        b_tilt = _blob(data["tilt88"])
        ck("C2_tilt88_semantics", _all(b_tilt, [
            "acos(-z/||g||)", "tilt=88deg is a REAL gravity reading",
            "mje<=5 -> tilt<=10", "在 tilt 分支之前短路",
            "tilt 是真实 gravity 导出的姿态角",
        ]))

        b_open = _blob(data["openloop"])
        ck("C3_init_openloop", _all(b_open, [
            "io.interpolate_to(deployment::home(), duration, 20ms)",
            "开环", "不读反馈位置", "到点即停手,不校验物理到位",
            "homed=true仅计时完成标志",
        ]))

        b_loc = _blob(data["localization"])
        ck("C4_stall_localization", _all(b_loc, [
            "MOUTH_INDEX(=9 -> dynamixel id34 mouth)",
            "result.native.joints[]",
            "16.574222253017037",
            "右髋pitch(需走16.66°)", "左髋pitch(需走15.95°)",
            "精确关节UNVERIFIED", "已订正上述两处",
        ]))

        b_fan = _blob(data["fanhao"])
        direct = data["fanhao"].get("direct_hits", [])
        ck("C5_fanhao_crosscheck", _all(b_fan, [
            "站HOME膝盖被压弯", "HOME被拒", "髋横滚往外劈", "增益别一下加太多",
            "已知普遍现象", "软增益+关节承重+站法不同",
            "放平地手拿开让它自己站稳再enable", "不要靠加P解决",
        ]) and isinstance(direct, list) and len(direct) == 4,
           "direct_hits=%d" % (len(direct) if isinstance(direct, list) else -1))

        try:
            ssot = ssot_path.read_text(encoding="utf-8")
        except Exception as e:
            ssot = ""
            ck("C6_ssot_index", False, str(e))
        else:
            ck("C6_ssot_index", _all(ssot, [fn for fn, _ in FILES.values()] + [
                "## 五、四份证据索引与一手边界", "UNVERIFIED",
                "全程零板操作", "ship_verdict = NOT_SHIPPABLE",
                "result.native.joints[]",
            ]))

        b_all = " ".join(_blob(list(data.values())))
        bad_claims = [s for s in (
            "自主站立 PASS", "STAND_PASS 已取得", "精确关节已确认",
            "ship_verdict=PASS", "board_actions=WRITE",
        ) if s in b_all]
        ck("C7_no_unverified_upgrade", not bad_claims, bad_claims)
    else:
        # 缺失解析时其余硬判据直接红，避免“跳过=假绿”。
        for name in ("C2_tilt88_semantics", "C3_init_openloop",
                     "C4_stall_localization", "C5_fanhao_crosscheck",
                     "C6_ssot_index", "C7_no_unverified_upgrade"):
            if not any(c["name"] == name for c in checks):
                ck(name, False, "prerequisite_parse_failed")

    ok = all(c["status"] == "PASS" for c in checks)
    passed = sum(1 for c in checks if c["status"] == "PASS")
    return {
        "verdict": VERDICT_OK if ok else VERDICT_FAIL,
        "tool": "four-evidence-consistency",
        "passed": passed,
        "total": len(checks),
        "all_pass": ok,
        "info": {
            "ssot": str(SSOT_REL),
            "evidence": [fn for fn, _ in FILES.values()],
            "files_parsed": sum(1 for v in data.values() if v is not None),
        },
        "checks": checks,
        "honesty": "只查四份证据与 SSOT 的关键口径一致性，不重做源码/文献采集，不证明真机结论；"
                   "精确卡关节与自主站立仍 UNVERIFIED；全程零板写，ship_verdict=NOT_SHIPPABLE。",
    }


def _sandbox(td: Path) -> Path:
    root = Path(td)
    ev = root / EV_REL
    doc = root / SSOT_REL.parent
    ev.mkdir(parents=True, exist_ok=True)
    doc.mkdir(parents=True, exist_ok=True)
    for fn, _ in FILES.values():
        shutil.copy2(ROOT / EV_REL / fn, ev / fn)
    shutil.copy2(ROOT / SSOT_REL, root / SSOT_REL)
    return root


def _mutate(root: Path, which: str) -> None:
    ev = root / EV_REL
    if which == "tilt_formula":
        p = ev / FILES["tilt88"][0]
        s = p.read_text(encoding="utf-8").replace("acos(-z/||g||)", "acos(z/||g||)")
        p.write_text(s, encoding="utf-8")
    elif which == "openloop":
        p = ev / FILES["openloop"][0]
        s = p.read_text(encoding="utf-8").replace("不读反馈位置", "读取闭环反馈位置")
        p.write_text(s, encoding="utf-8")
    elif which == "joints_path":
        p = ev / FILES["localization"][0]
        s = p.read_text(encoding="utf-8").replace("result.native.joints[]", "robot.joints")
        p.write_text(s, encoding="utf-8")
    elif which == "fanhao_insight":
        p = ev / FILES["fanhao"][0]
        s = p.read_text(encoding="utf-8").replace("已知普遍现象", "已证实我们板坏了")
        p.write_text(s, encoding="utf-8")
    elif which == "ssot_index":
        p = root / SSOT_REL
        s = p.read_text(encoding="utf-8").replace(FILES["fanhao"][0], "missing-evidence.json")
        p.write_text(s, encoding="utf-8")
    elif which == "ship_verdict":
        p = ev / FILES["localization"][0]
        s = p.read_text(encoding="utf-8").replace(
            '"ship_verdict": "NOT_SHIPPABLE"', '"ship_verdict": "PASS"')
        p.write_text(s, encoding="utf-8")
    else:
        raise ValueError(which)


def selftest() -> int:
    results = []
    real = evaluate()
    results.append(("real_pass", real["verdict"] == VERDICT_OK and real["passed"] == real["total"]))
    negs = ("tilt_formula", "openloop", "joints_path",
            "fanhao_insight", "ssot_index", "ship_verdict")
    with tempfile.TemporaryDirectory() as td:
        base = _sandbox(Path(td))
        results.append(("sandbox_pass", evaluate(base)["verdict"] == VERDICT_OK))
        for which in negs:
            _mutate(base, which)
            red = evaluate(base)["verdict"] == VERDICT_FAIL
            results.append(("neg_" + which + "_red", red))
            # 每组负对照后整份重拷原件，避免字符串替换不可逆造成组间污染。
            shutil.copy2(ROOT / EV_REL / FILES["localization"][0], base / EV_REL / FILES["localization"][0])
            shutil.copy2(ROOT / EV_REL / FILES["tilt88"][0], base / EV_REL / FILES["tilt88"][0])
            shutil.copy2(ROOT / EV_REL / FILES["openloop"][0], base / EV_REL / FILES["openloop"][0])
            shutil.copy2(ROOT / EV_REL / FILES["fanhao"][0], base / EV_REL / FILES["fanhao"][0])
            shutil.copy2(ROOT / SSOT_REL, base / SSOT_REL)
    total = len(results)
    good = sum(1 for _, ok in results if ok)
    for name, ok in results:
        print("[%s] %s" % ("OK " if ok else "BAD", name))
    print("SELFTEST %d/%d %s" % (good, total,
          "ALL_NEGATIVE_CONTROLS_RED" if good == total else "FAIL"))
    return 0 if good == total else 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    r = evaluate()
    if a.out:
        Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("VERDICT=%s PASS=%d/%d" % (r["verdict"], r["passed"], r["total"]))
    return 0 if r["verdict"] == VERDICT_OK else 2


if __name__ == "__main__":
    raise SystemExit(main())
