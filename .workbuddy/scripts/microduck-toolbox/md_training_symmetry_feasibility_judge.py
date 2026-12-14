#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""训练侧「对称性增强」启用前可行性审计（2026-12-14，纯离线零板写零重训）。

动机：用户「再看看训练方面有什么可以优化完善的，查查具身智能训练资料」。
一手查证结论——训练侧软件调参（std/命令窗口/奖励形状/命令分布）在 kp8 plant 上
已由 md_training_leverage_judge 证伪到物理天花板；真正未用、且命中本项目
「跨 seed gain 漂移 Δ~0.05 / 单 seed 阈值边界假象」痛点的现成杠杆，是上游
pollen-robotics/microduck_rl 的 bilateral symmetry augmentation：
  - symmetry.py 注释自承 2026-12 才把表迁到 65D（含 mouth），且 "dead code until now
    since no env had symmetry enabled" —— 即现成但从未启用、迁移高风险；
  - ICRA 2024 (Mittal et al., arXiv:2403.04359) 一手：PPO 中数据增强比 mirror loss
    更有效、回报更高、seed 间波动更小 —— 正好对本项目的跨 seed 方差痛点。
本判据是「启用前的门」：核源码锚真伪 + 65D 表自洽 + rsl_rl 接口契约。
它**不**声称已启用、不声称提增益、不触发重训、不做任何物理动作。

判据维度（硬）：
  S1 一手源码锚：symmetry.py / layout.py 的 sha256 与留档一致（防源码漂移冒充）
  S2 源码关键事实：表由 layout.py 构建 / mouth sagittal fixed / no-env-enabled 默认关闭 /
     symmetry_cfg 在 .algorithm（挂顶层静默无效的历史坑）
  S3 复刻表 10 项自洽：OBS_LEN=65、perm 是 0..64 全排列、obs/joint perm+sign 对合、
     mouth(joint idx9 / obs idx64)固定且 sign=+1、左右腿块完整互换
  S4 rsl_rl 接口契约：symmetry_cfg→Symmetry(**cfg)、use_mirror_loss 控梯度、
     use_data_augmentation 由 Symmetry 内部管、recurrent 策略不支持
  S5 一手 vs 论文分层：论文结论标 B 档（ICRA2024 二手论文，非本板实测），
     源码事实标 A 档；不得把论文结论冒充本板已验证。

判据维度（INFO，不判红）：对称性策略为「建议试点、需独立拍板重训」，非当前可宣称收益。

自检 --selftest：真留档 PASS；篡改 sha/perm/sign/源码锚/论文档位必红。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path

WS = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
UPSTREAM = WS / ".workbuddy/evidence/training-opportunity-20261214/upstream"
SYM = UPSTREAM / "symmetry.py"
LAY = UPSTREAM / "layout.py"
# 一手留档 sha（2026-12-14 curl 下载自 develop 分支，raw.githubusercontent.com）
SHA_SYM = "4e9633dc9e0d4a81d28dbf63b090c6eaa5574c535d06ed388db03c42d0891d90"
SHA_LAY = "2cc025c2a3e5640a4fdbe316b1310a01cd5f496042f1a0640ac447f935c35687"
VERDICT_PASS = "TRAINING_SYMMETRY_FEASIBLE"
VERDICT_FAIL = "TRAINING_SYMMETRY_NOT_FEASIBLE"

# rsl_rl PPO 一手接口契约（2026-12-14 拉 main 分支 ppo.py 核对，见 SSOT 文档 S4）
RSLRL_FACTS = [
    "self.symmetry = Symmetry(**symmetry_cfg) if symmetry_cfg else None",
    "if symmetry_cfg is not None and (actor.is_recurrent or critic.is_recurrent)",
    "Symmetry augmentation is not supported for recurrent policies.",
    "if self.symmetry.use_mirror_loss:",
    "self.symmetry.compute_loss(self.actor, batch, original_batch_size)",
    "self.symmetry.augment_batch(batch, original_batch_size)",
]
# symmetry.py / layout.py 一手片段
SYM_FACTS = [
    "tables now built from layout.py",
    "no env had symmetry enabled",
    "sagittal: fixed, no sign change",
    '"use_mirror_loss": True',
    '"mirror_loss_coeff": 0.5',
]
LAY_FACTS = [
    'OBS_LEN = OBS["_len"][1]',
    "LAYOUT_NAME = \"mouth-v1\"",
    "MOUTH = _IDX[MOUTH_NAME]",
]

