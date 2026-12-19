#!/usr/bin/env python
# SPDX-License-Identifier: Apache-2.0
"""Install playground P6 tasks (Running / RunningFlight / LongJump) into the live package.

Why this exists
---------------
The live ``.venv-mjlab`` package registers VelStand / BallKick / Spin /
Swizzle / Roulade, but NOT the playground-only Running and LongJump tasks.
Their cfg files sit in ``.upstream/playground/src`` and depend on:
  * three extra modules (long_jump_mdp, bounded_actions, long_jump_robot),
  * eight top-level mdp symbols that the live mdp.py does not have,
  * three extra register_mjlab_task calls.

This script does NOT overwrite the live mdp.py wholesale: the live copy carries
local JoySmoothPD patches that the playground copy lacks. It appends only the
missing top-level symbols, keeps a timestamped backup, verifies that all three
task ids build an env cfg after installation, and rolls back on failure.

Usage:
  .venv-mjlab/Scripts/python.exe tools/training_ready/install_p6_tasks.py           # read-only check
  .venv-mjlab/Scripts/python.exe tools/training_ready/install_p6_tasks.py --apply   # install
  .venv-mjlab/Scripts/python.exe tools/training_ready/install_p6_tasks.py --verify-only

Nothing here writes to the robot, sends intent/torque, or starts training.
"""
from __future__ import annotations

import argparse
import ast
import datetime
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # microduck-software/
LIVE = ROOT / ".venv-mjlab" / "Lib" / "site-packages" / "mjlab_microduck"
PG = ROOT / ".upstream" / "playground" / "src" / "mjlab_microduck"
BACKUP_ROOT = ROOT / "out" / "training_ready" / "backup"

LIVE_MDP = LIVE / "tasks" / "mdp.py"
LIVE_INIT = LIVE / "tasks" / "__init__.py"
PG_MDP = PG / "tasks" / "mdp.py"

COPY_PAIRS = [
    (PG / "tasks" / "microduck_running_env_cfg.py", LIVE / "tasks" / "microduck_running_env_cfg.py"),
    (PG / "tasks" / "microduck_long_jump_env_cfg.py", LIVE / "tasks" / "microduck_long_jump_env_cfg.py"),
    (PG / "tasks" / "long_jump_mdp.py", LIVE / "tasks" / "long_jump_mdp.py"),
    (PG / "tasks" / "bounded_actions.py", LIVE / "tasks" / "bounded_actions.py"),
    (PG / "robot" / "long_jump_robot.py", LIVE / "robot" / "long_jump_robot.py"),
]

TASK_IDS = [
    "Mjlab-Running-Flat-MicroDuck",
    "Mjlab-RunningFlight-Flat-MicroDuck",
    "Mjlab-LongJump-MicroDuck",
]

MDP_MARK = "# >>> training_ready: symbols from playground mdp.py >>>"
INIT_MARK = "# >>> training_ready P6 tasks >>>"

# Running's cfg references these symbols directly; the rest of the missing
# playground symbols are helpers they call. Reporting the direct ones makes
# the check output readable; installation appends every missing top-level
# function/class from playground.
RUNNING_DIRECT_SYMBOLS = [
    "SpawnHeadingVelocityCommandCfg",
    "running_command_ranges_curriculum",
    "running_flight_event",
    "running_forward_progress",
    "running_planar_drift_cost",
]

REGISTER_BLOCK = '''
# >>> training_ready P6 tasks >>>
from mjlab_microduck.tasks.microduck_running_env_cfg import (
    make_microduck_running_env_cfg,
    MicroduckRunningFlightRlCfg,
    MicroduckRunningRlCfg,
)
from mjlab_microduck.tasks.microduck_long_jump_env_cfg import (
    make_microduck_long_jump_env_cfg,
    MicroduckLongJumpRlCfg,
)

register_mjlab_task(
    task_id="Mjlab-Running-Flat-MicroDuck",
    env_cfg=make_microduck_running_env_cfg(),
    play_env_cfg=make_microduck_running_env_cfg(play=True),
    rl_cfg=MicroduckRunningRlCfg,
    runner_cls=MicroduckOnPolicyRunner,
)
register_mjlab_task(
    task_id="Mjlab-RunningFlight-Flat-MicroDuck",
    env_cfg=make_microduck_running_env_cfg(flight_reward_weight=1.5),
    play_env_cfg=make_microduck_running_env_cfg(play=True, flight_reward_weight=1.5),
    rl_cfg=MicroduckRunningFlightRlCfg,
    runner_cls=MicroduckOnPolicyRunner,
)
register_mjlab_task(
    task_id="Mjlab-LongJump-MicroDuck",
    env_cfg=make_microduck_long_jump_env_cfg(),
    play_env_cfg=make_microduck_long_jump_env_cfg(play=True),
    rl_cfg=MicroduckLongJumpRlCfg,
    runner_cls=MicroduckOnPolicyRunner,
)
# <<< training_ready P6 tasks <<<
'''


