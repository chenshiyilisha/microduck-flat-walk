#!/usr/bin/env python3
"""L1/L2/L3 active-perception stack with strict contracts and fail-closed degradation.

Board boundary (first-hand): Radxa Zero 3W / RK3566 / 1GB / 0.8 TOPS cannot run a 7B VLM
locally. L3 is therefore NOT an on-board VLA; it is an external-reasoner intent contract
(schema + TTL + confidence + envelope gating) whose only on-board authority is a bounded
gaze hint. L2 is a learned upper-layer ONNX slot (LoGo single-policy or DISaM dual-policy)
sharing the already-adapted 1343-dim / 10-frame ToF observation base with md_tof_nav_onnx.py.
Neither L2 nor L3 touches the 65D obs, emits raw motor commands, or bypasses gate_ok/avoid/CAP.

No real L2/L3 weights are shipped. Synthetic ONNX in --selftest verifies the pipeline ONLY.

Usage:
  python md_active_perception_stack.py --selftest
  python md_active_perception_stack.py --demo
"""
import argparse
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import md_active_perception_l1 as ap
import md_tof_nav_onnx as nav

L2_OBS_DIM = nav.OBS_LEN          # 1343, exact official upper-layer observation base
L2_CLAMP_YAW = 0.35               # same active gaze envelope as L1
L2_CLAMP_PITCH = 0.08
L3_SCHEMA = "md-l3-intent-v1"
L3_KEYS = {"schema", "target", "gaze_hint", "confidence", "ttl_s", "issued_at", "evidence_ref"}
L3_MIN_CONF = 0.65
L3_MAX_TTL_S = 30.0
L3_FORBIDDEN = ("vx", "vy", "vyaw", "move", "cmd", "torque", "action", "motor", "enable")


def finite_vec(v, n):
    if not isinstance(v, (list, tuple)) or len(v) != n:
        return False
    return all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
               for x in v)


class OnnxSlot:
    """Strict single-output ONNX runner; input 1343, output length checked at load."""

    def __init__(self, path, out_len, name):
        import onnxruntime as ort
        self.path, self.out_len, self.name = str(path), out_len, name
        self.sess = ort.InferenceSession(self.path, providers=["CPUExecutionProvider"])
        inp = self.sess.get_inputs()[0]
        n = inp.shape[-1]
        if not isinstance(n, int) or n != L2_OBS_DIM:
            raise ValueError("%s input must be %d, got %s" % (name, L2_OBS_DIM, n))
        outs = self.sess.get_outputs()
        if len(outs) != 1 or not isinstance(outs[0].shape[-1], int) or outs[0].shape[-1] != out_len:
            raise ValueError("%s output must be 1x%d" % (name, out_len))
        self.input_name = inp.name

    def action(self, obs):
        import numpy as np
        if not finite_vec(obs, L2_OBS_DIM):
            raise ValueError("%s observation must be %d finite values" % (self.name, L2_OBS_DIM))
        a = self.sess.run(None, {self.input_name: np.asarray(obs, dtype=np.float32)[None, :]})[0][0]
        if a.shape != (self.out_len,) or not np.isfinite(a).all():
            raise ValueError("%s produced non-finite action" % self.name)
        return tuple(float(x) for x in a)


class LoGoPolicy:
    """L2 single-policy: 1343 -> 5 [vx_res, vy_res, vyaw_res, head_yaw, head_pitch]."""

    def __init__(self, path):
        self.slot = OnnxSlot(path, 5, "L2_LoGo")

    def infer(self, obs):
        a = self.slot.action(obs)
        return {"head": [0.0, clamp(a[4], -L2_CLAMP_PITCH, L2_CLAMP_PITCH),
                         clamp(a[3], -L2_CLAMP_YAW, L2_CLAMP_YAW), 0.0],
                "residual": a[:3], "uncertainty": None}