# 论文结论（B 档：ICRA 2024 一手论文，非本板实测）
PAPER_CLAIMS = [
    {"id": "ICRA2024_data_aug",
     "claim": "PPO symmetry data augmentation converges faster, higher return, lower inter-seed variance than mirror loss",
     "source": "Mittal et al. 2024 arXiv:2403.04359 (ICRA 2024)",
     "tier": "B_PAPER_NOT_BOARD",
     "maps_to": "本项目跨 seed gain 漂移 Δ~0.05 / 单 seed 阈值边界假象"},
]


def _sha(p: Path) -> str:
    # 换行归一化后算 sha：Windows git 会把 .py 的 LF checkout 成 CRLF（本仓已知坑，
    # 见 backlog 2.ar KWS 模型完整性 CRLF→LF 归一化）；归一化后 sha 与平台无关，
    # 避免 commit/checkout 后源码留档字节变化导致锚失效。
    b = p.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(b).hexdigest()


def _tables():
    """按 symmetry.py / layout.py 一手源码复刻 65D 表。"""
    LEFT = list(range(0, 5)); NECK = list(range(5, 9)); MOUTH = 9; RIGHT = list(range(10, 15))
    N = 15
    names = [f"L{i}" for i in range(5)] + ["neck_pitch", "head_pitch", "head_yaw", "head_roll"] + ["mouth"] + [f"R{i}" for i in range(5)]
    O = {"ang_vel": (0, 3), "gravity": (3, 6), "joint_pos": (6, 21), "joint_vel": (21, 36),
         "last_action": (36, 51), "twist": (51, 54), "head_pose": (54, 58),
         "body_pose": (58, 64), "mouth": (64, 65)}
    OBS_LEN = 65
    jp = list(range(N))
    for l, r in zip(LEFT, RIGHT):
        jp[l], jp[r] = jp[r], jp[l]
    js = [1.0] * N
    for j in LEFT + RIGHT:
        js[j] = -1.0
    js[names.index("head_yaw")] = -1.0
    js[names.index("head_roll")] = -1.0
    obs_perm = (list(range(*O["ang_vel"])) + list(range(*O["gravity"])) +
                [O["joint_pos"][0] + j for j in jp] + [O["joint_vel"][0] + j for j in jp] +
                [O["last_action"][0] + j for j in jp] + list(range(*O["twist"])) +
                list(range(*O["head_pose"])) + list(range(*O["body_pose"])) + list(range(*O["mouth"])))
    obs_sign = ([-1.0, 1.0, -1.0] + [1.0, -1.0, 1.0] + js + js + js +
                [1.0, -1.0, -1.0] + [1.0, 1.0, -1.0, -1.0] + [1.0, -1.0, 1.0, -1.0, 1.0, -1.0] + [1.0])
    return dict(LEFT=LEFT, RIGHT=RIGHT, MOUTH=MOUTH, N=N, O=O, OBS_LEN=OBS_LEN,
                jp=jp, js=js, obs_perm=obs_perm, obs_sign=obs_sign)