def top_level_symbols(src: str) -> dict[str, str]:
    tree = ast.parse(src)
    out: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            segment = ast.get_source_segment(src, node)
            if segment is not None:
                out[node.name] = segment
    return out


def top_level_names(src: str) -> set[str]:
    """Every name bound at module level: defs, classes, assignments, imports."""
    tree = ast.parse(src)
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[0])
    return names


def missing_imports(pg_src: str, live_names: set[str]) -> list[str]:
    """Top-level imports binding a name the live module lacks.

    Needed because some appended functions use aliases (e.g.
    ``from types import SimpleNamespace as _WSimpleNamespace``) in annotations
    evaluated at def time. Appending those imports first avoids NameError.
    ``from __future__`` imports are never moved.
    """
    tree = ast.parse(pg_src)
    out: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            bound = [a.asname or a.name.split(".")[0] for a in node.names]
            if any(n not in live_names for n in bound):
                segment = ast.get_source_segment(pg_src, node)
                if segment is not None:
                    out.append(segment)
    return out


def sha16(path: Path) -> str | None:
    if not path.exists():
        return None
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def report() -> dict:
    state: dict = {"copy_pairs": [], "mdp": {}, "init": {}, "tasks": {}}
    for src, dst in COPY_PAIRS:
        state["copy_pairs"].append(
            {
                "src": str(src.relative_to(ROOT)).replace("\\", "/"),
                "src_exists": src.exists(),
                "dst": str(dst.relative_to(ROOT)).replace("\\", "/"),
                "dst_exists": dst.exists(),
                "sha16": sha16(dst),
            }
        )
    if PG_MDP.exists() and LIVE_MDP.exists():
        live_syms = top_level_symbols(LIVE_MDP.read_text(encoding="utf-8"))
        pg_syms = top_level_symbols(PG_MDP.read_text(encoding="utf-8"))
        missing = [n for n in pg_syms if n not in live_syms]
        state["mdp"] = {
            "live_count": len(live_syms),
            "playground_count": len(pg_syms),
            "missing_count": len(missing),
            "missing_symbols": missing,
            "running_direct_missing": [n for n in RUNNING_DIRECT_SYMBOLS if n in missing],
            "missing_top_level_imports": missing_imports(
                PG_MDP.read_text(encoding="utf-8"),
                top_level_names(LIVE_MDP.read_text(encoding="utf-8")),
            ),
            "append_marker_present": MDP_MARK in LIVE_MDP.read_text(encoding="utf-8"),
        }
    init_text = LIVE_INIT.read_text(encoding="utf-8") if LIVE_INIT.exists() else ""
    state["init"] = {
        "register_marker_present": INIT_MARK in init_text,
        "task_ids_present": {t: (f'"{t}"' in init_text) for t in TASK_IDS},
    }

    py = ROOT / ".venv-mjlab" / "Scripts" / "python.exe"
    probe = (
        "import mjlab_microduck.tasks; "
        "from mjlab.tasks.registry import load_env_cfg; "
        "import sys; "
        "names=sys.argv[1:]; "
        "out=[]; "
        "\nfor n in names:\n"
        " try:\n"
        "  load_env_cfg(n); out.append((n, True, ''))\n"
        " except BaseException as e:\n"
        "  out.append((n, False, f'{type(e).__name__}: {e}'))\n"
        "print(__import__('json').dumps(out))"
    )
    try:
        cp = subprocess.run(
            [str(py), "-c", probe, *TASK_IDS],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if cp.returncode == 0:
            state["tasks"] = {
                n: ok for n, ok, _ in json.loads(cp.stdout.strip().splitlines()[-1])
            }
        else:
            state["tasks"] = {"probe_error": cp.stderr[-600:]}
    except BaseException as e:  # noqa: BLE001
        state["tasks"] = {"probe_error": f"{type(e).__name__}: {e}"}
    return state


def ready(state: dict) -> bool:
    if any(not p["src_exists"] for p in state["copy_pairs"]):
        return False
    if state.get("mdp", {}).get("running_direct_missing"):
        return False
    if not all(state.get("tasks", {}).get(t) for t in TASK_IDS):
        return False
    return True


def do_apply(state: dict) -> int:
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = BACKUP_ROOT / stamp
    backup.mkdir(parents=True, exist_ok=True)
    changed: list[Path] = []
    for path in [LIVE_MDP, LIVE_INIT]:
        if path.exists():
            shutil.copy2(path, backup / path.name)
            changed.append(path)
    for _, dst in COPY_PAIRS:
        if dst.exists():
            shutil.copy2(dst, backup / dst.name)
            changed.append(dst)

    try:
        for src, dst in COPY_PAIRS:
            if not src.exists():
                raise SystemExit(f"missing source: {src}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            print(f"copied  {dst.relative_to(ROOT)}")

        live_text = LIVE_MDP.read_text(encoding="utf-8")
        if MDP_MARK not in live_text:
            live_syms = top_level_symbols(live_text)
            pg_syms = top_level_symbols(PG_MDP.read_text(encoding="utf-8"))
            missing = [(n, s) for n, s in pg_syms.items() if n not in live_syms]
            if not missing:
                raise SystemExit("no missing mdp symbols; refusing ambiguous install")
            imports = missing_imports(
                PG_MDP.read_text(encoding="utf-8"), top_level_names(live_text)
            )
            block = (
                "\n\n" + MDP_MARK + "\n"
                + "# Appended verbatim from .upstream/playground mdp.py so the local\n"
                + "# JoySmoothPD patches in this file stay intact. Do not hand-edit.\n"
                + "# Imports first: appended defs evaluate annotations at definition time.\n"
                + "\n".join(imports)
                + "\n\n\n"
                + "\n\n\n".join(s for _, s in missing)
                + "\n# <<< training_ready: symbols from playground mdp.py <<<\n"
            )
            new_text = live_text.rstrip() + block
            ast.parse(new_text)  # syntax gate before writing
            LIVE_MDP.write_text(new_text, encoding="utf-8")
            print(f"appended {len(missing)} top-level symbols to {LIVE_MDP.relative_to(ROOT)}")

        init_text = LIVE_INIT.read_text(encoding="utf-8")
        if INIT_MARK not in init_text:
            LIVE_INIT.write_text(
                init_text.rstrip() + "\n\n" + REGISTER_BLOCK, encoding="utf-8"
            )
            print(f"registered 3 tasks in {LIVE_INIT.relative_to(ROOT)}")

        after = report()
        if not ready(after):
            raise SystemExit(
                "post-install verification FAILED: " + json.dumps(after, ensure_ascii=False)
            )
        manifest = {
            "stamp": stamp,
            "backup_dir": str(backup.relative_to(ROOT)).replace("\\", "/"),
            "sha16_after": {str(p.relative_to(ROOT)): sha16(p) for p in changed},
            "state": after,
        }
        (ROOT / "out" / "training_ready" / f"install_p6_{stamp}.json").write_text(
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
        for _, dst in COPY_PAIRS:
            if not (backup / dst.name).exists() and dst.exists():
                try:
                    dst.unlink()
                except OSError:
                    pass
        return 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="install into live package")
    ap.add_argument("--verify-only", action="store_true", help="re-check task ids only")
    args = ap.parse_args()
    state = report()
    print(json.dumps(state, indent=2, ensure_ascii=False))
    if args.verify_only:
        return 0 if all(state.get("tasks", {}).get(t) for t in TASK_IDS) else 1
    if args.apply:
        return do_apply(state)
    return 0 if ready(state) else 1


if __name__ == "__main__":
    sys.exit(main())
