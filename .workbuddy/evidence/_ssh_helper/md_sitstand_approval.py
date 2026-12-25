#!/usr/bin/env python3
"""Pre-registered, fail-closed approval gate for a HD-1910 65D sitstand policy SHA.

Closes the `NO_APPROVED_SITSTAND_SHA` link between G5 bench evidence and
`probe_sit_backfall_id30.py --sitstand-model <approved_sha>` / board sitstand slot.

A candidate ONNX is approved only when ALL of:
  1. same-instrument G5 bench log (sitstand_bench.py, 256 envs) parses cleanly;
  2. every pre-registered physical gate is met (sit, rise, head_stand, tip);
  3. ONNX I/O is exactly [1, 65] -> [1, 15] (HD-1910 native, not 14-joint replica);
  4. with --board-check, the exact sha16 of the candidate ONNX is in service in
     /etc/robot/feetech-ft5/robotd.toml and `robotctl autonomous` is off.

No RPC writes, no policy deployment, no board file modification.
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parent

# Pre-registered before seeing any S4f result; derived from S4e baseline
# (g5_bench_s4e_sitstand.log: sit 93/9, rise 0/0, head_stand fell 1, tip rec 87).
# The binding gate is rise_standing_min=70: every sitstand policy trained so far
# (43e1d3ea, s4, s4b, s4c, s4d, s4e) has rise standing 0%, so none may be approved.
GATES = {
    "sit_seated_min": 90,
    "sit_fell_max": 10,
    "rise_standing_min": 70,
    "rise_fell_max": 5,
    "head_stand_fell_max": 5,
    "tip_recovered_min": 80,
}
REQUIRED_SECTIONS = ("sit", "rise", "head_stand", "tip")
OBS_DIM, ACT_DIM = 65, 15


def sha16(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def parse_g5(text):
    """Parse `## <section>` tables emitted by sitstand_bench.py into {section: {metric: value}}.

    Percent rows `| foo % | 93 |` -> {'foo %': 93.0}.
    Paired p50/p90 rows `| foo p50 / p90 | 2.76 / 3.98 |` -> {'foo p50': 2.76, 'foo p90': 3.98}.
    """
    sections = {}
    cur = None
    for line in text.splitlines():
        m = re.match(r"^##\s+([a-zA-Z0-9_]+)\b", line.strip())
        if m:
            cur = m.group(1)
            sections.setdefault(cur, {})
            continue
        if not cur or not line.strip().startswith("|"):
            continue
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cols) < 2 or cols[0] in ("metric", "---") or set(cols[0]) <= set("-"):
            continue
        key, val = cols[0], cols[1]
        if "p50 / p90" in key:
            parts = [p.strip() for p in val.split("/")]
            if len(parts) != 2:
                continue
            try:
                sections[cur][key.replace("p50 / p90", "p50")] = float(parts[0])
                sections[cur][key.replace("p50 / p90", "p90")] = float(parts[1])
            except ValueError:
                continue
        elif key.endswith("%") or key.endswith("deg") or key.endswith("s"):
            try:
                sections[cur][key] = float(val.split()[0])
            except (ValueError, IndexError):
                continue
    return sections


def metric(sections, section, key):
    try:
        return sections[section][key]
    except (KeyError, TypeError):
        return None


def evaluate_g5(sections):
    """Return (gates: list of dict, reasons: list[str]) from parsed G5 sections."""
    checks = [
        ("sit_seated_at_end", "sit", "seated at end %", ">=", GATES["sit_seated_min"]),
        ("sit_fell", "sit", "fell %", "<=", GATES["sit_fell_max"]),
        ("rise_standing_at_end", "rise", "standing at end %", ">=", GATES["rise_standing_min"]),
        ("rise_fell", "rise", "fell %", "<=", GATES["rise_fell_max"]),
        ("head_stand_fell", "head_stand", "fell %", "<=", GATES["head_stand_fell_max"]),
        ("tip_recovered", "tip", "recovered (tilt < 20 at end) %", ">=", GATES["tip_recovered_min"]),
    ]
    out, reasons = [], []
    for name, sec, key, op, bound in checks:
        v = metric(sections, sec, key)
        if v is None:
            ok = False
            reason = "MISSING_%s.%s" % (sec, key)
        else:
            ok = (v >= bound) if op == ">=" else (v <= bound)
            reason = None if ok else "%s=%s %s %s (gate %s %s)" % (name, v, op, bound, op, bound)
        out.append({"gate": name, "value": v, "op": op, "bound": bound, "ok": ok})
        if reason:
            reasons.append(reason)
    for sec in REQUIRED_SECTIONS:
        if sec not in sections:
            reasons.append("MISSING_SECTION_%s" % sec)
    return out, reasons


def onnx_io(path):
    import onnx
    m = onnx.load(str(path), load_external_data=False)
    shape_in = [d.dim_value for d in m.graph.input[0].type.tensor_type.shape.dim]
    shape_out = [d.dim_value for d in m.graph.output[0].type.tensor_type.shape.dim]
    return shape_in, shape_out


def board_check(candidate_sha):
    """Read-only check that candidate_sha is in service and autonomy is off."""
    import base64
    import md_body_explore_fetch as f
    py = r'''
import json, subprocess
toml = ""
try:
    toml = subprocess.check_output(["grep", "sitstand", "/etc/robot/feetech-ft5/robotd.toml"],
                                   text=True, timeout=5)
except Exception:
    pass
try:
    auto = subprocess.check_output(["robotctl", "autonomous"], text=True, timeout=5).strip()
except Exception as ex:
    auto = "UNKNOWN:%s" % type(ex).__name__
print(json.dumps({"sitstand_toml": toml.strip(), "autonomous": auto}))
'''
    b = base64.b64encode(py.encode()).decode()
    cli = f.connect()
    try:
        rc, o, e = f.run(cli, "echo %s | base64 -d | python3 -" % b, timeout=40)
        if rc != 0:
            return {"ok": False, "reasons": ["BOARD_RC_%s" % rc], "sitstand_toml": "", "autonomous": ""}
        d = json.loads(o.strip().splitlines()[-1])
    finally:
        cli.close()
    reasons = []
    if candidate_sha not in d["sitstand_toml"]:
        reasons.append("SITSTAND_NOT_IN_SERVICE")
    if "is off" not in d["autonomous"]:
        reasons.append("AUTONOMOUS_NOT_OFF")
    d["ok"] = not reasons
    d["reasons"] = reasons
    return d


def approve(onnx_path, g5_log, do_board_check=False):
    reasons = []
    p = Path(onnx_path)
    log = Path(g5_log)
    if not p.is_file():
        reasons.append("ONNX_MISSING")
    if not log.is_file():
        reasons.append("G5_LOG_MISSING")
    digest = sha16(p) if p.is_file() else None
    sections = parse_g5(log.read_text(encoding="utf-8", errors="replace")) if log.is_file() else {}
    gates, g_reasons = evaluate_g5(sections)
    reasons.extend(g_reasons)
    io = None
    if p.is_file():
        try:
            si, so = onnx_io(p)
            io = {"in": si, "out": so}
            if si != [1, OBS_DIM] or so != [1, ACT_DIM]:
                reasons.append("ONNX_IO_MISMATCH")
        except Exception as ex:
            reasons.append("ONNX_READ_FAILED:%s" % type(ex).__name__)
    board = None
    if do_board_check and digest and not reasons:
        board = board_check(digest)
        reasons.extend(board["reasons"])
    ok = not reasons
    return {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "candidate": str(p), "g5_log": str(log), "sha16": digest,
        "verdict": "APPROVED_FOR_PROBE" if ok else "NOT_APPROVED",
        "approved_sha": digest if ok else None,
        "onnx_io": io, "gates": gates, "sections": sections,
        "board": board, "reasons": reasons,
        "usage": ("python3 probe_sit_backfall_id30.py --check-gate --sitstand-model %s" % digest)
                 if ok else None,
    }


def selftest():
    checks = []
    ck = lambda name, ok: checks.append({"name": name, "ok": bool(ok)})
    s4e = parse_g5((EVIDENCE / "official_train_logs" / "g5_bench_s4e_sitstand.log").read_text(encoding="utf-8"))
    ck("parse_s4e_sections", all(k in s4e for k in REQUIRED_SECTIONS))
    ck("parse_s4e_rise_zero", metric(s4e, "rise", "standing at end %") == 0.0)
    ck("parse_s4e_p50", metric(s4e, "rise", "max tilt deg p50") == 32.2)
    _, reasons = evaluate_g5(s4e)
    ck("s4e_rejected_for_rise", any("rise_standing_at_end=0.0" in x for x in reasons))
    synth = {
        "sit": {"seated at end %": 95.0, "fell %": 5.0},
        "rise": {"standing at end %": 85.0, "fell %": 0.0},
        "head_stand": {"fell %": 1.0},
        "tip": {"recovered (tilt < 20 at end) %": 90.0},
    }
    g, r = evaluate_g5(synth)
    ck("synth_all_pass", not r and all(x["ok"] for x in g))
    bad = json.loads(json.dumps(synth))
    bad["rise"]["standing at end %"] = 69.0
    _, r = evaluate_g5(bad)
    ck("synth_rise_boundary", any("rise_standing_at_end=69.0" in x for x in r))
    _, r = evaluate_g5({})
    ck("empty_fail_closed", len(r) >= 10 and all("MISSING_" in x for x in r))
    onnx_p = EVIDENCE / "official_s4_sitstand_65d_hd1910_5998.onnx"
    if onnx_p.is_file():
        si, so = onnx_io(onnx_p)
        ck("onnx_65d_15d", si == [1, 65] and so == [1, 15])
        ck("sha16_is_hex16", len(sha16(onnx_p)) == 16 and
           all(c in "0123456789abcdef" for c in sha16(onnx_p)))
    else:
        ck("onnx_65d_15d", False)
        ck("sha16_is_hex16", False)
    r = approve(onnx_p, EVIDENCE / "official_train_logs" / "g5_bench_s4e_sitstand.log")
    ck("real_s4e_not_approved", r["verdict"] == "NOT_APPROVED" and r["approved_sha"] is None)
    src = Path(__file__).read_text(encoding="utf-8")
    forbidden = "rp" + "c("
    ck("no_rpc_writes", forbidden not in src)
    board_src = src.split("def board_check", 1)[1].split("def approve", 1)[0]
    ck("board_read_only", "check_output" in board_src and "check_call" not in board_src
       and "open(" not in board_src)
    return {"ok": all(c["ok"] for c in checks), "passed": sum(c["ok"] for c in checks),
            "total": len(checks), "checks": checks}


def main():
    ap = argparse.ArgumentParser(description="Fail-closed sitstand approval gate")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--candidate", help="candidate sitstand ONNX path")
    ap.add_argument("--g5-log", help="same-instrument sitstand_bench.py G5 log")
    ap.add_argument("--board-check", action="store_true", help="verify sha16 in service + autonomy off")
    ap.add_argument("--out", default=str(EVIDENCE / "sitstand_approval.json"))
    a = ap.parse_args()
    if a.selftest:
        r = selftest()
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1
    if not a.candidate or not a.g5_log:
        ap.error("--candidate and --g5-log are required")
    r = approve(a.candidate, a.g5_log, a.board_check)
    Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: r[k] for k in ("verdict", "sha16", "approved_sha", "reasons", "usage")},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