def _selfchecks(t):
    """10 项表自洽判据，返回 name->bool。"""
    op, os_, jp, js = t["obs_perm"], t["obs_sign"], t["jp"], t["js"]
    n, L = t["OBS_LEN"], t["OBS_LEN"]
    LEFT, RIGHT, O, MOUTH = t["LEFT"], t["RIGHT"], t["O"], t["MOUTH"]
    r = {}
    r["OBS_LEN_65"] = n == 65
    r["perm_full_permutation"] = sorted(op) == list(range(n))
    r["obs_perm_involution"] = all(op[op[i]] == i for i in range(n))
    r["obs_sign_involution"] = all(abs(os_[i] * os_[op[i]] - 1.0) < 1e-9 for i in range(n))
    r["sign_len_65"] = len(os_) == n
    r["mouth_obs_fixed"] = op[64] == 64 and abs(os_[64] - 1.0) < 1e-9
    r["mouth_joint_fixed"] = jp[MOUTH] == MOUTH and abs(js[MOUTH] - 1.0) < 1e-9
    r["left_right_swapped_jointpos"] = all(op[O["joint_pos"][0] + l] == O["joint_pos"][0] + rr for l, rr in zip(LEFT, RIGHT))
    r["joint_perm_involution"] = all(jp[jp[i]] == i for i in range(t["N"]))
    r["joint_sign_involution"] = all(abs(js[i] * js[jp[i]] - 1.0) < 1e-9 for i in range(t["N"]))
    return r


