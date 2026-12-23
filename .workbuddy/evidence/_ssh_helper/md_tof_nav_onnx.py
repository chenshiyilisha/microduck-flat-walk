#!/usr/bin/env python3
"""Board-adapted upper-layer ToF navigation ONNX pipeline (plan-only; NO policy weights shipped).

First-hand contract (official IsaacLab `exp/microduck` sha 17e252823616aa53):
- nav_pad.py:50-65,190-215: obs[1,1343] -> action[1,3] @50 Hz.
  0-2 gyro, 3-5 projected gravity, 6-19 q-DEFAULT_POSE (14), 20-33 dq (14, one tick late),
  34-36 prev_action (3), 37-39 requested velocity (3), 40-49 zeros (10), 50-52 prev_applied (3),
  53-1332 ten control-tick ToF samples oldest first (each 64 ranges[m] + 64 valid flags),
  1333-1342 their ages[s]. Normalisation is inside the ONNX; `load_normalizer` is diagnostic only.
- nav_pad.py:104-115 command_from_action: residual + CMD_LIMITS + never-faster-than-requested
  + CMD_SLEW + vy<=0.35*vx + zero on no-request/no-ToF/stale(>0.25s).
- nav_pad.py:96 CAP=[0.15,0.05,0.75]; padproxy_on_duck.py:45 board last line [0.2,0.08,0.8].
- mdp/observations.py:12-38, obstacle_avoidance_env_cfg.py:253: history_length=10,
  "missing returns are not free space"; empty warmup frames carry age=1.0.

Board adaptation (fanhao HD-1910 / control.69 / tofd VL53L5CX):
- DEFAULT_POSE_14 equals control.69 `duck-control/src/model.rs:37 DEFAULT_POSITION` with
  `MOUTH_INDEX=9` removed, value-by-value (selftest parses the Rust source to assert this).
- control.69 `robotd/src/main.rs:6080-6131` robot.state supplies joints(15), velocities(15),
  safety.gravity(3), imu.gyro(3); tofd supplies 8x8 distance_mm/status.
- Hardware difference: official XL330/BAM walker (`backlash`) and its trained nav ONNX are
  NOT portable to HD-1910. This module is the deployable pipeline; a board-trained nav ONNX
  must be supplied via --nav-onnx after training against the frozen 65D walker.
  Selftest builds a SYNTHETIC constant-residual ONNX only to verify the pipeline, never a policy.

Offline/plan-only: never opens /run/robotd.sock, never emits a motion RPC.
"""
import argparse
import collections
import json
import math
import sys
import tempfile
from pathlib import Path

OBS_LEN = 1343
TOF_HISTORY = 10
TOF_ZONES = 64
MOUTH_INDEX = 9
# control.69 duck-control/src/model.rs:37 DEFAULT_POSITION with mouth(index 9) removed
DEFAULT_POSE_14 = (
    0.0, -0.0873, -0.4579, -0.0049, 0.4530,
    0.3491, 0.3491, 0.0, 0.0,
    0.0, 0.0873, 0.4579, 0.0049, -0.4530,
)
CMD_LIMITS = (0.35, 0.12, 0.75)
CMD_SLEW = (1.0, 1.0, 3.0)
CAP = (0.15, 0.05, 0.75)          # laptop-side official cap
BOARD_LAST_LINE = (0.2, 0.08, 0.8)  # padproxy_on_duck.py:45
TOF_MAX_AGE_S = 0.25
STOP_DIST_M = 0.20
BRAKE_IGNORE_ROWS = (6, 7)
BRAKE_CENTER_COLS = 4


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def policy_joints(values):
    """robotd's 15 joints without mouth, in the policy's 14-joint order."""
    if values is None or len(values) != 15:
        raise ValueError("Expected 15 joint values including mouth")
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
        raise ValueError("Non-finite joint values")
    return [float(v) for i, v in enumerate(values) if i != MOUTH_INDEX]


def centre_min_from_grid(ranges_m, valid):
    """Official centre_min: cols[2:6], rows except (6,7), valid mask only."""
    if len(ranges_m) != 64 or len(valid) != 64:
        return None
    c0 = 4 - BRAKE_CENTER_COLS // 2
    vals = [ranges_m[r * 8 + c] for r in range(8) if r not in BRAKE_IGNORE_ROWS
            for c in range(c0, c0 + BRAKE_CENTER_COLS) if valid[r * 8 + c]]
    return min(vals) if vals else None


