#!/usr/bin/env python3
"""Official v8 `--handoff-s` gate for THIS BOARD (65D/15D, HD-1910 kp8).

Source: `microduck_rl/docs/velstand_policy.md:234-248` (Stage v8) —
"Gate for this kind of change = the rise battery plus `--handoff-s` (masked teacher
takes over the student's stuck envs) on the student, not a short local run."

`scripts/velstand_bench.py` on this board implements the rise battery but NOT
`--handoff-s`. This script is a pure addition (upstream file untouched): it runs
the same rise families, and on envs tilted > 75 deg for > `--handoff-s` seconds
hands control to the stand teacher fed the SAME observation with joint pos / vel /
last action zeroed (`layer.JOINT_BLOCKS` = 6:51 with the mouth), matching
`md_standup_rise_probe.py --mask-joints` and `distill.expert_input`.

Zero config edits, zero board writes, zero intent. Use `--selftest` for pure-logic
checks (no env / no GPU).
"""

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / ".workbuddy/evidence/b-65d-hd1910-rough-20261223/mr65d-src-hd1910"
SCRIPTS = SRC / "scripts"
sys.path.insert(0, str(SRC / "src"))
sys.path.insert(0, str(SCRIPTS))

import torch  # noqa: E402
from mjlab_microduck import layout  # noqa: E402

JOINT_LO, JOINT_HI = layout.JOINT_BLOCKS  # (6, 51)
MASK_TILT_DEG = 75.0


def masked_obs(obs: torch.Tensor) -> torch.Tensor:
    """Zero joint pos / vel / last action columns (same as distill.expert_input mask_cols)."""
    out = obs.clone()
    out[:, JOINT_LO:JOINT_HI] = 0.0
    return out


def stuck_mask(tilt: torch.Tensor, down_s: torch.Tensor, handoff_s: float,
               tilt_deg: float = MASK_TILT_DEG) -> torch.Tensor:
    """Envs that have stayed tilted past the gate for at least `handoff_s`."""
    return (tilt > tilt_deg) & (down_s >= handoff_s)


def advance_down(tilt: torch.Tensor, down_s: torch.Tensor, dt: float,
                 tilt_deg: float = MASK_TILT_DEG) -> torch.Tensor:
    return torch.where(tilt > tilt_deg, down_s + dt, torch.zeros_like(down_s))


def upright(s):
    return (s["tilt"] < 30) & (s["z"] > 0.08)


def run_handoff(bench, student, teacher, k: int, seconds: float = 12.0,
                handoff_s: float = 2.0, tilt_deg: float = MASK_TILT_DEG) -> dict:
    import velstand_bench as vb  # imported lazily so --selftest needs no mjlab env

    env, N, dev = bench.env, bench.N, bench.dev
    assert len(vb.RISE_FAMILIES) * k <= N
    gid = torch.arange(N, device=dev) // k
    env.reset()
    for i, (_, fd, side, jr) in enumerate(vb.RISE_FAMILIES):
        ids = (gid == i).nonzero().flatten()
        m = vb.m
        m.maybe_set_random_prone_orientation(
            env, ids, prone_prob=1.0, face_down_prob=fd, side_prob=side,
            prone_z_min=0.05, prone_z_max=0.09, joint_random_prob=jr, joint_range_frac=0.9)
        env.sim.data.qvel[ids] = 0.0
    zero = torch.zeros(N, 3, device=dev)
    bench.set_commands(zero, torch.zeros(N, 6, device=dev))
    obs = bench.refresh_obs()
    T = int(seconds / bench.dt)
    down_s = torch.zeros(N, device=dev)
    ever_rose = torch.zeros(N, dtype=torch.bool, device=dev)
    handoff_steps = torch.zeros(N, device=dev)
    for _ in range(T):
        s = bench.state()
        down_s = advance_down(s["tilt"], down_s, bench.dt, tilt_deg)
        hand = stuck_mask(s["tilt"], down_s, handoff_s, tilt_deg)
        a = student(obs["actor"])
        if hand.any():
            a[hand] = teacher(masked_obs(obs["actor"][hand]))
            handoff_steps += hand.float()
        obs, *_ = env.step(a)
        bench.set_commands(zero, torch.zeros(N, 6, device=dev))
        s = bench.state()
        ever_rose |= s["tilt"] < 45
    end_up = upright(bench.state())
    out = {}
    for i, (name, *_) in enumerate(vb.RISE_FAMILIES):
        g = gid == i
        out[name] = dict(
            rec=round(end_up[g].float().mean().item() * 100, 2),
            never_rose=round((~ever_rose[g]).float().mean().item() * 100, 2),
            handoff_env_frac=round((handoff_steps[g] > 0).float().mean().item() * 100, 2),
        )
    return out


def selftest() -> int:
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    ck("joint_blocks_65d", (JOINT_LO, JOINT_HI) == (6, 51))
    x = torch.arange(65, dtype=torch.float).unsqueeze(0)
    y = masked_obs(x)
    ck("mask_zeroes_joint_cols", torch.all(y[0, 6:51] == 0))
    ck("mask_keeps_gravity_and_cmd", torch.equal(y[0, :6], x[0, :6])
       and torch.equal(y[0, 51:], x[0, 51:]))
    ck("mask_does_not_mutate_input", torch.equal(x[0, 6:51], torch.arange(6, 51, dtype=torch.float)))
    tilt = torch.tensor([80.0, 80.0, 20.0])
    down = torch.tensor([0.5, 2.0, 5.0])
    ck("stuck_needs_both_tilt_and_duration",
       torch.equal(stuck_mask(tilt, down, 2.0), torch.tensor([False, True, False])))
    ck("advance_down_resets_when_upright",
       torch.equal(advance_down(tilt, down, 0.5), torch.tensor([1.0, 2.5, 0.0])))
    ck("official_doc_states_handoff_gate",
       "handoff-s" in (ROOT / "microduck-software/.upstream/official-microduck_rl-20261216/docs/velstand_policy.md").read_text(encoding="utf-8"))
    ck("upstream_bench_lacks_handoff",
       "handoff" not in (SCRIPTS / "velstand_bench.py").read_text(encoding="utf-8").lower())
    passed = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"SELFTEST {passed}/{len(checks)} {'ALL_PASS' if passed == len(checks) else 'FAILED'}")
    return 0 if passed == len(checks) else 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--student", type=Path)
    ap.add_argument("--teacher", type=Path, required=False)
    ap.add_argument("--handoff-s", type=float, default=2.0)
    ap.add_argument("--seconds", type=float, default=12.0)
    ap.add_argument("--k", type=int, default=32)
    ap.add_argument("--device", default="cuda:0")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.student or not a.teacher:
        ap.error("--student and --teacher are required outside --selftest")
    import velstand_bench as vb
    vb.mjlab_microduck.tasks  # noqa: B018
    env = vb.build_env(len(vb.RISE_FAMILIES) * a.k, a.device, 0)
    bench = vb.Bench(env)
    student = vb.OnnxMLP(str(a.student), a.device).eval()
    teacher = vb.OnnxMLP(str(a.teacher), a.device).eval()
    out = dict(student=str(a.student), teacher=str(a.teacher), handoff_s=a.handoff_s,
               seconds=a.seconds, k=a.k, families=run_handoff(
                   bench, student, teacher, a.k, a.seconds, a.handoff_s))
    txt = json.dumps(out, ensure_ascii=False, indent=2)
    print(txt)
    if a.json:
        a.json.write_text(txt + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
