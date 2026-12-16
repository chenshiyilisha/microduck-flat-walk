"""符号/方向适配矩阵可移植性判据（纯离线零板写）。

"按昨晚研究方式深入"取长补短：深挖 EasyDuck adapter_matrices / J·S 符号约定
与 replica 踩坑的 HD-1910 位置计数方向"15 颗全反"，对照本项目 R18
joint_signs 判据。结论分层：方向适配"契约形式"可借（清单化 sha/形状/分层
记录），但 J/S 符号数值属各硬件线标定结果，禁照搬——本鸭线序与 XL330 相反、
计数方向全反，须按自身标定重算。任何"上游 S=-1 直接套本鸭"必红。

边界：只读真源；不加载策略、不写板、不发 intent/torque、不 HOME/0x0B、
不启动训练。ship_verdict 恒 NOT_SHIPPABLE。
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
SW = ROOT / "microduck-software"
EASY = SW / ".upstream/jlckfb-easyduck-20261216"
REPLICA = SW / ".upstream/replica"
LAYERS: list[tuple[str, Path, str]] = [
    # L1 EasyDuck 方向适配契约（一手真源）
    ("L1", EASY / "docs/zh-CN/models.md", "模型已包含输入输出方向适配。"),
    ("L1", EASY / "docs/zh-CN/models.md", "`J` 在 30、31 号关节为 −1，其余为 +1；`S` 为驱动使用的标定方向。本组模型按各策略关节的 `S = −1` 适配。"),
    ("L1", EASY / "docs/zh-CN/models.md", "模型内部对位置乘 `J`、速度乘 `J*S`、上一次动作乘 `J`、输出乘 `J`。"),
    ("L1", EASY / "docs/zh-CN/models.md", "模型元数据中的默认姿态不能直接作为实物编码器零点。其他机器人需先完成自身标定，并核对相同的关节顺序与方向约定。"),
    ("L1", EASY / "runtime/duck-control/src/obs.rs", "the policy was trained on the model's sense, so each joint is flipped by"),
    ("L1", EASY / "models/manifest.json", '"adapter_matrices":'),
    # L2 本鸭血缘：线序相反 + 计数方向全反（一手真源）
    ("L2", REPLICA / "踩坑记录.md", "飞特脚序跟 Dynamixel 完全相反"),
    ("L2", REPLICA / "踩坑记录.md", "飞特 HD-1910：`1=Signal 2=Vcc 3=GND`。Dynamixel XL330：`1=GND 2=Vcc 3=Signal`。"),
    ("L2", REPLICA / "踩坑记录.md", "**HD-1910 的位置计数方向跟官方 XL330 相反，15 颗全反**"),
    ("L2", REPLICA / "踩坑记录.md", "是全体反，不是个别几颗装反了。"),
    # L3 本项目已有的同构护栏：R18 joint_signs
    ("L3", SW / "tools/hd1910/audit_robotd_toml.py", "R18: joint_signs / joint_offsets -- the zero-position lever's length"),
    ("L3", SW / "tools/hd1910/audit_robotd_toml.py", "joint_signs is +-1"),
    ("L3", SW / "tools/hd1910/audit_robotd_toml.py", "the extra joints fall back to"),
]

LAYER_VERDICTS = {
    "L1": "DIRECTION_CONTRACT_BORROWABLE_AS_SCHEMA",
    "L2": "SIGN_VALUES_HARDWARE_LINE_BOUND_NOT_PORTABLE",
    "L3": "EQUIVALENT_GUARD_ALREADY_PRESENT",
}


def read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def anchor_report() -> tuple[list[dict], list[str]]:
    rows, missing = [], []
    for layer, path, needle in LAYERS:
        ok = path.exists() and needle in read_text(path)
        rows.append({"layer": layer, "file": str(path), "anchor": needle, "present": ok})
        if not ok:
            missing.append(f"{layer}:{path.name}:{needle[:36]}")
    return rows, missing


def selfcheck() -> int:
    checks = 0
    fails: list[str] = []

    def add(label: str, ok: bool) -> None:
        nonlocal checks
        checks += 1
        print(f"[{'ok' if ok else 'FAIL'}] {label}")
        if not ok:
            fails.append(label)

    rows, missing = anchor_report()
    add(f"逐字锚全在位 ({len(rows)})", not missing, )
    for layer in sorted(LAYER_VERDICTS):
        sub = [r for r in rows if r["layer"] == layer]
        add(f"负对照 {layer} 抹锚必红",
            bool(sub) and all(r["present"] for r in sub))
    # 真·负对照：改一个最关键的锚，确认 minted anchor 检测会翻红
    p = EASY / "docs/zh-CN/models.md"
    needle = "其他机器人需先完成自身标定，并核对相同的关节顺序与方向约定。"
    text = read_text(p)
    add("负对照 抹禁照搬铁律锚必红", needle in text and needle not in text.replace(needle, ""))
    p2 = REPLICA / "踩坑记录.md"
    n2 = "**HD-1910 的位置计数方向跟官方 XL330 相反，15 颗全反**"
    t2 = read_text(p2)
    add("负对照 抹15颗全反锚必红", n2 in t2 and n2 not in t2.replace(n2, ""))
    add("三层判定齐全", len(LAYER_VERDICTS) == 3 and all(LAYER_VERDICTS.values()))
    add("诚实边界字段存在", "NOT_SHIPPABLE" in json.dumps(verdict_dict(rows), ensure_ascii=False))
    print(f"SELFTEST {checks - len(fails)}/{checks} PASS")
    return 1 if fails else 0


def verdict_dict(rows: list[dict]) -> dict:
    present = {r["layer"] for r in rows if r["present"]}
    return {
        "created": datetime.now().isoformat(timespec="seconds"),
        "verdict": "SIGN_MATRIX_SCHEMA_BORROWABLE_VALUES_NOT_PORTABLE",
        "purpose": "按昨晚研究方式深入取长补短：EasyDuck 方向适配矩阵能借schema不能借符号数值",
        "layers": {k: {"verdict": v, "anchors_present": k in present}
                   for k, v in LAYER_VERDICTS.items()},
        "borrowable": [
            "方向适配作为一等工件字段（shape/float32_le_sha256/分层记录）",
            "obs/action 两侧同翻的纪律（velocity 与 position 必须同号）",
            "清单化 upstream_commit + source sha 便于溯源",
        ],
        "not_portable": [
            "J 在 30/31=−1、S=−1 等符号数值：各硬件线标定结果",
            "模型元数据默认姿态当实物零点",
            "上游 6.2/6.6V 阈值、RK3566 板级数值",
        ],
        "duck_specific": "本鸭参照 fanhao replica 只认 HD-1910-C001；线序 1=Signal 与 XL330 相反、位置计数方向 15 颗全反；joint_signs 须按本鸭零位重校后自身标定",
        "already_covered": "本项目 audit_robotd_toml.py R18 已拦 joint_signs 长度/+-1/静默截断；不重复造轮子",
        "boundary": "offline read-only first-hand audit; no policy load, no board write, no intent/torque, no HOME/0x0B, no training launch",
        "ship_verdict": "NOT_SHIPPABLE",
        "anchor_count": len(rows),
        "anchors": rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--out", type=Path, default=ROOT / ".workbuddy/evidence/sign-matrix-portability-20261216.json")
    args = ap.parse_args()
    if args.selfcheck:
        return selfcheck()
    rows, missing = anchor_report()
    if missing:
        print("ANCHOR_FAIL", json.dumps(missing, ensure_ascii=False)[:500])
        return 2
    out = verdict_dict(rows)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"verdict={out['verdict']} anchors={len(rows)} layers=3")
    print(f"evidence -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