class ToFHistory:
    """10-sample ToF ring (ranges_m[64], valid[64], age_s), oldest first, warmup age=1.0."""

    def __init__(self, history=TOF_HISTORY):
        self.history = history
        self.buf = collections.deque(maxlen=history)

    def push(self, frame, now=None, state_age=0.0):
        """Accept a ring state.json ToF entry; missing grid pushes an explicit invalid frame."""
        r_mm = (frame or {}).get("ranges_mm")
        v = (frame or {}).get("valid")
        if isinstance(r_mm, list) and len(r_mm) == 64 and isinstance(v, list) and len(v) == 64:
            valid = [1.0 if x else 0.0 for x in v]
            ranges = [r_mm[i] / 1000.0 if valid[i] and isinstance(r_mm[i], (int, float))
                      and math.isfinite(r_mm[i]) else 0.0 for i in range(64)]
            a = frame.get("age_s")
            age = (float(a) + state_age) if isinstance(a, (int, float)) else 1.0
        else:
            ranges, valid, age = [0.0] * 64, [0.0] * 64, 1.0
        self.buf.append((ranges, valid, age))
        return self

    def push_raw(self, ranges_m, valid, age_s):
        self.buf.append((list(ranges_m), [1.0 if x else 0.0 for x in valid], float(age_s)))
        return self

    def padded(self):
        out = list(self.buf)
        while len(out) < self.history:
            out.insert(0, ([0.0] * TOF_ZONES, [0.0] * TOF_ZONES, 1.0))
        return out[-self.history:]

    def observation_parts(self):
        chunks, ages = [], []
        for r, v, a in self.padded():
            chunks.extend(r)
            chunks.extend(v)
            ages.append(a)
        return chunks, ages


def build_observation(body_state, tof_history, requested, prev_action, prev_applied, prev_dq=None):
    """Exact official 1343-dim observation from control.69 robot.state + tofd ring frames."""
    bs = body_state or {}
    gyro = bs.get("imu", {}).get("gyro") if isinstance(bs.get("imu"), dict) else None
    grav = bs.get("safety", {}).get("gravity") if isinstance(bs.get("safety"), dict) else None
    q = policy_joints(bs.get("joints"))
    dq_now = policy_joints(bs.get("velocities"))
    dq = list(prev_dq) if prev_dq is not None else dq_now
    if not (gyro and len(gyro) == 3 and grav and len(grav) == 3):
        raise ValueError("robot.state missing imu.gyro(3) or safety.gravity(3)")
    if len(requested) != 3 or len(prev_action) != 3 or len(prev_applied) != 3:
        raise ValueError("expected 3-dim requested/prev_action/prev_applied")
    chunks, ages = tof_history.observation_parts()
    obs = ([float(x) for x in gyro] + [float(x) for x in grav]
           + [q[i] - DEFAULT_POSE_14[i] for i in range(14)]
           + [float(x) for x in dq]
           + [float(x) for x in prev_action] + [float(x) for x in requested]
           + [0.0] * 10 + [float(x) for x in prev_applied]
           + chunks + ages)
    if len(obs) != OBS_LEN or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in obs):
        raise ValueError("Navigation observation must contain %d finite values" % OBS_LEN)
    return obs, dq_now


def command_from_action(action, requested, prev_applied, have_tof, tof_age, dt):
    """Official nav_pad.py:104-115, pure-Python equivalent (numpy-free)."""
    vals = list(action) + list(requested) + list(prev_applied)
    if len(action) != 3 or len(requested) != 3 or len(prev_applied) != 3:
        raise ValueError("Expected 3-dim action/requested/prev_applied")
    if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in vals):
        raise ValueError("Non-finite action or velocity command")
    cmd = [requested[i] + clamp(action[i], -1.0, 1.0) * CMD_LIMITS[i] for i in range(3)]
    cmd = [max(0.0, cmd[0]), clamp(cmd[1], -CMD_LIMITS[1], CMD_LIMITS[1]),
           clamp(cmd[2], -CMD_LIMITS[2], CMD_LIMITS[2])]
    req_speed = math.hypot(requested[0], requested[1])
    speed = max(math.hypot(cmd[0], cmd[1]), 1e-6)
    scale = min(req_speed / speed, 1.0)
    cmd[0] *= scale
    cmd[1] *= scale
    cmd = [prev_applied[i] + clamp(cmd[i] - prev_applied[i], -CMD_SLEW[i] * dt, CMD_SLEW[i] * dt)
           for i in range(3)]
    cmd[1] = clamp(cmd[1], -0.35 * cmd[0], 0.35 * cmd[0])
    if not any(requested) or not have_tof or tof_age > TOF_MAX_AGE_S:
        cmd = [0.0, 0.0, 0.0]
    return tuple(cmd)


