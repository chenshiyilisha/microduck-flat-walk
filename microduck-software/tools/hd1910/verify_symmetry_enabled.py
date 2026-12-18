"""Verify the 61-D symmetry patch removes the 12-14 blocker (no long training).

What it proves (all offline, seconds):
  1. Patch the shipped 63-D symmetry table down to 61-D in-memory (no venv edit).
  2. Enable symmetry on the velocity runner cfg with use_data_augmentation=True
     / use_mirror_loss=False (ICRA 2024 recommendation).
  3. Actually CALL microduck_vel_symmetry on a 61-D actor obs -> must not raise
     the old ValueError ("actor obs is 61-D but _OBS_PERM has 63").
  4. Output shape: actor 61-D in -> 122-D out (2*b rows), originals preserved.
  5. Negative control: with the UNPATCHED 63-D table the call MUST raise.

This is a feasibility proof, NOT a training run and NOT a gain claim.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".venv-mjlab/Lib/site-packages"))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def call_augmentation(sym, n: int = 61):
    import torch
    from tensordict import TensorDict

    b = 4
    obs = TensorDict(
        {"actor": torch.randn(b, n), "critic": torch.randn(b, 78)},
        batch_size=[b],
    )
    act = torch.randn(b, 14)
    aug_obs, aug_act = sym.microduck_vel_symmetry(env=None, obs=obs, actions=act)
    return obs, act, aug_obs, aug_act


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    from sym_table_61 import table_61, patch_runtime
    import mjlab_microduck.tasks.symmetry as sym

    # Negative control FIRST: unpatched 63-D table must reject a 61-D obs.
    raised = False
    try:
        call_augmentation(sym, n=61)
    except ValueError as e:
        raised = "61-D" in str(e) or "_OBS_PERM" in str(e)
        print(f"[neg] unpatched 63-D table raised as expected: {str(e)[:80]}")
    if not raised:
        print("[neg] FAIL: unpatched table did not reject 61-D obs")
        return 1

    # Patch to 61-D and enable data augmentation (in-memory only).
    r = patch_runtime()
    print(f"[patch] {r}")
    if r["verdict"] != "PASS":
        return 1
    sym.SYMMETRY_CFG["use_data_augmentation"] = True
    sym.SYMMETRY_CFG["use_mirror_loss"] = False

    obs, act, aug_obs, aug_act = call_augmentation(sym, n=61)
    import torch
    ok = (
        aug_obs["actor"].shape == (8, 61)
        and aug_obs["critic"].shape == (8, 78)
        and aug_act.shape == (8, 14)
        and torch.equal(aug_obs["actor"][:4], obs["actor"])
        and torch.equal(aug_act[:4], act)
    )
    print(f"[ok] augmented shapes: actor {tuple(aug_obs['actor'].shape)} "
          f"critic {tuple(aug_obs['critic'].shape)} act {tuple(aug_act.shape)}")
    print(f"[ok] originals preserved bit-exact: {ok}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
