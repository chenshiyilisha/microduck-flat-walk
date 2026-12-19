#!/usr/bin/env python
# SPDX-License-Identifier: Apache-2.0
"""Install P6a Dance10 (5 recipes) into the live package, with backup/rollback.

Upstream: Ley-WL/microduck-rl@4a4a34a5ab0bbef5b9229e7759abdac8030a149d.
Only the five ``duck_dance_*`` mdp symbols are appended to the live mdp.py;
local JoySmoothPD / P6 Running patches are never overwritten. The env cfg is
our vendor file built on THIS fork's velstand base so the plant gate stays
``hd1910_kp8 / kp_fw=8.0``; Ley's hardware_profile-based stand cfg is not used.

Usage:
  .venv-mjlab/Scripts/python.exe tools/training_ready/install_p6a_dance.py
  .venv-mjlab/Scripts/python.exe tools/training_ready/install_p6a_dance.py --apply
  .venv-mjlab/Scripts/python.exe tools/training_ready/install_p6a_dance.py --verify-only

No robot writes, no intent/torque, no training launch.
"""
from __future__ import annotations

import argparse
import ast
import datetime
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIVE = ROOT / ".venv-mjlab" / "Lib" / "site-packages" / "mjlab_microduck"
TASKS = LIVE / "tasks"
LIVE_MDP = TASKS / "mdp.py"
LIVE_INIT = TASKS / "__init__.py"
SRC_MDP = (
    ROOT.parent
    / ".upstream"
    / "Ley-WL-microduck-rl-4a4a34a"
    / "src"
    / "mjlab_microduck"
    / "tasks"
    / "mdp.py"
)
VENDOR_CFG = ROOT / "tools" / "training_ready" / "vendor" / "microduck_hd1910_dance_env_cfg.py"
DST_CFG = TASKS / "microduck_hd1910_dance_env_cfg.py"
BACKUP_ROOT = ROOT / "out" / "training_ready" / "backup"

DANCE_SYMBOLS = [
    "duck_dance_targets",
    "DuckDanceCommand",
    "DuckDanceCommandCfg",
    "duck_dance_tracking",
    "duck_dance_balance_cost",
]
TASK_IDS = [
    "Mjlab-Dance10-Flat-MicroDuck-HD1910",
    "Mjlab-Dance10Stable-Flat-MicroDuck-HD1910",
    "Mjlab-Dance10Recovery-Flat-MicroDuck-HD1910",
    "Mjlab-Dance10Expressive-Flat-MicroDuck-HD1910",
    "Mjlab-Dance10Resilient-Flat-MicroDuck-HD1910",
]
MARK_MDP = "# >>> training_ready: dance10 mdp symbols >>>"
MARK_INIT = "# >>> training_ready P6a dance tasks >>>"

REGISTER_BLOCK = '''
# >>> training_ready P6a dance tasks >>>
from mjlab_microduck.tasks.microduck_hd1910_dance_env_cfg import (
    make_hd1910_dance_env_cfg,
    make_hd1910_dance_stable_env_cfg,
    make_hd1910_dance_recovery_env_cfg,
    make_hd1910_dance_expressive_env_cfg,
    make_hd1910_dance_resilient_env_cfg,
    HD1910DanceRlCfg,
    HD1910DanceStableRlCfg,
    HD1910DanceRecoveryRlCfg,
    HD1910DanceExpressiveRlCfg,
    HD1910DanceResilientRlCfg,
)

register_mjlab_task(
    task_id="Mjlab-Dance10-Flat-MicroDuck-HD1910",
    env_cfg=make_hd1910_dance_env_cfg(),
    play_env_cfg=make_hd1910_dance_env_cfg(play=True),
    rl_cfg=HD1910DanceRlCfg,
    runner_cls=MicroduckOnPolicyRunner,
)
register_mjlab_task(
    task_id="Mjlab-Dance10Stable-Flat-MicroDuck-HD1910",
    env_cfg=make_hd1910_dance_stable_env_cfg(),
    play_env_cfg=make_hd1910_dance_stable_env_cfg(play=True),
    rl_cfg=HD1910DanceStableRlCfg,
    runner_cls=MicroduckOnPolicyRunner,
)
register_mjlab_task(
    task_id="Mjlab-Dance10Recovery-Flat-MicroDuck-HD1910",
    env_cfg=make_hd1910_dance_recovery_env_cfg(),
    play_env_cfg=make_hd1910_dance_recovery_env_cfg(play=True),
    rl_cfg=HD1910DanceRecoveryRlCfg,
    runner_cls=MicroduckOnPolicyRunner,
)
register_mjlab_task(
    task_id="Mjlab-Dance10Expressive-Flat-MicroDuck-HD1910",
    env_cfg=make_hd1910_dance_expressive_env_cfg(),
    play_env_cfg=make_hd1910_dance_expressive_env_cfg(play=True),
    rl_cfg=HD1910DanceExpressiveRlCfg,
    runner_cls=MicroduckOnPolicyRunner,
)
register_mjlab_task(
    task_id="Mjlab-Dance10Resilient-Flat-MicroDuck-HD1910",
    env_cfg=make_hd1910_dance_resilient_env_cfg(),
    play_env_cfg=make_hd1910_dance_resilient_env_cfg(play=True),
    rl_cfg=HD1910DanceResilientRlCfg,
    runner_cls=MicroduckOnPolicyRunner,
)
# <<< training_ready P6a dance tasks <<<
'''