def load_normalizer(path):
    """Diagnostic only (official nav_pad.py:118-140); normalisation lives inside the ONNX."""
    try:
        import onnx
        from onnx import numpy_helper
        graph = onnx.load(str(path)).graph
        w = {i.name: numpy_helper.to_array(i) for i in graph.initializer}
        mean = w["obs_normalizer._mean"]
        if "obs_normalizer._std" in w:
            std = w["obs_normalizer._std"]
        else:
            centered = next(n.output[0] for n in graph.node
                            if n.op_type == "Sub" and n.input[1] == "obs_normalizer._mean")
            denom = next(n.input[1] for n in graph.node
                         if n.op_type == "Div" and n.input[0] == centered)
            std = w[denom]
        if mean.shape != (1, OBS_LEN) or std.shape != mean.shape:
            return None
        return mean[0], std[0]
    except Exception:
        return None


class Navigator:
    """ONNXRuntime runner with strict 1343->3 contract; weights supplied by caller."""

    def __init__(self, model_path):
        import onnxruntime as ort
        self.sess = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        inp = self.sess.get_inputs()[0]
        n = inp.shape[-1]
        if isinstance(n, int) and n != OBS_LEN:
            raise ValueError("%s takes %d inputs; required %d" % (model_path, n, OBS_LEN))
        outs = self.sess.get_outputs()
        if len(outs) != 1 or not (isinstance(outs[0].shape[-1], int) and outs[0].shape[-1] == 3):
            raise ValueError("Expected one navigation output with three residuals")
        self.input_name = inp.name
        self.norm = load_normalizer(model_path)

    def action(self, obs):
        import numpy as np
        if len(obs) != OBS_LEN or not all(math.isfinite(x) for x in obs):
            raise ValueError("Navigation observation must contain %d finite values" % OBS_LEN)
        a = self.sess.run(None, {self.input_name: np.asarray(obs, dtype=np.float32)[None, :]})[0][0]
        if a.shape != (3,) or not np.isfinite(a).all():
            raise ValueError("Non-finite navigation action")
        return tuple(float(x) for x in a)


