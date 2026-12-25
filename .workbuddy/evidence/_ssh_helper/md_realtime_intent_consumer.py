#!/usr/bin/env python3
"""Real-time (15 Hz) ToF perception -> decision consumer, board-side.

Closes the rate gap between the 5 s/round persistent perception ring and
TOF_MAX_AGE_S=0.25 real-time avoidance. Reuses the verified parsers and gate
without rewriting them:
  - md_perception_ring_v3.tof_frame / tof_zones / tof_metrics / TOF_FRAME_SCHEMA
  - md_frame_completeness.validate_frame (OpenLoong finishLine fail-closed pattern)
  - md_perception_decision_bridge.normalize_robot_state / decide (gate_ok + CAP + brake)
  - md_head_exit_guard.head_zero_frame (sticky head-slot exit recenter)

IRON GUARDRAILS:
  - Default is --plan-only: NEVER writes /run/robotd.sock, never sends any intent.
  - --emit requires BOTH --approve AND gate_ok=True AND only official notify methods.
  - robot.subscribe (robot.state notifications) / policies / mode are read-only;
    physical gate (autonomous) is never flipped.
  - A missing/incomplete/stale ToF frame always yields zero motion (missing != free space).
"""
import argparse
import atexit
import json
import math
import os
import signal
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import md_frame_completeness as fc  # noqa: E402
import md_head_exit_guard as heg  # noqa: E402
import md_perception_decision_bridge as br  # noqa: E402
import md_perception_ring_v3 as ring  # noqa: E402

TOF_SOCK = "/run/tofd/tof.sock"
ROBOT_SOCK = "/run/robotd.sock"
OFFICIAL_NOTIFY_METHODS = frozenset(("robot.move", "robot.head", "robot.pose", "robot.mouth"))
DEFAULT_HZ = 15.0
DEGRADE_HZ = 5.0
SAFETY_STATE = "/tmp/md_safety_guard.json"
SAFETY_STATE_MAX_AGE_S = 15.0
STATE_REFRESH_S = 0.5
STOP = False
# Testability seam: default is the real socket.socket; a local mock harness may
# inject a loopback shim without monkeypatching the global socket module.
SOCKET_FACTORY = socket.socket


def _handle_sig(signum, _frame):
    global STOP
    STOP = True


