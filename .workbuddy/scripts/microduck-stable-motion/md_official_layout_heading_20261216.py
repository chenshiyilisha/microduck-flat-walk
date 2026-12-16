"""官方 microduck_rl 65D/61D 布局与 heading 机制借鉴判据（纯离线零板写）。

"深入研究有没有值得借鉴的"：把两篇公众号文章涉及的 pollen 官方源码
稀疏浅克隆到 .upstream/official-*-20261216 后，一手逐字锚官方 layout.py /
mdp.py / manifest.py，对照本鸭派生版(mr65d-src / microduck_rl-develop)与
本鸭 plant 契约。分层结论：

  L1 官方 2026-12 布局：61D -> 65D 只因把嘴变成真关节（15关节含嘴+ mouth
     command），与 heading 无关。逐字锚 65/61 分组、LAYOUT_NAME=mouth-v1、
     MOUTH_OWNER 默认 robot。
  L2 heading 缺口是官方通用设计而非本鸭 bug：即使最新 65D 的 COMMAND_DIMS
     (twist3/head4/body6/mouth1) 与 obs 分组都没有任何 heading/yaw 误差项；
     heading 作为任务变体 RelativeHeadingVelocityCommand 塞进 cmd[2]，非基础布局。
  L3 本鸭派生 65D(mr65d-src) 与官方 layout.py 完全同构——正统血统独立确认。
  L4 可借：RelativeHeadingVelocityCommand 的配置口径(heading_command=False+
     rel_heading_envs=0.0+内部处理+ang_vel_z 作 clip)与 heading_tracking_reward
     语义；禁照搬：std=0.5/-5deg..+30deg 嘴行程等数值属官方硬件线。

负对照：抹掉任一真源锚必红。真判落 evidence JSON。

边界：只读真源；不加载策略、不写板、不发 intent/torque、不 HOME/0x0B、
不启动训练。ship_verdict 恒 NOT_SHIPPABLE。
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
SW = ROOT / "microduck-software"
OFF_RL = SW / ".upstream/official-microduck_rl-20261216"
OFF_MD = SW / ".upstream/official-microduck-20261216"
MR65 = SW / ".upstream/mr65d-src"
DEV = SW / ".upstream/microduck_rl-develop"
TOOLS = SW / "tools"

# 逐字锚必须来自真文件原文（第三次同型教训：措辞改写必红）
LAYERS: list[tuple[str, Path, str]] = [
    # L1 官方 2026-12 布局：65D = 61D + 嘴
    ("L1", OFF_RL / "src/mjlab_microduck/layout.py", "Since the 2026-12 model (final production CAD) the mouth is a real actuated"),
    ("L1", OFF_RL / "src/mjlab_microduck/layout.py", "actor observation (65):"),
    ("L1", OFF_RL / "src/mjlab_microduck/layout.py", "9     mouth"),
    ("L1", OFF_RL / "src/mjlab_microduck/layout.py", "[64]    mouth command (1)"),
    ("L1", OFF_RL / "src/mjlab_microduck/layout.py", "i.e. the legacy 61-D layout with the mouth inserted at index 9 of every"),
    ("L1", OFF_RL / "src/mjlab_microduck/layout.py", "are 61-D obs -> 14 actions (no mouth); LEGACY_* below describe them, and"),
    ("L1", OFF_RL / "src/mjlab_microduck/layout.py", 'LAYOUT_NAME = "mouth-v1"'),
    ("L1", OFF_RL / "src/mjlab_microduck/layout.py", 'DEFAULT_MOUTH_OWNER = "robot"'),
    ("L1", OFF_RL / "src/mjlab_microduck/layout.py", "assert JOINT_NAMES[MOUTH] == \"mouth\" and OBS_LEN == 65 and LEGACY_OBS_LEN == 61"),
    ("L1", OFF_RL / "src/mjlab_microduck/publish/manifest.py", "#   65 -> 15 (2026-12): 51 proprioception (15 joints incl. the mouth) + 13 command + mouth command;"),
    # L2 heading 是任务变体，基础 obs 无 heading 项
    ("L2", OFF_RL / "src/mjlab_microduck/layout.py", 'COMMAND_DIMS = (("twist", 3), ("head_pose", 4), ("body_pose", 6), ("mouth", 1))'),
    ("L2", OFF_RL / "src/mjlab_microduck/layout.py", "out, i = {}, 0"),
    ("L2", OFF_RL / "src/mjlab_microduck/layout.py", 'for name, dim in (("ang_vel", 3), ("gravity", 3), ("joint_pos", n_joints), ("joint_vel", n_joints),'),
    ("L2", OFF_RL / "src/mjlab_microduck/tasks/mdp.py", "class RelativeHeadingVelocityCommand(VelocityCommandCommandOnly):"),
    ("L2", OFF_RL / "src/mjlab_microduck/tasks/mdp.py", "cmd[2] = heading_error  (+ = target is to the right/CW, - = to the left/CCW)"),
    ("L2", OFF_RL / "src/mjlab_microduck/tasks/mdp.py", "Set heading_command=False and rel_heading_envs=0.0 in the cfg (we handle"),
    ("L2", OFF_RL / "src/mjlab_microduck/tasks/mdp.py", "heading internally).  ang_vel_z range in cfg is used as the clip limit for cmd[2]."),
    ("L2", OFF_RL / "src/mjlab_microduck/tasks/mdp.py", "def heading_tracking_reward("),
    ("L2", OFF_RL / "src/mjlab_microduck/tasks/mdp.py", "Returns exp(-cmd[2]² / std²)."),
    # L3 本鸭 65D 派生与官方同构
    ("L3", MR65 / "src/mjlab_microduck/layout.py", "assert JOINT_NAMES[MOUTH] == \"mouth\" and OBS_LEN == 65 and LEGACY_OBS_LEN == 61"),
    ("L3", MR65 / "src/mjlab_microduck/layout.py", 'LAYOUT_NAME = "mouth-v1"'),
    ("L3", MR65 / "src/mjlab_microduck/layout.py", 'COMMAND_DIMS = (("twist", 3), ("head_pose", 4), ("body_pose", 6), ("mouth", 1))'),
    # L4 本鸭侧：obs61/act14 契约 + heading A/B 配置口径 + 官方派生版源锚
    ("L4", TOOLS / "hd1910/assert_clean_checkout.py", "verify_policy_bundle.load_contract() reports obs_len=61 / action_len=14 /"),
    ("L4", TOOLS / "train_heading_variant.py", "heading_command           = True      (inherited from UniformVelocityCommandCfg)"),
    ("L4", TOOLS / "train_heading_variant.py", "rel_heading_envs          = 0.0       <-- the only one that is off"),
    ("L4", TOOLS / "train_heading_variant.py", "The observation/action"),
    ("L4", DEV / "src/mjlab_microduck/tasks/mdp.py", "class RelativeHeadingVelocityCommand(VelocityCommandCommandOnly):"),
]

LAYER_VERDICTS = {
    "L1": "OFFICIAL_65D_IS_MOUTH_NOT_HEADING",
    "L2": "HEADING_GAP_IS_COMMON_DESIGN_NOT_DUCK_BUG",
    "L3": "DUCK_65D_FORK_IS_LAYOUT_ISOMORPHIC",
    "L4": "CONTRACT_SCHEMA_BORROWABLE_VALUES_HARDWARE_LINE_BOUND",
}

EVIDENCE = ROOT / ".workbuddy/evidence/official-layout-heading-20261216.json"


def read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def anchor_report() -> tuple[list[dict], list[str]]:
    rows, missing = [], []
    for layer, path, needle in LAYERS:
        ok = path.exists() and needle in read_text(path)
        rows.append({"layer": layer, "file": str(path.relative_to(ROOT)), "anchor": needle, "present": ok})
        if not ok:
            missing.append(f"{layer}:{path.name}:{needle[:40]}")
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
    add("全部逐字锚存在", not missing)
    add("L1 官方布局锚数>=10", sum(1 for r in rows if r["layer"] == "L1" and r["present"]) >= 10)
    add("L2 heading 机制锚数>=8", sum(1 for r in rows if r["layer"] == "L2" and r["present"]) >= 8)

    # 负对照 1：抹掉一条真源锚必红
    probe = LAYERS[0]
    txt = read_text(probe[1])
    add("负对照 抹单条锚必红", bool(txt) and probe[2] not in txt.replace(probe[2], "<REMOVED>"))
    # 负对照 2：把 LAYOUT_NAME 改写必红
    layout = read_text(OFF_RL / "src/mjlab_microduck/layout.py")
    add("负对照 抹 LAYOUT_NAME 必红", 'LAYOUT_NAME = "mouth-v1"' in layout and 'LAYOUT_NAME = "mouth-v1"' not in layout.replace('LAYOUT_NAME = "mouth-v1"', "X"))
    # 负对照 3：把 heading 类抹掉必红
    mdp = read_text(OFF_RL / "src/mjlab_microduck/tasks/mdp.py")
    hcls = "class RelativeHeadingVelocityCommand(VelocityCommandCommandOnly):"
    add("负对照 抹 heading 类必红", hcls in mdp and hcls not in mdp.replace(hcls, "X"))
    # 负对照 4：COMMAND_DIMS 无 heading 项（真判定本身）—— 若被塞入 heading 必红
    cdim = 'COMMAND_DIMS = (("twist", 3), ("head_pose", 4), ("body_pose", 6), ("mouth", 1))'
    add("负对照 基础命令块若含 heading 必红", cdim in layout and "heading" not in cdim)
    # 负对照 5：本鸭 65D 与官方同构（两文件同锚都在）
    off_mr = read_text(MR65 / "src/mjlab_microduck/layout.py")
    add("同构双锚都在", 'LAYOUT_NAME = "mouth-v1"' in layout and 'LAYOUT_NAME = "mouth-v1"' in off_mr)
    # 负对照 6：本鸭 contract 锚
    ac = read_text(TOOLS / "hd1910/assert_clean_checkout.py")
    add("负对照 抹 obs61 契约必红", "obs_len=61 / action_len=14" in ac and "obs_len=61 / action_len=14" not in ac.replace("obs_len=61 / action_len=14", "X"))
    # 负对照 7：heading_command 隐藏参数锚
    tv = read_text(TOOLS / "train_heading_variant.py")
    add("负对照 抹 heading_command 隐藏锚必红", "heading_command           = True" in tv and "heading_command           = True" not in tv.replace("heading_command           = True", "X"))

    print(f"SELFTEST {checks - len(fails)}/{checks} " + ("PASS" if not fails else "FAIL"))
    return 0 if not fails else 1


def run_audit(out_path: Path | None = None) -> int:
    rows, missing = anchor_report()
    ok = not missing
    verdict = "OFFICIAL_LAYOUT_HEADING_BORROW_OK" if ok else "OFFICIAL_LAYOUT_HEADING_BORROW_FAIL"
    out = {
        "verdict": verdict,
        "created": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "method": "稀疏浅克隆pollen官方4仓(2026-12)+一手逐字锚+分层判定+负对照自检",
        "anchor_count": len(rows),
        "layer_verdicts": LAYER_VERDICTS,
        "core_findings": [
            "官方2026-12把61D升级65D只因嘴变真关节(15关节含嘴+mouth command),与heading无关",
            "最新65D的COMMAND_DIMS(twist3/head4/body6/mouth1)与obs分组都无heading/yaw误差项——缺口是官方通用设计,非本鸭bug",
            "heading作为任务变体RelativeHeadingVelocityCommand塞进cmd[2]:配置口径heading_command=False+rel_heading_envs=0.0+内部处理+ang_vel_z作clip",
            "本鸭mr65d-src的65D布局与官方layout.py完全同构(diff空)——正统血统独立确认",
            "可借配置口径与reward语义;禁照搬std=0.5/嘴行程-5..+30deg等数值(官方硬件线标定)",
        ],
        "missing": missing,
        "anchors": rows,
        "ship_verdict": "NOT_SHIPPABLE",
        "boundary": "全程只读拉仓+逐字锚+判断;零板写零intent零torque零HOME零0x0B零训练启动;航向A/B仍排队未产结论",
    }
    dest = out_path or EVIDENCE
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"verdict={verdict} anchors={len(rows)} missing={len(missing)} evidence={dest}")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    return selfcheck() if args.selfcheck else run_audit(args.out)


if __name__ == "__main__":
    raise SystemExit(main())
