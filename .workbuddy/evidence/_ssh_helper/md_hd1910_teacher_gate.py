#!/usr/bin/env python3
"""Hard gate for HD-1910-C001 65D/15D teacher checkpoints (no XL330 allowed).

First-hand contract:
  - duck-ipc-proto/src/lib.rs:747-757 -> POLICY_MOUTH_OBS_LEN=65, POLICY_MOUTH_ACTION_LEN=15
    (official XL330 legacy pair is 61/14 at :739-741, NOT for this board).
  - HD-1910-C001 kp_fw=8.0 + official_m6_stslaw.json; XL330/BAM kp_fw=200 is invalid
    (docs/active/microduck-65D多地形坑清单与修复判决-2026-12-23.md).
  - Official HF/wandb teachers 69u48n8l / 441tzs6d are 61D/14D XL330 (verified by
    actor_state_dict), excluded by user ruling 2026-12-23 "XL330不能用，需要改成hd1910".

Usage:
  python md_hd1910_teacher_gate.py --selftest
  python md_hd1910_teacher_gate.py --ckpt <model_XXXX.pt> [--run-dir <run_dir>] [--json]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

EXPECTED_OBS = 65
EXPECTED_ACT = 15
EXPECTED_KP = 8.0
XL330_MARKERS = ("pollen-robotics/microduck-training", "pollen-robotics/mjlab_microduck",
                 "xl330", "bam", "kp_fw=200")


def check_sd(sd: dict) -> dict:
    """Pure shape check on an actor_state_dict; stdlib-only so selftest needs no torch."""
    w = sd.get("mlp.0.weight")
    std = sd.get("distribution.std_param")
    mean = sd.get("obs_normalizer._mean")
    obs = int(w.shape[1]) if hasattr(w, "shape") and len(w.shape) >= 2 else None
    act = int(std.shape[0]) if hasattr(std, "shape") and len(std.shape) >= 1 else None
    norm = int(mean.shape[1]) if hasattr(mean, "shape") and len(mean.shape) >= 2 else None
    reasons = []
    if obs != EXPECTED_OBS:
        reasons.append(f"OBS_LEN_{obs}_EXPECTED_{EXPECTED_OBS}")
    if act != EXPECTED_ACT:
        reasons.append(f"ACTION_LEN_{act}_EXPECTED_{EXPECTED_ACT}")
    if norm is not None and norm != EXPECTED_OBS:
        reasons.append(f"NORMALIZER_LEN_{norm}_EXPECTED_{EXPECTED_OBS}")
    if obs == 61 and act == 14:
        reasons.append("NOT_FOR_THIS_BOARD_XL330")
    return {"ok": not reasons, "obs": obs, "act": act, "obs_normalizer": norm,
            "reasons": reasons,
            "verdict": "FOR_THIS_BOARD_HD1910_65D" if not reasons else "NOT_FOR_THIS_BOARD"}


def check_run_dir(run_dir: Path) -> dict:
    """Cross-check effective plant from the training run's env.yaml."""
    env = run_dir / "params" / "env.yaml"
    if not env.is_file():
        return {"ok": False, "reasons": ["NO_EFFECTIVE_ENV_YAML"]}
    text = env.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^\s*kp_fw:\s*([0-9.]+)", text, re.M)
    kp = float(m.group(1)) if m else None
    jp = re.search(r"^\s*json_path:\s*(\S+)", text, re.M)
    json_path = jp.group(1) if jp else None
    mn = re.search(r"^\s*motor_name:\s*(\S+)", text, re.M)
    motor_name = mn.group(1) if mn else None
    reasons = []
    if kp != EXPECTED_KP:
        reasons.append(f"KP_FW_{kp}_EXPECTED_{EXPECTED_KP}")
    if json_path and "hd1910" not in json_path.lower():
        reasons.append(f"WRONG_MOTOR_JSON_{json_path}")
    if motor_name and motor_name.lower() not in ("null", "none", "hd1910-c001"):
        reasons.append(f"WRONG_MOTOR_NAME_{motor_name}")
    return {"ok": not reasons, "kp_fw": kp, "json_path": json_path,
            "motor_name": motor_name, "reasons": reasons}


def check_spec(spec: str) -> dict:
    """Reject any official XL330 HF/wandb teacher spec string."""
    low = str(spec).lower()
    hits = [m for m in XL330_MARKERS if m in low]
    return {"ok": not hits, "reasons": ["NOT_FOR_THIS_BOARD_XL330"] + hits if hits else []}


def load_sd(path: Path) -> dict:
    import torch
    ck = torch.load(path, map_location="cpu", weights_only=False)
    return ck.get("actor_state_dict", ck)


def selftest() -> bool:
    class S:
        def __init__(self, *shape):
            self.shape = shape

    hd = {"mlp.0.weight": S(512, 65), "distribution.std_param": S(15),
          "obs_normalizer._mean": S(1, 65)}
    xl = {"mlp.0.weight": S(512, 61), "distribution.std_param": S(14),
          "obs_normalizer._mean": S(1, 61)}
    checks = [
        ("hd1910_65_15_pass", check_sd(hd)["ok"]),
        ("xl330_61_14_rejected", not check_sd(xl)["ok"] and "NOT_FOR_THIS_BOARD_XL330" in check_sd(xl)["reasons"]),
        ("wrong_obs_rejected", not check_sd({"mlp.0.weight": S(512, 64), "distribution.std_param": S(15)})["ok"]),
        ("wrong_act_rejected", not check_sd({"mlp.0.weight": S(512, 65), "distribution.std_param": S(14)})["ok"]),
        ("hf_xl330_spec_rejected", not check_spec("hf://pollen-robotics/microduck-training/bundles/microduck_stand/69u48n8l_9750")["ok"]),
        ("wandb_xl330_spec_rejected", not check_spec("pollen-robotics/mjlab_microduck/441tzs6d")["ok"]),
        ("local_hd1910_spec_ok", check_spec("E:/work/hd1910/model_6500.pt")["ok"]),
    ]
    for name, ok in checks:
        print(("[PASS] " if ok else "[FAIL] ") + name)
    print("SELFTEST %d/%d %s" % (sum(1 for _, ok in checks if ok), len(checks),
                                 "ALL_PASS" if all(ok for _, ok in checks) else "FAIL"))
    return all(ok for _, ok in checks)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--ckpt", help="local HD-1910 65D/15D .pt checkpoint")
    ap.add_argument("--run-dir", help="training run dir with params/env.yaml")
    ap.add_argument("--spec", help="hf:// or wandb teacher spec to check")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return 0 if selftest() else 1
    out = {"verdict": "NOT_FOR_THIS_BOARD", "ok": False, "reasons": []}
    if a.spec is not None:
        r = check_spec(a.spec)
        out["spec_check"] = r
        out["reasons"] += r["reasons"]
    if a.ckpt:
        p = Path(a.ckpt)
        if not p.is_file():
            out["reasons"].append("CKPT_NOT_FOUND")
        else:
            out["sd_check"] = check_sd(load_sd(p))
            out["reasons"] += out["sd_check"]["reasons"]
    if a.run_dir:
        out["run_check"] = check_run_dir(Path(a.run_dir))
        out["reasons"] += out["run_check"]["reasons"]
    out["reasons"] = sorted(set(out["reasons"]))
    out["ok"] = not out["reasons"]
    if out["ok"]:
        out["verdict"] = "FOR_THIS_BOARD_HD1910_65D"
    print(json.dumps(out, ensure_ascii=False, indent=2) if a.json else
          f"{out['verdict']} reasons={out['reasons']}")
    return 0 if out["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