class DisamPolicies:
    """L2 dual-policy: receive 1343->4 [vx,vy,vyaw,uncertainty], seek 1343->2 [yaw,pitch]."""

    def __init__(self, receive_path, seek_path):
        self.receive = OnnxSlot(receive_path, 4, "L2_DISaM_receive")
        self.seek = OnnxSlot(seek_path, 2, "L2_DISaM_seek")

    def infer(self, obs):
        r = self.receive.action(obs)
        u = min(1.0, max(0.0, r[3]))
        s = self.seek.action(obs)
        return {"head": [0.0, clamp(s[1], -L2_CLAMP_PITCH, L2_CLAMP_PITCH),
                         clamp(s[0], -L2_CLAMP_YAW, L2_CLAMP_YAW), 0.0],
                "residual": r[:3], "uncertainty": u}


def clamp(x, lo, hi):
    return min(hi, max(lo, x))


def validate_l3_hint(hint, now=None):
    """Strict L3 intent contract. Any violation returns (False, reason), never a default."""
    if hint is None:
        return False, "l3_absent"
    if not isinstance(hint, dict):
        return False, "l3_not_object"
    if set(hint) - L3_KEYS:
        return False, "l3_unknown_fields:%s" % sorted(set(hint) - L3_KEYS)
    s = json.dumps(hint, ensure_ascii=False).lower()
    if any(k in s for k in L3_FORBIDDEN):
        return False, "l3_forbidden_motor_authority"
    if hint.get("schema") != L3_SCHEMA:
        return False, "l3_bad_schema"
    if not isinstance(hint.get("target"), str) or not hint["target"].strip():
        return False, "l3_missing_target"
    if not isinstance(hint.get("evidence_ref"), str) or not hint["evidence_ref"].strip():
        return False, "l3_missing_evidence_ref"
    conf, ttl, issued = hint.get("confidence"), hint.get("ttl_s"), hint.get("issued_at")
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
               for x in (conf, ttl, issued)):
        return False, "l3_non_finite_meta"
    if conf < L3_MIN_CONF or conf > 1.0:
        return False, "l3_low_confidence"
    if ttl <= 0 or ttl > L3_MAX_TTL_S:
        return False, "l3_bad_ttl"
    now = time.time() if now is None else float(now)
    age = now - float(issued)
    if age < -1.0 or age > float(ttl):
        return False, "l3_expired_or_future"
    gh = hint.get("gaze_hint")
    if not isinstance(gh, dict) or set(gh) != {"yaw", "pitch"}:
        return False, "l3_bad_gaze_hint"
    y, p = gh["yaw"], gh["pitch"]
    if not finite_vec([y, p], 2):
        return False, "l3_non_finite_gaze"
    if abs(y) > L2_CLAMP_YAW + 1e-9 or abs(p) > L2_CLAMP_PITCH + 1e-9:
        return False, "l3_gaze_out_of_envelope"
    return True, "l3_valid"


