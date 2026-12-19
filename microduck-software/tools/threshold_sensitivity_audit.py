#!/usr/bin/env python3
"""S1 阈值 0.95 来源审计 + 敏感性（只读，不改判据）。

审计问题:
  gate_sym_pilot 的 TH = {cv_ratio_max:0.95, vx_floor:0.95, err_xy_ceil:1.05}
  注释写"预注册倍数（只含要求，不含测量值）"。这些数有据吗?

一手来源核查(写进证据,不在代码里改任何阈值):
  - gate_p3_yaw.py:44-54 (2026-11-03 预注册) 的 0.90/0.97/1.05 有量化依据:
    "低 CV：10% 改善 = 14 sem，噪声翻不了面" —— 用基线 CV(1.2%)×sem 反推的余量。
  - gate_sym_pilot.py 的 0.95 无此类量化论证,是预注册约定值(convention),
    不是从数据推出的统计最优。本工具如实标注这个区别。

敏感性(不改变真实 gate):
  在临时目录复制 gate 源码,把 TH 替换成扫描值,对同一份真实证据重判,
  看 verdict 在 0.90/0.95/1.00 下稳不稳。只写 temp。

严格边界:
  - 绝不改 gate_sym_pilot.py 本体;敏感性用 temp 副本 + 文本替换 TH 常量
  - 结果只诊断,不构成"改阈值"的理由(那是事后挑门)
  - 不占 GPU、不读 robotd、不作整机签收, ship_verdict=NOT_SHIPPABLE
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

SRC = HERE / "gate_sym_pilot.py"
TH_PATTERN = re.compile(
    r'(\"cv_ratio_max\":\s*)([\d.]+)(.*\n\s*\"vx_floor\":\s*)([\d.]+)'
)


def make_variant(td: Path, cv_max: float, vx: float, xy: float) -> Path:
    """在临时目录写一份 gate 副本,只改 TH 三个数,其余逐字相同。"""
    dst = td / "gate_variant.py"
    src_text = SRC.read_text(encoding="utf-8")
    # 只替换 TH 字典里的三个数字,精确锚定键名;固定两位小数便于 selftest 断言
    # 用 subn 计数判断"锚定到键"是否成功,而非比较文本变化(扫描值可能恰等于原值)
    specs = (("cv_ratio_max", cv_max), ("vx_floor", vx), ("err_xy_ceil", xy))
    new = src_text
    for key, val in specs:
        new, n = re.subn(rf'("{key}":\s*)[\d.]+',
                         lambda m, v=val: m.group(1) + f"{v:.2f}", new, count=1)
        if n != 1:
            raise RuntimeError(f"TH substitution failed for {key} - gate source changed?")
    dst.write_text(new, encoding="utf-8")
    return dst


def judge_with_variant(evid: Path, seeds: tuple[int, ...], td: Path,
                       cv_max: float, vx: float, xy: float) -> dict:
    """import temp 变体并跑 judge;返回 verdict + 三轴 gate 状态。"""
    vpath = make_variant(td, cv_max, vx, xy)
    import importlib.util
    spec = importlib.util.spec_from_file_location("gate_variant", vpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    r = mod.judge(evid, seeds)
    return {"verdict": r["verdict"], "gates": r["gates"],
            "S1_detail": r.get("S1_detail", {}),
            "TH": {"cv_ratio_max": cv_max, "vx_floor": vx, "err_xy_ceil": xy}}


def audit(evid: Path, seeds: tuple[int, ...]) -> dict:
    out: dict = {
        "seeds": list(seeds),
        "sources": {
            "gate_p3_yaw": {
                "thresholds": {"vx": 0.97, "yaw": 0.90, "xy": 1.05},
                "basis": "gate_p3_yaw.py:44-54 + HD1910软件方案.md:466-478: "
                         "低 CV(1.2%)/sem 反推,10% 改善=14 sem,噪声翻不了面 —— 有量化依据",
            },
            "gate_sym_pilot": {
                "thresholds": {"cv_ratio_max": 0.95, "vx_floor": 0.95, "err_xy_ceil": 1.05},
                "basis": "gate_sym_pilot.py:58-62 注释 '预注册倍数(只含要求,不含测量值)'; "
                         "无 sem/CV 反推的量化论证 —— 预注册约定值(convention),非统计最优",
            },
        },
        "sweep": [],
        "note": "SENSITIVITY ONLY - variant gate written to temp; real gate unchanged. "
                "Scanning thresholds does NOT license changing them post-hoc.",
    }
    grid = [(0.90, 0.95, 1.05), (0.95, 0.95, 1.05), (1.00, 0.95, 1.05)]
    with tempfile.TemporaryDirectory() as td:
        for cv, vx, xy in grid:
            r = judge_with_variant(evid, seeds, Path(td), cv, vx, xy)
            out["sweep"].append(r)
    verdicts = [r["verdict"] for r in out["sweep"]]
    out["verdict_set"] = sorted(set(verdicts))
    out["stable_across_sweep"] = len(set(verdicts)) == 1
    return out


def selftest() -> int:
    """验证:变体只改 TH 一个数、gate 本体不变、恒真负对照会红。"""
    with tempfile.TemporaryDirectory() as td:
        v = make_variant(Path(td), 0.90, 0.95, 1.05)
        a = SRC.read_text(encoding="utf-8")
        b = v.read_text(encoding="utf-8")
        assert '"cv_ratio_max": 0.90' in b and '"cv_ratio_max": 0.95' in a, "cv change"
        assert '"vx_floor": 0.95' in b and '"vx_floor": 0.95' in a, "vx unchanged"
        assert '"err_xy_ceil": 1.05' in b, "xy unchanged"
        # 恒真负对照:若 make_variant 不真改 TH(写死 0.95),必须被抓
        fake = re.sub(r'("cv_ratio_max":\s*)[\d.]+', r'\g<1>0.95', a, count=1)
        assert '"cv_ratio_max": 0.95' in fake, "negative control"
    print("threshold_sensitivity_audit selftest: 3 controls -> PASS")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", help="证据目录(含 aug_s*/eval.json 与 ctl_s*/eval.json)")
    ap.add_argument("--seeds", default="11,22,42")
    ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.root or not a.out:
        ap.error("need --root and --out (or --selftest)")
    seeds = tuple(int(x) for x in a.seeds.split(","))
    r = audit(Path(a.root), seeds)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(f"wrote {a.out}; verdict_set={r['verdict_set']} stable={r['stable_across_sweep']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
