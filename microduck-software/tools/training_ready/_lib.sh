#!/usr/bin/env bash
# Shared preflight helpers. Source-only: this file never starts training.
# All checks are read-only except writing a runmeta JSON under out/training_ready/.
set -uo pipefail

TR_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TR_PY="$TR_ROOT/.venv-mjlab/Scripts/python.exe"
TR_TRAIN="$TR_ROOT/.venv-mjlab/Scripts/train.exe"
TR_OUT="$TR_ROOT/out/training_ready"
mkdir -p "$TR_OUT"

# Launchers use repo-relative paths (tools/..., .upstream/...). Sourcing this
# file from ANY cwd (e.g. the project root, as the toolbox describe command
# prints) must not break those paths. Do NOT print here: eval_ready.sh captures
# stdout in `run` and callers parse describe/selftest output.
if [ "$(pwd -P)" != "$TR_ROOT" ]; then
  cd "$TR_ROOT" || { echo "[_lib] cannot cd to $TR_ROOT" >&2; exit 1; }
fi

# Refuse to launch unless the plant really is hd1910 official M6 at kp_fw=8.
# Do not "fix" this by switching plant implicitly: switching plant is a
# separate, deliberate decision (see tools/hd1910/apply_to_live.py).
tr_preflight() {
  cd "$TR_ROOT" || return 1
  export MUJOCO_GL=glfw
  if [ -z "${CUDA_VISIBLE_DEVICES:-}" ]; then
    unset CUDA_VISIBLE_DEVICES || true
  fi

  echo "[preflight] plant gate (need detected=hd1910_kp8, kp_fw=8.0)"
  "$TR_PY" - <<'PYEOF' || return 1
import json
import subprocess
import sys

out = subprocess.check_output(
    [sys.executable, "tools/hd1910/apply_to_live.py", "--check", "--json"],
    text=True,
)
d = json.loads(out)
got = (d.get("detected"), d.get("kp_fw"))
print(
    f"[preflight] detected={got[0]} kp_fw={got[1]} "
    f"delay_ms={d.get('delay_ms')} live_sha16={d.get('sha16')}"
)
if got != ("hd1910_kp8", 8.0):
    print(
        "[preflight] FAIL: wrong plant. To switch deliberately run:",
        file=sys.stderr,
    )
    print(
        "  .venv-mjlab/Scripts/python.exe "
        "tools/hd1910/apply_to_live.py --plant hd1910_kp8",
        file=sys.stderr,
    )
    sys.exit(1)
print("[preflight] plant gate OK")
PYEOF

  "$TR_PY" -c "import torch; assert torch.cuda.is_available(), 'CUDA unavailable'; print('[preflight] device', torch.cuda.get_device_name(0))" || return 1
}

# Verify a registered task actually builds its env cfg. This is used instead
# of `train <task> --help` because tyro's help formatter currently crashes on
# Roulade's symmetry_cfg default (AssertionError in str_from_instance), even
# though the task itself loads fine.
tr_task_check() {
  local task="${1:?task id required}"
  cd "$TR_ROOT" || return 1
  "$TR_PY" - "$task" <<'PYEOF' || return 1
import sys

import mjlab_microduck.tasks  # noqa: F401  (populates the registry)
from mjlab.tasks.registry import load_env_cfg

name = sys.argv[1]
try:
    cfg = load_env_cfg(name)
except BaseException as e:  # tyro/registry can raise SystemExit too
    print(f"[preflight] task {name} NOT loadable: {type(e).__name__}: {e}", file=sys.stderr)
    sys.exit(1)
print(f"[preflight] task {name} loadable (num_envs={cfg.scene.num_envs})")
PYEOF
}

# Freeze everything that changes the meaning of a checkpoint into one JSON.
tr_write_meta() {
  local run="$1" task="$2" envs="$3" iters="$4" seed="$5" extra="$6" warm="$7"
  cd "$TR_ROOT" || return 1
  "$TR_PY" - "$run" "$task" "$envs" "$iters" "$seed" "$extra" "$warm" <<'PYEOF'
import datetime
import hashlib
import json
import pathlib
import subprocess
import sys

run, task, envs, iters, seed, extra, warm = sys.argv[1:8]
root = pathlib.Path(".")


def sha16(rel):
    p = root / rel
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.exists() else None


meta = {
    "run": run,
    "task": task,
    "envs": int(envs),
    "iters": int(iters),
    "seed": int(seed),
    "created": datetime.datetime.now().isoformat(timespec="seconds"),
    "plant_claim": "hd1910_kp8 / kp_fw=8.0",
    "extra_args": extra,
    "warm_checkpoint": warm or None,
    "warm_start_env": "MICRODUCK_WARM_START=1" if warm else "0",
    "sha16": {
        "mdp": sha16(".venv-mjlab/Lib/site-packages/mjlab_microduck/tasks/mdp.py"),
        "tasks_init": sha16(".venv-mjlab/Lib/site-packages/mjlab_microduck/tasks/__init__.py"),
        "live_constants": sha16(
            ".venv-mjlab/Lib/site-packages/mjlab_microduck/robot/microduck_constants.py"
        ),
    },
    "git_head": subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True
    ).stdout.strip(),
}
p = root / "out" / "training_ready" / f"runmeta_{run}.json"
p.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"[meta] {p}")
PYEOF
}