class ActivePerceptionStack:
    """Persistent L3 -> L2 -> L1 -> FIXED_HEAD degradation stack (head only + bounded move)."""

    def __init__(self, logo=None, disam=None, gaze_controller=None, disam_threshold=0.55):
        self.logo = logo
        self.disam = disam
        self.gaze = gaze_controller if gaze_controller is not None else ap.ActiveGazeController()
        self.disam_threshold = disam_threshold
        self._hist = nav.ToFHistory()

    def update(self, ring_state, body_state=None, requested=None, l3_hint=None,
               now=None, avoid=False, active_gaze=True, dt=0.02):
        now = time.time() if now is None else float(now)
        r = ring_state or {}
        req = [0.0, 0.0, 0.0] if requested is None else [float(x) for x in requested]
        # Always advance L1 state machine so degradation stays coherent with the scene.
        l1 = self.gaze.update(r, now=now, avoid=avoid) if active_gaze else None
        out = {"tier": "FIXED_HEAD", "fallback_reason": "active_gaze_disabled" if not active_gaze
               else "no_policy", "head": [0.0, 0.0, 0.0, 0.0], "move": None,
               "l1": l1, "l2": None, "l3": None, "in_dim": L2_OBS_DIM}

        if avoid or not active_gaze:
            out["fallback_reason"] = "tof_avoid_owns_head" if avoid else "active_gaze_disabled"
            return out

        # L2: learned upper-layer policy, needs body_state + ToF history for 1343-dim obs.
        if self.logo is not None or self.disam is not None:
            if body_state and r.get("tof"):
                try:
                    state_age = max(0.0, now - float(r.get("daemon_ts", now)))
                    self._hist = nav.ToFHistory()
                    for fr in r["tof"]:
                        self._hist.push(fr, state_age=state_age)
                    obs, _ = nav.build_observation(body_state, self._hist, req,
                                                   [0.0] * 3, [0.0] * 3)
                    if self.logo is not None:
                        l2r = self.logo.infer(obs)
                        tier = "L2_LoGo"
                    else:
                        l2r = self.disam.infer(obs)
                        tier = "L2_DISaM_seek" if (l2r["uncertainty"] is not None
                                                   and l2r["uncertainty"] >= self.disam_threshold) \
                            else "L2_DISaM_receive"
                    raw_age = r["tof"][-1].get("age_s")
                    tof_age = (float(raw_age) if raw_age is not None else 1.0) + state_age
                    raw = nav.command_from_action(l2r["residual"], req, [0.0] * 3,
                                                  True, tof_age, dt)
                    out.update({"tier": tier, "fallback_reason": "l2_loaded",
                                "head": l2r["head"], "move": raw,
                                "l2": {"tier": tier, "uncertainty": l2r["uncertainty"],
                                       "raw_command": list(raw), "tof_frames": len(r["tof"])}})
                except Exception as e:
                    out["fallback_reason"] = "l2_contract_error:%s" % str(e)[:80]
            else:
                out["fallback_reason"] = "l2_missing_body_state_or_tof"

        # L1 fallback (or L1 baseline when L2 unavailable)
        if out["move"] is None:
            out["head"] = list(l1["head"]) if l1 else [0.0, 0.0, 0.0, 0.0]
            out["fallback_reason"] = ("l1_info_gain" if active_gaze else "active_gaze_disabled")
            if active_gaze and l1 and l1["verdict"] in ("ACTIVE_GAZE", "HOLD"):
                out["tier"] = "L1"

        # L3 external-reasoner intent: highest semantic priority for GAZE ONLY,
        # strictly schema/TTL/confidence/envelope gated; never motor authority.
        if l3_hint is not None:
            ok, why = validate_l3_hint(l3_hint, now)
            if ok:
                gh = l3_hint["gaze_hint"]
                out["head"] = [0.0, clamp(float(gh["pitch"]), -L2_CLAMP_PITCH, L2_CLAMP_PITCH),
                               clamp(float(gh["yaw"]), -L2_CLAMP_YAW, L2_CLAMP_YAW), 0.0]
                out["tier"] = "L3"
                out["fallback_reason"] = "l3_valid_intent"
                out["l3"] = {"target": l3_hint["target"], "confidence": l3_hint["confidence"],
                             "age_s": round(now - float(l3_hint["issued_at"]), 3),
                             "evidence_ref": l3_hint["evidence_ref"]}
            else:
                out["l3"] = {"rejected": why}

        # fail-closed final envelope check
        h = out["head"]
        if not finite_vec(h, 4) or abs(h[0]) > ap.CLAMP_NECK or abs(h[1]) > ap.CLAMP_PITCH \
                or abs(h[2]) > ap.CLAMP_YAW or abs(h[3]) > ap.CLAMP_ROLL:
            raise ValueError("active stack head outside trained clamp: %s" % h)
        return out


