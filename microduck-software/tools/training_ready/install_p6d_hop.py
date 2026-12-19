#!/usr/bin/env python
# SPDX-License-Identifier: Apache-2.0
"""Install P6d Happy-Hop style tasks into the live package (backup/rollback).

Upstream: chenp9527/microduck-jump@ace589eadd1be6aed4e39a27d8bd8e275b2b9cfe.
Its env_cfg / hop_mdp / eval are copied verbatim; its ``best_jump_policy.pt``
and ``policy.onnx`` are NOT copied and are never used as HD1910 warm-start.
The 35-mm HD1910 variant lives in our vendor cfg and is the task the launcher
trains by default. The upstream id is registered too, for matched comparison.

Usage:
  .venv-mjlab/Scripts/python.exe tools/training_ready/install_p6d_hop.py
  .venv-mjlab/Scripts/python.exe tools/training_ready/install_p6d_hop.py --apply
  .venv-mjlab/Scripts/python.exe tools/training_ready/install_p6d_hop.py --verify-only

No robot writes, no intent/torque, no training launch.
"""
from __future__ import annotations

import argparse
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
LIVE_INIT = TASKS / "__init__.py"
SRC_TASKS = (
    ROOT.parent
    / ".upstream"
    / "chenp9527-microduck-jump-ace589e"
    / "src"
    / "mjlab_microduck"
    / "tasks"
)
VENDOR_CFG = ROOT / "tools" / "training_ready" / "vendor" / "microduck_hd1910_hop_env_cfg.py"
BACKUP_ROOT = ROOT / "out" / "training_ready" / "backup"

COPY_PAIRS = [
    (SRC_TASKS / "hop_mdp.py", TASKS / "hop_mdp.py"),
    (SRC_TASKS / "microduck_hop_env_cfg.py", TASKS / "microduck_hop_env_cfg.py"),
    (VENDOR_CFG, TASKS / "microduck_hd1910_hop_env_cfg.py"),
]
TASK_IDS = [
    "Mjlab-Hop-Flat-MicroDuck",
    "Mjlab-HD1910HappyHop-Flat-MicroDuck",
]
MARK_INIT = "# >>> training_ready P6d hop tasks >>>"

REGISTER_BLOCK = '''
# >>> training_ready P6d hop tasks >>>
from mjlab_microduck.tasks.microduck_hop_env_cfg import (
    make_microduck_hop_env_cfg,
    MicroduckHopRlCfg,
)
from mjlab_microduck.tasks.microduck_hd1910_hop_env_cfg import (
    make_microduck_hd1910_hop_env_cfg,
    HD1910HappyHopRlCfg,
)

register_mjlab_task(
    task_id="Mjlab-Hop-Flat-MicroDuck",
    env_cfg=make_microduck_hop_env_cfg(),
    play_env_cfg=make_microduck_hop_env_cfg(play=True),
    rl_cfg=MicroduckHopRlCfg,
    runner_cls=MicroduckOnPolicyRunner,
)
register_mjlab_task(
    task_id="Mjlab-HD1910HappyHop-Flat-MicroDuck",
    env_cfg=make_microduck_hd1910_hop_env_cfg(),
    play_env_cfg=make_microduck_hd1910_hop_env_cfg(play=True),
    rl_cfg=HD1910HappyHopRlCfg,
    runner_cls=MicroduckOnPolicyRunner,
)
# <<< training_ready P6d hop tasks <<<
'''


def sha16(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def rel(path: Path) -> str:
    """Display path relative to either repo root (upstream sources live outside)."""
    try:
        return str(path.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return "../" + str(path.relative_to(ROOT.parent)).replace("\\", "/")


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
    init_text = LIVE_INIT.read_text(encoding="utf-8") if LIVE_INIT.exists() else ""
    return {
        "copy_pairs": [
            {
                "src": rel(src),
                "src_exists": src.exists(),
                "dst": rel(dst),
                "dst_exists": dst.exists(),
                "sha16": sha16(dst),
            }
            for src, dst in COPY_PAIRS
        ],
        "init": {
            "marker_present": MARK_INIT in init_text,
            "task_ids_present": {t: (f'"{t}"' in init_text) for t in TASK_IDS},
        },
        "tasks": probe_tasks(),
    }


def ready(state: dict) -> bool:
    return (
        all(p["src_exists"] for p in state["copy_pairs"])
        and all(state["tasks"].get(t) for t in TASK_IDS)
    )


def do_apply(state: dict) -> int:
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = BACKUP_ROOT / stamp
    backup.mkdir(parents=True, exist_ok=True)
    changed: list[Path] = []
    for path in [LIVE_INIT, *(dst for _, dst in COPY_PAIRS)]:
        if path.exists():
            shutil.copy2(path, backup / path.name)
            changed.append(path)
    try:
        for src, dst in COPY_PAIRS:
            if not src.exists():
                raise SystemExit(f"missing source: {src}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            print(f"copied  {dst.relative_to(ROOT)}")

        init_text = LIVE_INIT.read_text(encoding="utf-8")
        if MARK_INIT not in init_text:
            LIVE_INIT.write_text(
                init_text.rstrip() + "\n\n" + REGISTER_BLOCK, encoding="utf-8"
            )
            print(f"registered {len(TASK_IDS)} hop tasks")

        after = report()
        if not ready(after):
            raise SystemExit("post-install verification FAILED: " + json.dumps(after, ensure_ascii=False))
        manifest = {
            "stamp": stamp,
            "backup_dir": str(backup.relative_to(ROOT)).replace("\\", "/"),
            "sha16_after": {str(p.relative_to(ROOT)): sha16(p) for p in changed},
            "state": after,
        }
        (ROOT / "out" / "training_ready" / f"install_p6d_{stamp}.json").write_text(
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
