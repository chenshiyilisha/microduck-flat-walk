"""Train the velocity policy with bilateral symmetry data augmentation (61-D).

Wraps mjlab's launch_training but injects the 61-D symmetry table + enables
data augmentation BEFORE the task registry builds the runner cfg. Two arms:

  --sym-arm augmented : patch 61-D table, use_data_augmentation=True,
                        use_mirror_loss=False (ICRA 2024 recommendation)
  --sym-arm control   : symmetry_cfg stays None, table untouched (clean baseline)

Nothing in the shared venv is edited: the patch is in-memory, by the same
`sym_table_61.patch_runtime()` that has its own involution selftest. This is the
training-side execution of the blocker fix proven offline on 2026-12-19.

Design notes
------------
* `MicroduckRlCfg` is built at import time of `microduck_velocity_env_cfg`, with
  `symmetry_cfg = SYMMETRY_CFG if ENABLE_SYMMETRY else None` (ENABLE_SYMMETRY=False
  by default). `TrainConfig.from_task` deepcopy's the registry object, so we must
  patch BEFORE `tyro.cli` materializes the cfg. We import the cfg module here,
  inject into `MicroduckRlCfg.algorithm.symmetry_cfg`, then let tyro deepcopy it.
* The augmentation func `microduck_vel_symmetry` reads module-global `_OBS_PERM`/
  `_OBS_SIGN` at call time via `_get_tensors` (with a device cache cleared by
  patch_runtime), so patching the module is sufficient for the trainer.
* Effort discipline: this is a paceholder for a from-scratch run. The whole
  recipe change (turning augmentation on) means a from-zero retrain per project
  rule; a resume would mix curricula. `--dry-run` records the effective state
  and exits without launching; `--sym-arm control` gives a clean comparison.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".venv-mjlab/Lib/site-packages"))
sys.path.insert(0, str(ROOT / "tools" / "hd1910"))

DEFAULT_TASK = "Mjlab-Velocity-Flat-MicroDuck"


def _sha16(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def inject_symmetry(arm: str) -> dict:
    """Patch the 61-D table + cfg in memory; return an auditable state dict.

    Must run BEFORE `TrainConfig.from_task` (which deepcopy's the registry cfg).
    """
    import mjlab_microduck.tasks.symmetry as sym
    import mjlab_microduck.tasks.microduck_velocity_env_cfg as vcfg
    from sym_table_61 import patch_runtime

    state: dict = {
        "arm": arm,
        "venv_symmetry_sha16": _sha16(Path(sym.__file__)),
        "venv_velocity_cfg_sha16": _sha16(Path(vcfg.__file__)),
        "ENABLE_SYMMETRY_module_default": vcfg.ENABLE_SYMMETRY,
    }
    if arm == "augmented":
        r = patch_runtime()
        state["table_61_patch"] = r
        if r["verdict"] != "PASS":
            raise SystemExit(f"61-D table patch failed: {r}")
        sym.SYMMETRY_CFG["use_data_augmentation"] = True
        sym.SYMMETRY_CFG["use_mirror_loss"] = False
        vcfg.MicroduckRlCfg.algorithm.symmetry_cfg = sym.SYMMETRY_CFG
    elif arm == "control":
        vcfg.MicroduckRlCfg.algorithm.symmetry_cfg = None
        state["table_61_patch"] = None
    else:
        raise SystemExit(f"unknown sym arm: {arm}")
    state["symmetry_cfg_effective"] = vcfg.MicroduckRlCfg.algorithm.symmetry_cfg
    return state


def main() -> int:
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--sym-arm", choices=["augmented", "control"], default="augmented")
    pre.add_argument("--task", default=DEFAULT_TASK)
    pre.add_argument("--dry-run", action="store_true")
    pre.add_argument("--meta-out", default=None,
                     help="path to write the effective-config audit JSON")
    known, passthrough = pre.parse_known_args()

    import mjlab
    import tyro
    from mjlab.scripts.train import TrainConfig, launch_training

    if "--help" in passthrough or "-h" in passthrough:
        tyro.cli(TrainConfig, args=["--help"],
                 default=TrainConfig.from_task(known.task), config=mjlab.TYRO_FLAGS)
        return 0

    # Patch BEFORE tyro materializes TrainConfig (deepcopy of registry cfg).
    sym_state = inject_symmetry(known.sym_arm)
    args = tyro.cli(
        TrainConfig, args=passthrough,
        default=TrainConfig.from_task(known.task), config=mjlab.TYRO_FLAGS,
    )

    # Read back the EFFECTIVE symmetry_cfg from the resolved cfg the trainer
    # will actually use. cfg sha alone proves nothing about CLI overrides.
    eff = args.agent.algorithm.symmetry_cfg
    sym_state["trainer_symmetry_cfg_effective"] = (
        dict(eff) if eff is not None else None)
    sym_state["trainer_resume"] = getattr(args.agent, "resume", None)
    sym_state["trainer_load_checkpoint"] = getattr(args.agent, "load_checkpoint", None)
    sym_state["trainer_max_iterations"] = getattr(args.agent, "max_iterations", None)
    sym_state["trainer_num_envs"] = getattr(
        getattr(args.env, "scene", None), "num_envs", None)
    sym_state["captured_at"] = datetime.now().isoformat(timespec="seconds")

    # Audit gate: augmented arm must carry data augmentation on, control arm off.
    if known.sym_arm == "augmented":
        if not (eff and eff.get("use_data_augmentation") is True
                and eff.get("use_mirror_loss") is False):
            raise SystemExit(f"augmented arm did not carry effective sym cfg: {eff}")
    else:
        if eff is not None:
            raise SystemExit(f"control arm unexpectedly has symmetry_cfg: {eff}")

    print(json.dumps(sym_state, ensure_ascii=False, indent=2))
    if known.meta_out:
        mp = Path(known.meta_out)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(sym_state, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
        print(f"symmetry meta -> {mp}")

    if known.dry_run:
        print("--dry-run: resolved and verified, not launching training")
        return 0

    launch_training(task_id=known.task, args=args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