def sha16(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def top_level_symbols(src: str) -> dict[str, str]:
    """Map top-level def/class name -> full source INCLUDING decorators."""
    tree = ast.parse(src)
    lines = src.splitlines()
    out: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            out[node.name] = "\n".join(lines[start - 1 : node.end_lineno])
    return out


def probe_tasks() -> dict:
    py = ROOT / ".venv-mjlab" / "Scripts" / "python.exe"
    code = (
        "import mjlab_microduck.tasks; "
        "from mjlab.tasks.registry import load_env_cfg; "
        "import sys; out=[]; \n"
        "for n in sys.argv[1:]:\n"
        " try:\n"
        "  load_env_cfg(n); out.append((n, True, ''))\n"
        " except BaseException as e:\n"
        "  out.append((n, False, f'{type(e).__name__}: {e}'))\n"
        "print(__import__('json').dumps(out))"
    )
    try:
        cp = subprocess.run(
            [str(py), "-c", code, *TASK_IDS],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=180,
        )
        if cp.returncode != 0:
            return {"probe_error": (cp.stderr or cp.stdout)[-1200:]}
        return {
            name: ok for name, ok, _ in json.loads(cp.stdout.strip().splitlines()[-1])
        }
    except BaseException as e:  # noqa: BLE001
        return {"probe_error": f"{type(e).__name__}: {e}"}


def report() -> dict:
    live_text = LIVE_MDP.read_text(encoding="utf-8") if LIVE_MDP.exists() else ""
    init_text = LIVE_INIT.read_text(encoding="utf-8") if LIVE_INIT.exists() else ""
    missing = []
    if SRC_MDP.exists():
        want = top_level_symbols(SRC_MDP.read_text(encoding="utf-8"))
        have = top_level_symbols(live_text)
        missing = [n for n in DANCE_SYMBOLS if n not in have and n in want]
    return {
        "sources": {
            "ley_mdp": SRC_MDP.exists(),
            "vendor_cfg": VENDOR_CFG.exists(),
        },
        "mdp": {
            "marker_present": MARK_MDP in live_text,
            "missing_symbols": missing,
        },
        "init": {
            "marker_present": MARK_INIT in init_text,
            "task_ids_present": {t: (f'"{t}"' in init_text) for t in TASK_IDS},
        },
        "cfg_sha16": sha16(DST_CFG),
        "tasks": probe_tasks(),
    }


def ready(state: dict) -> bool:
    return (
        all(state["sources"].values())
        and not state["mdp"]["missing_symbols"]
        and all(state["tasks"].get(t) for t in TASK_IDS)
    )


def do_apply(state: dict) -> int:
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = BACKUP_ROOT / stamp
    backup.mkdir(parents=True, exist_ok=True)
    changed: list[Path] = []
    for path in (LIVE_MDP, LIVE_INIT, DST_CFG):
        if path.exists():
            shutil.copy2(path, backup / path.name)
            changed.append(path)
    try:
        if not VENDOR_CFG.exists():
            raise SystemExit(f"missing source: {VENDOR_CFG}")
        DST_CFG.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(VENDOR_CFG, DST_CFG)
        print(f"copied  {DST_CFG.relative_to(ROOT)}")

        live_text = LIVE_MDP.read_text(encoding="utf-8")
        if MARK_MDP not in live_text:
            want = top_level_symbols(SRC_MDP.read_text(encoding="utf-8"))
            have = top_level_symbols(live_text)
            missing = [(n, want[n]) for n in DANCE_SYMBOLS if n not in have]
            if not missing:
                raise SystemExit("no missing dance symbols; refusing ambiguous install")
            block = (
                "\n\n" + MARK_MDP + "\n"
                + "# Appended verbatim from Ley-WL/microduck-rl@4a4a34a so local\n"
                + "# JoySmoothPD / P6 Running patches stay intact. Do not hand-edit.\n"
                + "\n\n\n".join(s for _, s in missing)
                + "\n# <<< training_ready: dance10 mdp symbols <<<\n"
            )
            new_text = live_text.rstrip() + block
            ast.parse(new_text)
            LIVE_MDP.write_text(new_text, encoding="utf-8")
            print(f"appended {len(missing)} dance symbols to mdp.py")

        init_text = LIVE_INIT.read_text(encoding="utf-8")
        if MARK_INIT not in init_text:
            LIVE_INIT.write_text(
                init_text.rstrip() + "\n\n" + REGISTER_BLOCK, encoding="utf-8"
            )
            print(f"registered {len(TASK_IDS)} dance tasks")

        after = report()
        if not ready(after):
            raise SystemExit("post-install verification FAILED: " + json.dumps(after, ensure_ascii=False))
        manifest = {
            "stamp": stamp,
            "backup_dir": str(backup.relative_to(ROOT)).replace("\\", "/"),
            "sha16_after": {str(p.relative_to(ROOT)): sha16(p) for p in changed},
            "state": after,
        }
        (ROOT / "out" / "training_ready" / f"install_p6a_{stamp}.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"OK; backup at {backup}")
        return 0
    except BaseException as e:  # noqa: BLE001
        print(f"FAILED ({type(e).__name__}: {e}); rolling back", file=sys.stderr)
        for path in changed:
            src = backup / path.name
            if src.exists():
                shutil.copy2(src, path)
            elif path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass
        return 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()
    state = report()
    print(json.dumps(state, indent=2, ensure_ascii=False))
    if args.verify_only:
        return 0 if all(state["tasks"].get(t) for t in TASK_IDS) else 1
    if args.apply:
        return do_apply(state)
    return 0 if ready(state) else 1


if __name__ == "__main__":
    sys.exit(main())