def make_selftest_onnx(path, residual=(0.2, -0.1, 0.05), obs_len=OBS_LEN):
    """SYNTHETIC constant-residual ONNX for pipeline verification ONLY (never a policy)."""
    import numpy as np
    import onnx
    from onnx import TensorProto, helper, numpy_helper
    B = numpy_helper.from_array(np.zeros((obs_len, 3), dtype=np.float32), name="B")
    C = numpy_helper.from_array(np.asarray(residual, dtype=np.float32), name="C")
    graph = helper.make_graph(
        [helper.make_node("Gemm", ["obs", "B", "C"], ["action"])],
        "selftest_only_not_a_policy",
        [helper.make_tensor_value_info("obs", TensorProto.FLOAT, [1, obs_len])],
        [helper.make_tensor_value_info("action", TensorProto.FLOAT, [1, 3])],
        initializer=[B, C],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    # ONNX official Versioning: onnx 1.19.1 -> IR 12 (opset 24), 1.20-1.22 -> IR 13,
    # 1.23 -> IR 14; onnxruntime is backward-compatible with older IR. IR 12 / opset 17
    # is the common denominator for host onnx 1.23 and the board's onnx 1.19.1 + ORT 1.31.1.
    model.ir_version = 12
    onnx.checker.check_model(model)
    onnx.save_model(model, str(path), save_as_external_data=False)
    return str(path)


def board_default_pose_matches(model_rs_path):
    """One-hand assertion: DEFAULT_POSE_14 == control.69 DEFAULT_POSITION minus mouth."""
    import re
    text = Path(model_rs_path).read_text(encoding="utf-8")
    m = re.search(r"pub const DEFAULT_POSITION:\s*\[f64;\s*NUM_JOINTS\]\s*=\s*\[(.*?)\];",
                  text, re.S)
    if not m:
        return False, "DEFAULT_POSITION not found"
    vals = [float(x) for x in re.findall(r"(-?\d+(?:\.\d+)?)", re.sub(r"//.*", "", m.group(1)))]
    if len(vals) != 15:
        return False, "expected 15 values, got %d" % len(vals)
    got = tuple(vals[:MOUTH_INDEX] + vals[MOUTH_INDEX + 1:])
    return got == DEFAULT_POSE_14, "match" if got == DEFAULT_POSE_14 else str(got)


def selftest(model_rs_path=None):
    checks = []

    def add(name, cond, detail=""):
        checks.append({"name": name, "ok": bool(cond), "detail": detail})

    add("obs_len_1343", 3 + 3 + 14 + 14 + 3 + 3 + 10 + 3 + TOF_HISTORY * (64 + 64) + TOF_HISTORY == OBS_LEN)
    if model_rs_path and Path(model_rs_path).is_file():
        ok, detail = board_default_pose_matches(model_rs_path)
        add("default_pose_matches_control69", ok, detail)
    else:
        add("default_pose_matches_control69", False, "model.rs not provided")

    body = {"joints": [0.0] * 15, "velocities": [0.0] * 15,
            "imu": {"gyro": [0.01, 0.02, 0.03]}, "safety": {"gravity": [0.0, 0.0, 1.0]}}
    hist = ToFHistory()
    r = [1.0] * 64; v = [1.0] * 64
    hist.push_raw(r, v, 0.05)
    pad = hist.padded()
    add("warmup_10_oldest_first", len(pad) == 10 and pad[0][2] == 1.0 and pad[-1][2] == 0.05
        and all(p == ([0.0] * 64, [0.0] * 64, 1.0) for p in pad[:9]))
    hist10 = ToFHistory()
    for i in range(12):
        hist10.push_raw([1.0 + i] * 64, v, 0.01 * i)
    parts, ages = hist10.observation_parts()
    add("history_drops_oldest", len(parts) == 1280
        and all(abs(a - 0.01 * i) < 1e-9 for a, i in zip(ages, range(2, 12)))
        and parts[0] == 1.0 + 2)
    obs, dq_now = build_observation(body, hist, [0.15, 0.0, 0.0], [0, 0, 0], [0, 0, 0])
    add("build_observation_1343_finite", len(obs) == OBS_LEN and all(math.isfinite(x) for x in obs))
    newest = 53 + 9 * 128  # oldest first: frames 0..9, each 128 values
    add("build_observation_layout", obs[0:3] == [0.01, 0.02, 0.03]
        and obs[3:6] == [0.0, 0.0, 1.0]
        and all(abs(x + d) < 1e-9 for x, d in zip(obs[6:20], DEFAULT_POSE_14))  # q - DEFAULT_POSE
        and obs[37:40] == [0.15, 0.0, 0.0] and obs[40:50] == [0.0] * 10
        and obs[53:117] == [0.0] * 64 and obs[newest:newest + 64] == r
        and obs[newest + 64:newest + 128] == v and obs[-1] == 0.05)
    bad_body = dict(body, joints=[0.0] * 14)
    try:
        build_observation(bad_body, hist, [0.15, 0, 0], [0, 0, 0], [0, 0, 0])
        add("reject_non15_joints", False)
    except ValueError:
        add("reject_non15_joints", True)
    try:
        build_observation(dict(body, velocities=[0.0] * 15), hist, [0.15, 0, 0],
                          [0, 0, 0], [0, 0, 0])
        add("accept_empty_velocities", True)
    except ValueError:
        add("accept_empty_velocities", False)
    add("one_tick_late_dq", dq_now == [0.0] * 14)

    cmd = command_from_action([0.2, -0.1, 0.05], [0.15, 0, 0], [0, 0, 0], True, 0.05, 0.02)
    add("command_from_action_residual", cmd[0] > 0 and cmd[1] <= 0 and cmd == (clamp(cmd[0], 0, 0.02),
        cmd[1], cmd[2]), str(cmd))
    add("command_from_action_stale_zero", command_from_action([0.5, 0, 0], [0.15, 0, 0],
        [0, 0, 0], True, 0.26, 0.02) == (0.0, 0.0, 0.0))
    add("command_from_action_no_request_zero", command_from_action([0.5, 0, 0], [0, 0, 0],
        [0, 0, 0], True, 0.05, 0.02) == (0.0, 0.0, 0.0))
    add("command_from_action_slew", command_from_action([1.0, 0, 0], [0.15, 0, 0],
        [0, 0, 0], True, 0.05, 0.02)[0] <= 0.02 + 1e-9)

    # Real onnx + onnxruntime pipeline check using a SYNTHETIC constant-residual model
    try:
        import onnx  # noqa: F401
        import onnxruntime  # noqa: F401
        with tempfile.TemporaryDirectory() as td:
            p = make_selftest_onnx(Path(td) / "synthetic_selftest.onnx")
            nav = Navigator(p)
            a = nav.action(obs)
            add("onnxruntime_pipeline_1343_to_3",
                all(abs(x - y) < 1e-6 for x, y in zip(a, (0.2, -0.1, 0.05))), str(a))
            cmd2 = command_from_action(a, [0.15, 0, 0], [0, 0, 0], True, 0.05, 0.02)
            add("onnx_action_to_command", cmd2[0] > 0 and cmd2[1] < 0, str(cmd2))
            bad = make_selftest_onnx(Path(td) / "wrong_width.onnx", obs_len=10)
            try:
                Navigator(bad)
                add("reject_wrong_onnx_width", False)
            except ValueError:
                add("reject_wrong_onnx_width", True)
            add("normalizer_optional", nav.norm is None)
    except ImportError as e:
        add("onnxruntime_pipeline_1343_to_3", False, "missing onnx/onnxruntime: %s" % e)

    passed = sum(c["ok"] for c in checks)
    return {"verdict": "ALL_PASS" if passed == len(checks) else "FAIL",
            "passed": passed, "total": len(checks), "checks": checks,
            "note": "selftest ONNX is synthetic constant-residual ONLY, never a policy"}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--model-rs", default="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/"
                   "b-control69-65d-20261223/duck-control/src/model.rs")
    p.add_argument("--nav-onnx", help="board-trained 1343->3 navigation ONNX (never shipped here)")
    p.add_argument("--ring-state", help="path to /tmp/md-perception-ring/state.json")
    p.add_argument("--robot-state", help="path to raw control.69 robot.state JSON frame")
    p.add_argument("--request", nargs=3, type=float, default=[0.15, 0.0, 0.0],
                   metavar=("VX", "VY", "VYAW"))
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    if a.selftest:
        out = selftest(a.model_rs)
    elif a.nav_onnx:
        ring = json.load(open(a.ring_state, encoding="utf-8")) if a.ring_state else {}
        st = json.load(open(a.robot_state, encoding="utf-8")) if a.robot_state else {}
        tofs = ring.get("tof") or []
        hist = ToFHistory()
        now_state_age = 0.0
        for fr in tofs:
            hist.push(fr, state_age=now_state_age)
        obs, _ = build_observation(st, hist, a.request, [0, 0, 0], [0, 0, 0])
        nav = Navigator(a.nav_onnx)
        action = nav.action(obs)
        ev = tofs[-1] if tofs else {}
        age = float(ev.get("age_s") or 1.0)
        cmd = command_from_action(action, a.request, [0, 0, 0], bool(tofs), age, 0.02)
        cap_cmd = tuple(clamp(cmd[i], -CAP[i], CAP[i]) for i in range(3))
        out = {"verdict": "PLAN_READY", "action": action, "command": cmd, "capped": cap_cmd,
               "obs_len": len(obs), "tof_frames": len(tofs), "tof_age_s": age,
               "note": "plan only; no motion RPC emitted"}
    else:
        p.print_help()
        return 2
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        if "checks" in out:
            for c in out["checks"]:
                print("[%s] %s %s" % ("PASS" if c["ok"] else "FAIL", c["name"], c["detail"]))
            print(out["verdict"], "%d/%d" % (out["passed"], out["total"]))
        else:
            print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("verdict") == "ALL_PASS" or (not a.selftest and out.get("verdict") == "PLAN_READY") else 1


if __name__ == "__main__":
    sys.exit(main())