def make_selftest_onnx(path, out_len, values, obs_len=L2_OBS_DIM):
    """SYNTHETIC constant-output ONNX for pipeline verification ONLY (never a policy)."""
    import numpy as np
    import onnx
    from onnx import TensorProto, helper, numpy_helper
    B = numpy_helper.from_array(np.zeros((obs_len, out_len), dtype=np.float32), name="B")
    C = numpy_helper.from_array(np.asarray(values, dtype=np.float32), name="C")
    graph = helper.make_graph(
        [helper.make_node("Gemm", ["obs", "B", "C"], ["action"])],
        "selftest_only_not_a_policy",
        [helper.make_tensor_value_info("obs", TensorProto.FLOAT, [1, obs_len])],
        [helper.make_tensor_value_info("action", TensorProto.FLOAT, [1, out_len])],
        initializer=[B, C],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 12  # ONNX Versioning: onnx 1.19.1 -> IR 12; ORT 1.31 backward-compatible
    onnx.checker.check_model(model)
    onnx.save_model(model, str(path), save_as_external_data=False)
    return str(path)


def valid_l3(now, **kw):
    d = {"schema": L3_SCHEMA, "target": "front-left corner", "gaze_hint": {"yaw": -0.25, "pitch": 0.05},
         "confidence": 0.9, "ttl_s": 10.0, "issued_at": now, "evidence_ref": "cam:frame-001"}
    d.update(kw)
    return d


def demo_body_state():
    return {"imu": {"gyro": [0.0, 0.0, 0.0]}, "safety": {"gravity": [0.0, 0.0, 9.81]},
            "joints": [0.0] * 15, "velocities": [0.0] * 15}


def demo_ring(left=8, right=30):
    g = nav.ToFHistory()
    vals = [1000] * 64
    st = [5] * 64
    valid = ([1] * left + [0] * (32 - left) + [1] * right + [0] * (32 - right))
    vals = [v if ok else 0 for v, ok in zip(vals, valid)]
    st = [5 if ok else 0 for ok in valid]
    return {"ok": True, "errors": [], "daemon_ts": time.time(), "interval_s": 5.0,
            "tof": [{"decision": "IDLE", "age_s": 0.0, "rows": 8, "cols": 8,
                     "distance_mm": vals, "status": st, "valid": valid,
                     "valid_count": sum(valid), "center_min_m": 1.0, "recv_ns": time.time_ns()}],
            "mic": {"ok": True, "events": []}}


def selftest():
    checks = []

    def add(name, cond, detail=""):
        checks.append({"name": name, "ok": bool(cond), "detail": detail})

    now = time.time()
    # --- L3 contract (pure Python, no onnx dependency) ---
    ok, why = validate_l3_hint(valid_l3(now), now)
    add("l3_valid_hint_accepted", ok, why)
    for name, kw, expect in [
        ("low_confidence", {"confidence": 0.5}, "l3_low_confidence"),
        ("expired", {"issued_at": now - 20.0}, "l3_expired_or_future"),
        ("future_issued", {"issued_at": now + 5.0}, "l3_expired_or_future"),
        ("bad_ttl", {"ttl_s": 120.0}, "l3_bad_ttl"),
        ("unknown_field", {"bogus": 1}, "l3_unknown_fields"),
        ("motor_authority", {"target": "vx=0.5"}, "l3_forbidden_motor_authority"),
        ("gaze_out_of_envelope", {"gaze_hint": {"yaw": 1.2, "pitch": 0.0}},
         "l3_gaze_out_of_envelope"),
        ("bad_schema", {"schema": "other-v1"}, "l3_bad_schema"),
        ("missing_evidence", {"evidence_ref": ""}, "l3_missing_evidence_ref"),
    ]:
        ok, why = validate_l3_hint(valid_l3(now, **kw), now)
        add("l3_reject_" + name, not ok and why.startswith(expect), why)

    ring = demo_ring()
    s = ActivePerceptionStack()
    r = s.update(ring, now=now)
    add("l1_baseline_selected", r["tier"] == "L1" and r["head"][2] == 0.0, r["fallback_reason"])
    r = s.update(ring, now=now, l3_hint=valid_l3(now), avoid=True)
    add("l3_never_overrides_avoid", r["fallback_reason"] == "tof_avoid_owns_head"
        and r["head"][2] == 0.0, r["fallback_reason"])
    r = s.update(ring, now=now, l3_hint=valid_l3(now))
    add("l3_valid_gaze_hint", r["tier"] == "L3" and r["head"][2] == -0.25
        and r["move"] is None, f"tier={r['tier']} yaw={r['head'][2]}")
    r = s.update(ring, now=now, l3_hint=valid_l3(now, confidence=0.3))
    add("l3_invalid_degrades_to_l1", r["tier"] == "L1" and r["l3"]["rejected"] == "l3_low_confidence",
        str(r["l3"]))
    add("no_65d_obs_in_stack", '"obs"' not in json.dumps(r) and '"obs_len"' not in json.dumps(r))
    add("l2_obs_dim_exact", nav.OBS_LEN == 1343 and L2_OBS_DIM == 1343, str(L2_OBS_DIM))

    # --- Real synthetic ONNX pipeline (onnxruntime required) ---
    onnx_ok = False
    try:
        import onnx  # noqa: F401
        import onnxruntime  # noqa: F401
        import tempfile
        onnx_ok = True
        with tempfile.TemporaryDirectory() as td:
            logo_p = make_selftest_onnx(os.path.join(td, "logo.onnx"), 5,
                                        (0.2, -0.05, 0.0, -0.30, 0.04))
            rec_p = make_selftest_onnx(os.path.join(td, "rec.onnx"), 4,
                                       (0.2, -0.05, 0.0, 0.9))
            seek_p = make_selftest_onnx(os.path.join(td, "seek.onnx"), 2, (0.25, 0.03))
            bad_p = make_selftest_onnx(os.path.join(td, "bad.onnx"), 5, (0, 0, 0, 0, 0), obs_len=10)

            s_logo = ActivePerceptionStack(logo=LoGoPolicy(logo_p))
            r = s_logo.update(ring, demo_body_state(), requested=[0.15, 0.0, 0.0], now=now)
            add("l2_logo_onnx_pipeline", r["tier"] == "L2_LoGo"
                and abs(r["head"][2] + 0.30) < 1e-6
                and r["move"] is not None and r["move"][0] > 0.0,
                f"tier={r['tier']} head={r['head'][2]} move={r['move']}")
            add("l2_logo_respects_cap", r["move"][0] <= 0.15 + 1e-9, str(r["move"]))
            r_av = s_logo.update(ring, demo_body_state(), requested=[0.15, 0.0, 0.0],
                                 now=now, avoid=True)
            add("l2_never_overrides_avoid", r_av["fallback_reason"] == "tof_avoid_owns_head"
                and r_av["move"] is None, r_av["fallback_reason"])

            s_disam = ActivePerceptionStack(disam=DisamPolicies(rec_p, seek_p))
            r = s_disam.update(ring, demo_body_state(), requested=[0.15, 0.0, 0.0], now=now)
            add("l2_disam_dual_onnx_pipeline", r["tier"] == "L2_DISaM_seek"
                and abs(r["head"][2] - 0.25) < 1e-6
                and abs(r["l2"]["uncertainty"] - 0.9) < 1e-6,
                f"tier={r['tier']} u={r['l2']['uncertainty']}")
            bad_ok = False
            try:
                LoGoPolicy(bad_p)
            except ValueError:
                bad_ok = True
            add("l2_reject_wrong_input_width", bad_ok, "10 != 1343")
    except Exception as e:
        add("onnxruntime_pipeline", False, "synthetic ONNX check failed: %s" % e)
    add("onnx_dependency_available", onnx_ok, "onnx/onnxruntime available")

    passed = sum(1 for c in checks if c["ok"])
    return {"verdict": "ALL_PASS" if passed == len(checks) else "FAIL",
            "passed": passed, "total": len(checks), "checks": checks,
            "onnx_pipeline": "PASS" if onnx_ok else "UNAVAILABLE"}


def demo():
    now = time.time()
    s = ActivePerceptionStack()
    for name, kw in [
        ("L1 baseline", {}),
        ("L3 valid", {"l3_hint": valid_l3(now)}),
        ("L3 expired", {"l3_hint": valid_l3(now, issued_at=now - 60)}),
        ("L3 avoid", {"l3_hint": valid_l3(now), "avoid": True}),
    ]:
        r = s.update(demo_ring(), now=now, **kw)
        print("%-14s tier=%-10s yaw=%+.2f  reason=%s" % (name, r["tier"], r["head"][2],
                                                          r["fallback_reason"]))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--demo", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    if a.selftest:
        out = selftest()
        if a.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            for c in out["checks"]:
                print("[%s] %s %s" % ("PASS" if c["ok"] else "FAIL", c["name"], c["detail"]))
            print(out["verdict"], "%d/%d" % (out["passed"], out["total"]))
        return 0 if out["verdict"] == "ALL_PASS" else 3
    if a.demo:
        demo()
        return 0
    p.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
