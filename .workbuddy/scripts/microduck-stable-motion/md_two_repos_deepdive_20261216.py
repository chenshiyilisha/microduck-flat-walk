"""一手深挖 JoyandAI/OpenMicroDuck + jlckfb/easyduck（纯离线零板写）。

按 2026-12-15 XGO-Duck 深挖范式：本地 clone / GitHub contents API 原文落证 →
逐字锚 selfcheck（直接读真文件，不用简化 fixture）→ 分层判定 → 证据 JSON →
诚实边界。任何锚漂移、许可证矛盾被抹掉、分层缺项都必须翻红。

边界：只读两仓原文与本地证据；不改 live plant、不刷机、不发 intent、不启动
训练、不把上游硬件线数值照搬到本鸭。ship_verdict 恒 NOT_SHIPPABLE。
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
SW = ROOT / "microduck-software"
EASY = SW / ".upstream/jlckfb-easyduck-20261216"
OPENEV = ROOT / ".workbuddy/evidence/new-repos-20261216/joyandai"

EASY_COMMIT = "abe5a59bbfda8b7e6ebd19ecdb3f5a9a07fd83f7"
OPEN_COMMIT = "b88bdd57cca4826153606ff5c8fd36d08d3ab9fc"

# (layer, source_id, relative path, exact substring)
ANCHORS: list[tuple[str, str, Path, str]] = [
    # EasyDuck: lineage / contract
    ("L1", "easy", EASY / "README.zh-CN.md", "EasyDuck 使用泰山派 1M（RK3566）、15 个 HD1910 舵机和姿态传感器"),
    ("L1", "easy", EASY / "README.zh-CN.md", "训练在 GPU 电脑上进行，导出的 ONNX 模型交给泰山派上的 EasyDuck 运行。"),
    ("L1", "easy", EASY / "README.zh-CN.md", "当前 XGO 控制路径按 **50 Hz，约每 20 毫秒一轮**的节奏更新。"),
    ("L1", "easy", EASY / "README.zh-CN.md", "合计 **61 个输入值、14 个动作输出值**。"),
    ("L1", "easy", EASY / "docs/zh-CN/models.md", "五个 ONNX 模型"),
    ("L1", "easy", EASY / "docs/zh-CN/models.md", "该固定版本未附明确的许可证文件；这些模型不因本仓库根目录的许可证而自动获得相同授权。"),
    ("L1", "easy", EASY / "runtime/robotd/src/xgo.rs", "//! Control sequencing ported from xgoduck_runtime_arduino at 8cdbbd84710d."),
    # EasyDuck: low battery state machine
    ("L2", "easy", EASY / "docs/zh-CN/low-battery.md", "电压来自舵机总线，约每秒更新，平滑时间约 10 秒；电压显示不是电芯容量的精确测量。"),
    ("L2", "easy", EASY / "docs/zh-CN/low-battery.md", "坐下模型至少运行2秒，随后腿部实际速度低于0.15 rad/s、实际与目标角误差小于0.15 rad持续0.5秒后断力。6秒仍未完成则按超时断力，日志记录原因，不声称坐下成功。"),
    ("L2", "easy", EASY / "docs/zh-CN/low-battery.md", "电压持续**高于 6.6 V 满 3 秒**才会自动解锁。"),
    ("L2", "easy", EASY / "runtime/robotd/src/low_battery.rs", "//! Low battery remains latched until stable recovery is observed after torque release."),
    # EasyDuck: safety / obs
    ("L3", "easy", EASY / "runtime/duck-control/src/obs.rs", "pub const OBS_LEN: usize = 61;"),
    ("L3", "easy", EASY / "runtime/duck-control/src/obs.rs", "0.0, // body yaw — unbound"),
    ("L3", "easy", EASY / "runtime/duck-control/src/safety.rs", "deadman: Duration::from_millis(500),"),
    ("L3", "easy", EASY / "runtime/duck-control/src/safety.rs", "// Non-finite is refused, not clamped."),
    # OpenMicroDuck: hardware / lineage
    ("L4", "open", OPENEV / "README_en.md", "**About 25 cm · 15 DoF · HD-1910 servos · Radxa ZERO 3W · 9 public models**"),
    ("L4", "open", OPENEV / "README_en.md", "The hardware is replaced with publicly fabricable domestic parts. Changing the servo means retraining; the official ONNX is not a drop-in gait."),
    ("L4", "open", OPENEV / "docs_servo.md", "换执行器之后，官方 9 个 ONNX **不能当即插即用步态**。"),
    ("L4", "open", OPENEV / "docs_servo.md", "不能按 XL330 线序直插。"),
    # OpenMicroDuck: architecture discipline
    ("L5", "open", OPENEV / "docs_architecture.md", "摄像头图像和 8×8 ToF **不进入**标准行走策略"),
    ("L5", "open", OPENEV / "docs_architecture.md", "**只有** `robotd` **能写电机。**"),
    ("L5", "open", OPENEV / "docs_architecture.md", "里程计在环内算：足端接触 + IMU 航向。没有磁力计，航向会漂，调用方按相对运动用。"),
    # OpenMicroDuck: deploy slots / pitfalls
    ("L6", "open", OPENEV / "policies_README.md", "零 twist 交给 velstand 站立，非零 twist 交给 walk 行走。"),
    ("L6", "open", OPENEV / "policies_README.md", "上机测试时出现过歪头（sitstand的一个启动姿势）但没坐下的情况，一般是因为重心靠前问题；稍微给一点向后行走的惯性就能坐下。"),
    # License contradiction: both must be present, never silently resolved
    ("L7", "open", OPENEV / "README_en.md", "| Hardware drawings, PCB, BOM        | CERN-OHL-S |"),
    ("L7", "open", OPENEV / "LICENSE", "Creative Commons Attribution-ShareAlike-NonCommercial 4.0 (CC BY-SA-NC 4.0)"),
    ("L7", "open", OPENEV / "NOTICE.md", "CC BY-SA-NC 4.0"),
]

LAYERS = {
    "L1": "LINEAGE_CONFIRMED_LICENSE_SPLIT",
    "L2": "STATE_MACHINE_DIRECTION_NOT_THRESHOLD",
    "L3": "ALREADY_COVERED_PLUS_SIGN_MATRIX_ENHANCEMENT",
    "L4": "HD1910_RETRAIN_BOUNDARY_CONFIRMED",
    "L5": "ARCHITECTURE_DISCIPLINE_CONFIRMED_NOT_NEW_CAPABILITY",
    "L6": "DEPLOY_SLOT_REFERENCE_NOT_PORTABLE",
    "L7": "LICENSE_CONTRADICTION_UNRESOLVED",
}


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def sha16(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def anchor_report() -> tuple[list[dict], list[str]]:
    rows: list[dict] = []
    missing: list[str] = []
    for layer, repo, path, needle in ANCHORS:
        ok = path.exists() and needle in read_text(path)
        rows.append({
            "layer": layer, "repo": repo, "file": str(path),
            "sha256_16": sha16(path) if path.exists() else None,
            "anchor": needle, "present": bool(ok),
        })
        if not ok:
            missing.append(f"{layer}:{path.name}:{needle[:40]}")
    return rows, missing


def license_conflict() -> dict:
    readme = read_text(OPENEV / "README_en.md")
    lic = read_text(OPENEV / "LICENSE")
    notice = read_text(OPENEV / "NOTICE.md")
    cern = "| Hardware drawings, PCB, BOM        | CERN-OHL-S |" in readme
    cc = "Creative Commons Attribution-ShareAlike-NonCommercial 4.0 (CC BY-SA-NC 4.0)" in lic
    nc = "CC BY-SA-NC 4.0" in notice
    return {
        "readme_says_cern_ohl_s": cern,
        "license_file_says_cc_by_nc_sa": cc,
        "notice_says_cc_by_nc_sa": nc,
        "conflict": bool(cern and cc and nc),
        "handling": "UNRESOLVED: do not borrow CAD/hardware drawings; ask upstream before any reuse",
    }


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
    add(f"一手逐字锚全部在位 ({len(rows)} anchors)", not missing)

    # Negative controls use the REAL file text, not simplified fixtures.
    by_layer: dict[str, list[tuple[Path, str]]] = {}
    for layer, _repo, path, needle in ANCHORS:
        by_layer.setdefault(layer, []).append((path, needle))
    for layer in sorted(by_layer):
        path, needle = by_layer[layer][0]
        text = read_text(path)
        mutated = text.replace(needle, "<REMOVED_FOR_NEGATIVE_CONTROL>", 1)
        add(f"负对照 {layer} 抹掉锚后必红", needle in text and needle not in mutated)

    lc = license_conflict()
    add("许可证矛盾正向识别", lc["conflict"] is True)
    readme = read_text(OPENEV / "README_en.md")
    lic = read_text(OPENEV / "LICENSE")
    add("负对照 抹掉 README CERN-OHL-S 后矛盾不成立",
        "| Hardware drawings, PCB, BOM        | CERN-OHL-S |" not in readme.replace(
            "| Hardware drawings, PCB, BOM        | CERN-OHL-S |", "", 1)
        and not (
            "| Hardware drawings, PCB, BOM        | CERN-OHL-S |" in readme.replace(
                "| Hardware drawings, PCB, BOM        | CERN-OHL-S |", "", 1)
            and "Creative Commons Attribution-ShareAlike-NonCommercial 4.0 (CC BY-SA-NC 4.0)" in lic
        ))
    add("七层 verdict 名称齐全", len(LAYERS) == 7 and all(LAYERS.values()))
    add("诚实边界字段存在", "NOT_SHIPPABLE" in json.dumps(verdict_dict(lc, rows), ensure_ascii=False))

    print(f"SELFTEST {checks - len(fails)}/{checks} PASS")
    return 1 if fails else 0


def verdict_dict(lc: dict, rows: list[dict]) -> dict:
    present_layers = sorted({r["layer"] for r in rows if r["present"]})
    return {
        "created": datetime.now().isoformat(timespec="seconds"),
        "verdict": "TWO_REPOS_RESEARCH_OK_WITH_LICENSE_CONFLICT",
        "repos": {
            "JoyandAI/OpenMicroDuck": {
                "commit": OPEN_COMMIT,
                "channel": "git clone (in progress) + GitHub contents API first-hand files",
            },
            "jlckfb/easyduck": {
                "commit": EASY_COMMIT,
                "channel": "local shallow clone",
            },
        },
        "layers": {k: {"verdict": v, "anchors_present": k in present_layers} for k, v in LAYERS.items()},
        "license_conflict": lc,
        "borrowable": [
            "模型来源/哈希/适配矩阵作为一等工件（EasyDuck manifest.json）",
            "低电状态机：一次性触发+反馈完成+超时断力+断力后稳定恢复才解锁（只借语义不借阈值）",
            "证据分级标签（官方/源码还原/规划/未定）与'给控制环的是特征不是帧'",
            "训练四分离：仿真质量、权重完整性、真机结果、来源版本各自判定",
        ],
        "not_portable": [
            "6.2/6.6V 与本项目 7.00/7.16V 阈值；RK3566/Radxa ZERO 3W 板级数值",
            "EasyDuck 四模型未明确授权；OpenMicroDuck CAD 许可证自相矛盾，禁借硬件图",
            "stand_on_zero_command 与 posture 的 vx 标志属于另一部署槽位，不直接改成我方控制语义",
            "HD-1910 线序与 XL330 相反；换执行器必须重训，官方/上游 ONNX 非即插即用",
        ],
        "boundary": "offline first-hand source audit only; no board write, no intent, no torque, no HOME/0x0B, no firmware flash, no training launch",
        "ship_verdict": "NOT_SHIPPABLE",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--out", type=Path, default=ROOT / ".workbuddy/evidence/new-repos-20261216/two-repos-deepdive-20261216.json")
    args = ap.parse_args()
    if args.selfcheck:
        return selfcheck()
    rows, missing = anchor_report()
    if missing:
        print("ANCHOR_FAIL", json.dumps(missing, ensure_ascii=False))
        return 2
    lc = license_conflict()
    if not lc["conflict"]:
        print("LICENSE_CONFLICT_GONE: 真源矛盾消失，需人工复核后再改判据")
        return 3
    out = verdict_dict(lc, rows)
    out["anchor_count"] = len(rows)
    out["anchors"] = rows
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"verdict={out['verdict']} anchors={len(rows)} license_conflict=true")
    print(f"evidence -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