def safety_degrade(path=SAFETY_STATE, now=None):
    """CPU-thermal load shedding from the unified safety guard (stale => no degrade)."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        ts = d.get("ts")
        now = time.time() if now is None else now
        if not isinstance(ts, (int, float)) or now - float(ts) > SAFETY_STATE_MAX_AGE_S:
            return False
        return d.get("degrade") is True
    except Exception:
        return False


def should_skip_frame(degraded, now, last_t):
    """Decimate pushed ToF frames instead of pausing reads (which only queues them)."""
    return bool(degraded and last_t is not None
                and now - last_t < 1.0 / DEGRADE_HZ - 1e-3)


def rpc_read(sock_path, method, timeout=1.0):
    """One read-only JSON-RPC request; returns parsed object or None."""
    s = SOCKET_FACTORY(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(sock_path)
        s.sendall((json.dumps({"jsonrpc": "2.0", "method": method, "id": 1}) + "\n").encode())
        buf = b""
        deadline = time.time() + timeout
        while time.time() < deadline:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
            if b"\n" in buf:
                line, _ = buf.split(b"\n", 1)
                return json.loads(line.decode("utf-8", "replace"))
    except Exception:
        return None
    finally:
        s.close()
    return None


class RobotStateSubscriber:
    """Read-only `robot.subscribe` stream -> newest `robot.state` notification.

    First-hand (control.69 replica @ 4d60c300c6d271fe):
      duck-ipc-proto/src/lib.rs:1305-1306 ROBOT_SUBSCRIBE="robot.subscribe" turns a
      connection into a stream of ROBOT_STATE notifications; :1316 ROBOT_STATE="robot.state"
      is a NOTIFICATION name, not a callable method; :1516 `enum Call` has RobotSubscribe
      but NO RobotState; :5562 RobotState{safety.fallen, move.source, autonomous, ...};
      :4522 SubscribeParams{hz:Option<u32>}; robotd/src/main.rs:8285 RobotSubscribe
      answers SubscribeResult{accepted:true} and pushes robot.state frames on that socket.
    Calling "robot.state" as a JSON-RPC request returns -32601 unknown method; that made
    `fallen` and `move.source` permanently None -> false `fallen_unknown_or_true` /
    `pad_driving` gate reasons. This subscriber closes that consumption-path gap.
    Fail-closed: any missing/stale/malformed frame leaves fallen=None, never invented False.
    """

    def __init__(self, sock_path=ROBOT_SOCK, hz=10, max_age_s=0.5):
        self.sock_path = sock_path
        self.hz = hz
        self.max_age_s = max_age_s
        self.sock = None
        self.buf = b""
        self.frame = None
        self.recv_ns = None
        self.t = None
        self.reason = "not_connected"

    def connect(self):
        self.close()
        s = SOCKET_FACTORY(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(1.0)
        s.connect(self.sock_path)
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "robot.subscribe",
                               "params": {"hz": self.hz}}, separators=(",", ":")) + "\n").encode())
        raw = b""
        deadline = time.time() + 1.0
        while b"\n" not in raw and time.time() < deadline:
            chunk = s.recv(65536)
            if not chunk:
                break
            raw += chunk
        if b"\n" not in raw:
            s.close()
            self.reason = "subscribe_no_response"
            return False
        line = raw.split(b"\n", 1)[0]
        try:
            reply = json.loads(line.decode("utf-8", "replace"))
            accepted = isinstance(reply, dict) and (reply.get("result") or {}).get("accepted") is True
        except Exception:
            accepted = False
        if not accepted:
            s.close()
            self.reason = "subscribe_not_accepted"
            return False
        s.settimeout(0.0)
        self.sock = s
        self.buf = raw.split(b"\n", 1)[1]
        # A new subscription is a new stream: do not compare its `t` against the
        # previous stream's counter (robotd restart / t reset would lock out all frames).
        self.t = None
        self.frame = None
        self.recv_ns = None
        self.reason = "subscribed"
        return True

    def ingest(self, line, now_ns=None):
        """Validate one raw notification line; return True iff a newer state frame was cached."""
        now_ns = time.time_ns() if now_ns is None else now_ns
        try:
            msg = json.loads(line.decode("utf-8", "replace") if isinstance(line, (bytes, bytearray)) else line)
        except Exception:
            self.reason = "bad_json"
            return False
        if not isinstance(msg, dict) or msg.get("method") != "robot.state":
            self.reason = "not_robot_state_notification"
            return False
        st = msg.get("params")
        if not isinstance(st, dict):
            self.reason = "state_params_not_object"
            return False
        if type(st.get("t")) not in (int, float) or not math.isfinite(st["t"]):
            self.reason = "state_missing_monotonic_t"
            return False
        if self.t is not None and st["t"] <= self.t:
            self.reason = "state_repeated_or_reordered"
            return False
        safety = st.get("safety")
        move = st.get("move")
        if not isinstance(safety, dict) or type(safety.get("fallen")) is not bool:
            self.reason = "state_missing_safety_fallen"
            return False
        if not isinstance(move, dict):
            self.reason = "state_missing_move"
            return False
        self.frame = st
        self.recv_ns = now_ns
        self.t = st["t"]
        self.reason = "ok"
        return True

    def poll(self, now=None):
        """Non-blocking drain; reconnect once if the subscription socket died."""
        now = time.time() if now is None else now
        if self.sock is None:
            try:
                self.connect()
            except (OSError, ValueError):
                self.reason = "subscribe_unavailable"
                return None
        if self.sock is not None:
            try:
                while True:
                    chunk = self.sock.recv(65536)
                    if not chunk:
                        self.close()
                        self.reason = "subscribe_closed"
                        break
                    self.buf += chunk
            except (socket.timeout, BlockingIOError):
                # settimeout(0.0) raises BlockingIOError (an OSError subclass) when no
                # notification is buffered yet; that is normal idle, NOT a dead link.
                pass
            except OSError:
                self.close()
                self.reason = "subscribe_recv_error"
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                if line:
                    self.ingest(line)
        # Use a FRESH clock for snapshot: `now` was captured before recv() in the
        # 15 Hz loop, so passing it through would make recv_ns > now (negative age)
        # and reject every freshly arrived notification (error 120).
        return self.snapshot()

    def snapshot(self, now=None):
        now = time.time() if now is None else now
        if self.frame is None or self.recv_ns is None:
            return None
        age = now - self.recv_ns / 1e9
        if not -0.05 <= age <= self.max_age_s:
            self.reason = "state_stale"
            return None
        return self.frame

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None
        self.buf = b""


_STATE_SUB = RobotStateSubscriber()


def read_robot_state(now=None):
    """Read-only subscribe stream + policies/mode -> normalized bridge state."""
    now = time.time() if now is None else now
    sf = _STATE_SUB.poll(now)
    pf = rpc_read(ROBOT_SOCK, "robot.policies")
    mf = rpc_read(ROBOT_SOCK, "robot.mode")
    return br.normalize_robot_state(
        sf, (pf or {}).get("result"), (mf or {}).get("result"))


def frame_to_ring(raw, recv_ns=None):
    """Parse one tof.frame line into a validated ring_state with exactly one frame."""
    fr = ring.tof_frame(raw, recv_ns)
    if fr is None:
        return None, "not_tof_frame"
    now_ns = time.time_ns()
    z = ring.tof_zones(fr)
    m = ring.tof_metrics(fr, now_ns)
    rec = {"seq": fr["seq"], "freshness": ring.fresh(recv_ns, now_ns),
           "zones": z,
           "decision": "AVOID" if any(v is not None and v <= ring.NEAR_MM
                                      for k, v in z.items() if k.startswith("near")) else "IDLE",
           "age_s": m["age_s"] if m else None,
           "ranges_mm": m["ranges_mm"] if m else None,
           "valid": m["valid"] if m else None,
           "valid_count": m["valid_count"] if m else None,
           "center_min_m": m["center_min_m"] if m else None,
           "status_hist": {str(k): fr["status"].count(k) for k in sorted(set(fr["status"]))}}
    try:
        fc.validate_frame(rec, ring.TOF_FRAME_SCHEMA)
    except fc.FrameIncompleteError as e:
        return None, str(e)[:200]
    return {"tof": [rec], "daemon_ts": time.time(), "interval_s": 0.1,
            "ok": True, "camera": [], "imu": [], "mic": None, "errors": []}, None


def emit_guard(frames, emit, approved, gate_ok_flag):
    """Return (allowed_frames, reason). Whitelist + explicit approval + gate."""
    if not frames:
        return [], "empty"
    if emit and not approved:
        return [], "approval_required"
    if emit and not gate_ok_flag:
        return [], "gate_closed"
    if not emit:
        return [], "plan_only"
    bad = [f.get("method") for f in frames
           if not isinstance(f, dict) or f.get("method") not in OFFICIAL_NOTIFY_METHODS]
    if bad:
        return [], "method_not_whitelisted:%s" % ",".join(map(str, bad))
    return frames, "emit_ok"


def selftest():
    checks = []

    def ck(name, cond, detail=""):
        checks.append({"name": name, "ok": bool(cond), "detail": str(detail)[:180]})

    now = time.time()
    grid = [1000] * 64
    st = [5] * 64
    good = json.dumps({"method": "tof.frame", "params": {
        "seq": 7, "at_us": int(now * 1e6), "rows": 8, "cols": 8,
        "distance_mm": grid, "status": st}})
    rs, err = frame_to_ring(good.encode("utf-8"), time.time_ns())
    ck("good_frame_valid", rs is not None and rs["tof"][0]["valid_count"] == 64, err)
    ck("emit_plan_only_zero", emit_guard([{"method": "robot.move", "params": {}}],
                                        False, False, False)[1] == "plan_only")
    ck("emit_requires_approval", emit_guard([{"method": "robot.move", "params": {}}],
                                            True, False, True)[1] == "approval_required")
    ck("emit_requires_gate", emit_guard([{"method": "robot.move", "params": {}}],
                                        True, True, False)[1] == "gate_closed")
    ck("emit_whitelist", emit_guard([{"method": "robot.do", "params": {}}],
                                    True, True, True)[1] == "method_not_whitelisted:robot.do")
    ok_emit, why = emit_guard([{"method": "robot.move", "params": {}}], True, True, True)
    ck("emit_allowed", why == "emit_ok" and len(ok_emit) == 1)
    ck("reject_non_tof", frame_to_ring(b'{"method":"robot.state"}')[0] is None)
    ck("reject_bad_grid", frame_to_ring(json.dumps(
        {"method": "tof.frame", "params": {
            "seq": 1, "rows": 8, "cols": 8,
            "distance_mm": [1000] * 63, "status": [5] * 64}}).encode())[0] is None)
    bad_state = {"ranges_mm": [1000] * 64, "valid": [1] * 64, "age_s": 0.30, "seq": 1}
    d_bad = br.decide({}, {"tof": [bad_state], "daemon_ts": now}, False, now=now,
                      requested=[0.15, 0, 0])
    ck("stale_frame_zero_cmd", all(
        f["params"].get("vx") == 0.0 for f in d_bad["rpc_frames"]
        if f["method"] == "robot.move"), d_bad["verdict"])
    d_gate = br.decide({}, rs, False, now=now, requested=[0.15, 0, 0])
    ck("closed_gate_zero_cmd", d_gate["verdict"] == "GATE_BLOCKED" and all(
        f["params"].get("vx") == 0.0 for f in d_gate["rpc_frames"]
        if f["method"] == "robot.move"))
    ck("ring_state_ok_and_metrics", rs["ok"] is True and "tof_metrics" in d_gate)
    zf = heg.head_zero_frame()
    ck("head_zero_frame_whitelisted", zf["method"] == "robot.head"
       and set(zf["params"].keys()) == {"neck_pitch", "head_pitch", "head_yaw", "head_roll"}
       and all(v == 0.0 for v in zf["params"].values()), zf["params"])
    ck("tof_schema_age", ring.TOF_FRAME_SCHEMA.get("max_age_s") == 0.25)
    # Error 113: robot.state is a notification on robot.subscribe, not a callable RPC method.
    sub = RobotStateSubscriber(max_age_s=0.5)
    t0_ns = time.time_ns()
    t0_s = t0_ns / 1e9
    frame = {"t": 1.0, "autonomous": True, "policy": "walk",
             "safety": {"fallen": False}, "move": {"source": "autod"}}
    ck("legacy_rpc_state_error_rejected",
       not sub.ingest(json.dumps({"jsonrpc": "2.0", "id": 1,
                                  "error": {"code": -32601, "message": "unknown method"}}), t0_ns))
    ck("subscribe_accepts_state_notify",
       sub.ingest(json.dumps({"jsonrpc": "2.0", "method": "robot.state", "params": frame}), t0_ns))
    norm = br.normalize_robot_state(sub.snapshot(t0_s), {"enabled": True, "homed": True}, {})
    reasons = br.gate_ok(norm, rs, True, now=t0_s)[1]
    ck("no_false_fallen_or_pad_unknown",
       "fallen_unknown_or_true" not in reasons and "pad_driving" not in reasons, reasons)
    ck("ingest_rejects_reordered",
       not sub.ingest(json.dumps({"method": "robot.state", "params": dict(frame, t=0.9)}), t0_ns))
    ck("ingest_rejects_missing_fallen",
       not sub.ingest(json.dumps({"method": "robot.state", "params": {
           "t": 1.1, "move": {"source": "autod"}}}), t0_ns))
    ck("ingest_rejects_wrong_method",
       not sub.ingest(json.dumps({"method": "robot.policies", "params": frame}), t0_ns))
    ck("snapshot_rejects_stale", sub.snapshot(t0_s + 1.0) is None)
    # Error 120: loop `now` is sampled before recv(), so recv_ns can exceed `now`.
    sub_clock = RobotStateSubscriber(max_age_s=0.5)
    sub_clock.ingest(json.dumps({"method": "robot.state", "params": frame}), time.time_ns())
    ck("snapshot_tolerates_recv_after_now", sub_clock.snapshot(time.time() - 0.01) is not None)
    ck("snapshot_still_rejects_too_old", sub_clock.snapshot(time.time() - 1.0) is None)
    sub_bad = RobotStateSubscriber(max_age_s=0.5)
    sub_bad.ingest(json.dumps({"method": "robot.state", "params": {
        "t": 1.0, "safety": {"fallen": True}, "move": {"source": "pad"}}}), t0_ns)
    bad_reasons = br.gate_ok(
        br.normalize_robot_state(sub_bad.snapshot(t0_s), {"enabled": True, "homed": True}, {}),
        rs, True, now=t0_s)[1]
    ck("real_fallen_and_pad_still_block",
       "fallen_unknown_or_true" in bad_reasons and "pad_driving" in bad_reasons, bad_reasons)
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "guard.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"ts": 1000.0, "degrade": True}, f)
        ck("safety_degrade_active", safety_degrade(p, now=1001.0))
        ck("safety_degrade_stale_ignored", not safety_degrade(p, now=1020.0))
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"ts": 1000.0, "degrade": False}, f)
        ck("safety_degrade_off", not safety_degrade(p, now=1001.0))
    ck("degrade_decimates_not_queues", should_skip_frame(True, 0.10, 0.0)
       and not should_skip_frame(True, 0.25, 0.0)
       and not should_skip_frame(False, 0.10, 0.0))
    passed = sum(1 for c in checks if c["ok"])
    return {"verdict": "ALL_PASS" if passed == len(checks) else "FAIL",
            "passed": passed, "total": len(checks), "checks": checks}


def main():
    global STOP
    p = argparse.ArgumentParser()
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--json", action="store_true")
    p.add_argument("--hz", type=float, default=DEFAULT_HZ)
    p.add_argument("--seconds", type=float, default=None, help="run bounded seconds (test)")
    p.add_argument("--max-frames", type=int, default=None, help="run bounded frames (test)")
    p.add_argument("--plan-only", dest="emit", action="store_false", default=False)
    p.add_argument("--emit", action="store_true",
                   help="EXPLICIT physical intent emission (requires --approve)")
    p.add_argument("--approve", action="store_true", help=" approve physical intent emission")
    p.add_argument("--mount-calibrated", action="store_true", default=False)
    p.add_argument("--request", nargs=3, type=float, default=None, metavar=("VX", "VY", "VYAW"))
    p.add_argument("--floor-ref-m", type=float, default=None)
    p.add_argument("--evidence", help="write last decision summary JSON here")
    a = p.parse_args()
    if a.selftest:
        out = selftest()
        print(json.dumps(out, ensure_ascii=False, indent=2) if a.json else
              "\n".join("[%s] %s %s" % ("PASS" if c["ok"] else "FAIL", c["name"], c["detail"])
                        for c in out["checks"]) +
              "\n%s %d/%d" % (out["verdict"], out["passed"], out["total"]))
        return 0 if out["verdict"] == "ALL_PASS" else 1
    if a.emit and not a.approve:
        print("REFUSE: --emit requires --approve", file=sys.stderr)
        return 2
    signal.signal(signal.SIGTERM, _handle_sig)
    signal.signal(signal.SIGINT, _handle_sig)
    emitted_head = [False]

    def _recenter():
        if emitted_head[0]:
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.settimeout(0.5)
                s.connect(ROBOT_SOCK)
                s.sendall((json.dumps(heg.head_zero_frame(), separators=(",", ":")) + "\n").encode())
                s.close()
            except Exception:
                pass

    atexit.register(_recenter)

    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(max(0.05, 1.0 / max(a.hz, 1.0)))
    s.connect(TOF_SOCK)
    s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tof.stream"}) + "\n").encode())
    buf = b""
    robot = {}
    last_refresh = 0.0
    last_decision = None
    frames = 0
    t0 = time.time()
    period = 1.0 / max(a.hz, 1.0)
    degraded = False
    last_decide_t = None
    try:
        while not STOP:
            degraded = safety_degrade()
            period = 1.0 / (DEGRADE_HZ if degraded else max(a.hz, 1.0))
            now = time.time()
            if a.seconds is not None and now - t0 >= a.seconds:
                break
            if a.max_frames is not None and frames >= a.max_frames:
                break
            if not robot or now - last_refresh >= STATE_REFRESH_S:
                robot = read_robot_state(now)
                last_refresh = now
            try:
                raw = s.recv(65536)
            except socket.timeout:
                continue
            if not raw:
                break
            if should_skip_frame(degraded, time.time(), last_decide_t):
                buf = b""  # drop backlog; sleeping on a pushed stream only queues frames
                continue
            last_decide_t = time.time()
            buf += raw
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if not line:
                    continue
                recv_ns = time.time_ns()
                ring_state, err = frame_to_ring(line, recv_ns)
                frames += 1
                if ring_state is None:
                    last_decision = {"t": time.time(), "frame_error": err,
                                     "verdict": "FRAME_REJECTED", "rpc_frames": []}
                    continue
                d = br.decide(robot, ring_state, a.mount_calibrated,
                              requested=a.request, floor_ref_m=a.floor_ref_m)
                ok, why = emit_guard(d["rpc_frames"], a.emit, a.approve,
                                     d["verdict"] == "PLAN_READY")
                if ok:
                    ws = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    ws.settimeout(0.5)
                    ws.connect(ROBOT_SOCK)
                    for f in ok:
                        ws.sendall((json.dumps(f, separators=(",", ":")) + "\n").encode())
                        if f["method"] == "robot.head":
                            emitted_head[0] = True
                    ws.close()
                ev = d.get("tof_metrics") or {}
                last_decision = {"t": time.time(), "seq": ring_state["tof"][0].get("seq"),
                                 "verdict": d["verdict"], "reasons": d["reasons"],
                                 "emit": why, "tof_reason": ev.get("reason"),
                                 "center_min_m": ev.get("center_min_m"),
                                 "age_s": ev.get("age_s"),
                                 "rpc_frames": d["rpc_frames"]}
                if a.json:
                    print(json.dumps(last_decision, ensure_ascii=False, separators=(",", ":")),
                          flush=True)
                else:
                    print("CONSUMER seq=%s verdict=%s emit=%s tof=%s reasons=%s" % (
                        last_decision["seq"], d["verdict"], why, ev.get("reason"),
                        ",".join(d["reasons"])), flush=True)
            elapsed = time.time() - now
            if elapsed < period:
                time.sleep(period - elapsed)
    finally:
        try:
            s.close()
        except Exception:
            pass
        _STATE_SUB.close()
    if a.evidence:
        with open(a.evidence, "w", encoding="utf-8") as f:
            json.dump({"frames": frames, "elapsed_s": round(time.time() - t0, 3),
                       "hz": round(frames / max(time.time() - t0, 1e-6), 2),
                       "degraded": degraded,
                       "emit_mode": "emit" if a.emit else "plan_only",
                       "last": last_decision}, f, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
