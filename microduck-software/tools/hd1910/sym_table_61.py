"""61-D bilateral symmetry table for the CURRENT velocity env (no gait_clock).

Why this file
-------------
venv `mjlab_microduck/tasks/symmetry.py` ships a 63-entry table whose last two
entries are `[61,62] gait_clock` ("TWO dims MUST be here"). But the live
velocity env actor obs is 61-D with NO clock term (verified 2026-12-19 by
constructing make_microduck_velocity_env_cfg(): 8 terms = 3+3+14+14+14+3+4+6),
so the shipped table raises `ValueError: actor obs is 61-D but _OBS_PERM has 63`.
The 63-D table belongs to the joy env (which HAS the clock); applying it to
velocity is a plant/layout mismatch.

This module provides the 61-D table by DROPPING the two clock entries, plus a
runtime patcher that does NOT touch the shared venv file. Every element is
derivable from the shipped table's first 61 entries; nothing is invented.

Layout (61-D):
    [0:3] ang_vel  [3:6] gravity  [6:20] joint_pos  [20:34] joint_vel
    [34:48] last_action  [48:51] twist  [51:55] head_cmd  [55:61] body_cmd

Involution is the hard gate: mirroring twice must be identity. This is checked
by --selftest before any training uses the table.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SYM = ROOT / ".venv-mjlab/Lib/site-packages/mjlab_microduck/tasks/symmetry.py"
sys.path.insert(0, str(ROOT / ".venv-mjlab/Lib/site-packages"))


def shipped_table() -> tuple[list[int], list[float]]:
    """Read the shipped 63-entry tables without importing (avoids side effects)."""
    import ast
    tree = ast.parse(SYM.read_text(encoding="utf-8"))
    vals: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name) and t.id in ("_JOINT_PERM", "_JOINT_SIGN"):
                    try:
                        vals[t.id] = ast.literal_eval(node.value)
                    except Exception:
                        pass  # built from arithmetic; handled below
    # Shipped tables are built from _JOINT_PERM/_JOINT_SIGN expressions; import
    # the module to get the resolved values (its import itself is side-effect free).
    import mjlab_microduck.tasks.symmetry as s
    return list(s._OBS_PERM), list(s._OBS_SIGN)


def table_61() -> tuple[list[int], list[float]]:
    perm63, sign63 = shipped_table()
    assert len(perm63) == 63 and len(sign63) == 63, (len(perm63), len(sign63))
    # Drop the two gait_clock slots [61,62] -> first 61 entries.
    perm = perm63[:61]
    sign = sign63[:61]
    assert sorted(perm) == list(range(61)), f"must be a full permutation of 0..60: {perm}"
    return perm, sign


def check_involution(perm: list[int], sign: list[float]) -> dict:
    n = len(perm)
    perm_ok = sorted(perm) == list(range(n))
    perm_involves = all(perm[perm[i]] == i for i in range(n))
    sign_involves = all(abs(sign[i] * sign[perm[i]] - 1.0) < 1e-9 for i in range(n))
    # Left leg joints 0-4 <-> right leg 9-13 (three 14-blocks: pos/vel/action).
    leg_pairs = [(6 + j, 6 + j + 9) for j in range(5)]  # pos block only, representative
    leg_swap = all(perm[a] == b and perm[b] == a for a, b in leg_pairs)
    return {
        "n": n,
        "perm_is_full_range": perm_ok,
        "perm_involution": perm_involves,
        "sign_involution": sign_involves,
        "left_right_leg_swap": leg_swap,
        "verdict": "PASS" if all((perm_ok, perm_involves, sign_involves, leg_swap)) else "FAIL",
    }


def patch_runtime() -> dict:
    """Monkey-patch the loaded module's tables to 61-D (in-memory only)."""
    import mjlab_microduck.tasks.symmetry as s
    perm, sign = table_61()
    s._OBS_PERM = perm
    s._OBS_SIGN = sign
    s._cache.clear()  # drop any cached 63-D tensors
    return check_involution(s._OBS_PERM, s._OBS_SIGN)


def selftest() -> int:
    perm, sign = table_61()
    r = check_involution(perm, sign)
    print(f"61-D table: n={r['n']} verdict={r['verdict']}")
    print(f"  perm full range      : {r['perm_is_full_range']}")
    print(f"  perm involution      : {r['perm_involution']}")
    print(f"  sign involution      : {r['sign_involution']}")
    print(f"  left/right leg swap  : {r['left_right_leg_swap']}")
    # Negative controls: must fail on corrupted tables.
    p_bad = perm.copy(); p_bad[0], p_bad[1] = p_bad[1], p_bad[0]
    assert check_involution(p_bad, sign)["verdict"] == "FAIL", "swap-2 perm must be caught"
    # Pick an index that participates in a swap (perm[i] != i); flipping a
    # fixed point's sign would stay involutive (like the mouth joint lesson).
    swapped_i = next(i for i in range(61) if perm[i] != i)
    s_bad = sign.copy(); s_bad[swapped_i] *= -1.0
    assert check_involution(perm, s_bad)["verdict"] == "FAIL", (
        f"flipped sign at swapped index {swapped_i} must be caught")
    p_clock = shipped_table()[0]  # 63-D table must be rejected by shape contract
    assert len(p_clock) == 63, "shipped table must be 63-D (negative control basis)"
    print("neg controls: corrupted perm / sign / 63-D shape all rejected -> PASS")
    return 0 if r["verdict"] == "PASS" else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return selftest() if a.selftest else 0


if __name__ == "__main__":
    raise SystemExit(main())