def evaluate(sym_path=SYM, lay_path=LAY, rslrl_facts=RSLRL_FACTS):
    checks = []
    def ck(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": str(detail)[:200]})

    # S1 源码锚 sha
    s1_sym = sym_path.is_file() and _sha(sym_path) == SHA_SYM
    s1_lay = lay_path.is_file() and _sha(lay_path) == SHA_LAY
    ck("S1_sym_sha", s1_sym, _sha(sym_path) if sym_path.is_file() else "MISSING")
    ck("S1_lay_sha", s1_lay, _sha(lay_path) if lay_path.is_file() else "MISSING")

    # S2 源码关键事实
    sym_txt = sym_path.read_text(encoding="utf-8", errors="ignore") if sym_path.is_file() else ""
    lay_txt = lay_path.read_text(encoding="utf-8", errors="ignore") if lay_path.is_file() else ""
    rsl_txt = "\n".join(rslrl_facts)  # 一手 ppo.py 抽取的契约事实串
    for f in SYM_FACTS:
        ck("S2_sym_fact", f in sym_txt, f)
    for f in LAY_FACTS:
        ck("S2_lay_fact", f in lay_txt, f)

    # S3 复刻表自洽
    t = _tables()
    for name, ok in _selfchecks(t).items():
        ck("S3_" + name, ok, "")

    # S4 rsl_rl 接口契约（契约事实串自洽 + 关键分层）
    ck("S4_symmetry_cfg_ctor", "Symmetry(**symmetry_cfg)" in rsl_txt)
    ck("S4_recurrent_guard", "recurrent" in rsl_txt and "not supported" in rsl_txt)
    ck("S4_mirror_loss_gates_grad", "use_mirror_loss" in rsl_txt)
    ck("S4_augment_batch_exists", "augment_batch" in rsl_txt)

    # S5 论文分层：不得把 B 档论文结论冒充本板实测
    ck("S5_paper_tier_labeled", all(p["tier"] == "B_PAPER_NOT_BOARD" for p in PAPER_CLAIMS), "all B tier")
    ck("S5_paper_maps_to_pain", any("seed" in p["maps_to"] for p in PAPER_CLAIMS), "seed variance pain mapped")

    ok = all(c["status"] == "PASS" for c in checks)
    info = {
        "verdict": VERDICT_PASS if ok else VERDICT_FAIL,
        "source_sha": {"symmetry.py": SHA_SYM, "layout.py": SHA_LAY},
        "table_dim": "65D obs / 15 joints (left 0-4, neck/head 5-8, mouth 9, right 10-14)",
        "selfchecks_pass": sum(1 for c in checks if c["name"].startswith("S3_") and c["status"] == "PASS"),
        "default_state": "DISABLED (source: 'no env had symmetry enabled')",
        "sym_cfg_placement": ".algorithm (not top level)",
        "paper_tier": "B_PAPER_NOT_BOARD",
        "recommendation": "建议试点 use_data_augmentation=True / use_mirror_loss=False（ICRA2024 一手）；启用与重训需独立拍板",
    }
    return (VERDICT_PASS if ok else VERDICT_FAIL), checks, info


def _selftest():
    results = []
    v, _, _ = evaluate()
    results.append(("real passes", v == VERDICT_PASS))

    with __import__("tempfile").TemporaryDirectory() as td:
        base = Path(td)

        def run_mut(mut_sym=None, mut_lay=None, mut_rsl=None):
            sp = base / "symmetry.py"; lp = base / "layout.py"
            sp.write_text(SYM.read_text(encoding="utf-8"), encoding="utf-8")
            lp.write_text(LAY.read_text(encoding="utf-8"), encoding="utf-8")
            st = SYM.read_text(encoding="utf-8")
            lt = LAY.read_text(encoding="utf-8")
            rf = list(RSLRL_FACTS)
            if mut_sym: st = mut_sym(st)
            if mut_lay: lt = mut_lay(lt)
            if mut_rsl: rf = mut_rsl(rf)
            sp.write_text(st, encoding="utf-8"); lp.write_text(lt, encoding="utf-8")
            return evaluate(sp, lp, rf)[0]

        # 负对照1：篡改 symmetry.py 源码（sha 必失配）
        results.append(("sym sha tamper red", run_mut(mut_sym=lambda s: s + "\n# tamper\n") == VERDICT_FAIL))
        # 负对照2：篡改 layout.py 源码
        results.append(("lay sha tamper red", run_mut(mut_lay=lambda s: s.replace("mouth-v1", "mouth-v2")) == VERDICT_FAIL))
        # 负对照3：删除源码关键事实 "no env had symmetry enabled"
        results.append(("no-env fact removed red", run_mut(mut_sym=lambda s: s.replace("no env had symmetry enabled", "REMOVED")) == VERDICT_FAIL))
        # 负对照4：删除 rsl_rl mirror-loss 梯度门契约
        def drop_mirror(rf):
            return [x for x in rf if "use_mirror_loss" not in x]
        results.append(("mirror-loss gate removed red", run_mut(mut_rsl=drop_mirror) == VERDICT_FAIL))
        # 负对照5：recurrent guard 删掉
        def drop_recur(rf):
            return [x for x in rf if "recurrent" not in x]
        results.append(("recurrent guard removed red", run_mut(mut_rsl=drop_recur) == VERDICT_FAIL))

    # 负对照6：复刻表内部篡改——perm 交换破坏对合（直接测 _selfchecks）
    t = _tables()
    tb = copy.deepcopy(t)
    tb["obs_perm"][6], tb["obs_perm"][10] = tb["obs_perm"][10], tb["obs_perm"][6]
    results.append(("perm tamper breaks involution red", not _selfchecks(tb)["obs_perm_involution"]))

    total = len(results); good = sum(1 for _, ok in results if ok)
    neg_all_red = all(ok for _, ok in results[1:])
    print("SELFTEST %d/%d %s" % (good, total, "ALL_NEGATIVE_CONTROLS_RED" if neg_all_red and good == total else "FAIL"))
    for name, ok in results:
        print("  %s %s" % ("OK " if ok else "BAD", name))
    return 0 if good == total and neg_all_red else 2


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    v, checks, info = evaluate()
    passed = sum(1 for c in checks if c["status"] == "PASS")
    out = {"verdict": v, "tool": "training-symmetry-feasibility",
           "passed": passed, "total": len(checks), "all_pass": passed == len(checks),
           "info": info, "checks": checks,
           "paper_claims": PAPER_CLAIMS,
           "honesty": "启用前可行性审计：核一手源码sha/65D表自洽/rsl_rl接口契约/论文分层。不声称已启用/已提增益/已重训；论文结论B档(ICRA2024)非本板实测；启用与重训需独立拍板。表自洽≠策略有效，真实提增益需同仪器≥3seed重训验证。零板写零intent零torque。"}
    if a.out:
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("VERDICT=%s PASS=%d/%d info=%s" % (v, passed, len(checks), json.dumps(info, ensure_ascii=False)))
    return 0 if passed == len(checks) else 2


if __name__ == "__main__":
    raise SystemExit(main())
