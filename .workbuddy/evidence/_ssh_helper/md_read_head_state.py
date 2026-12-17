#!/usr/bin/env python3
"""Read-only: dump busStatus native head joints goal vs actual, plus guard.
Usage: python3 md_read_head_state.py. Never writes.
"""
import socket, json

s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.settimeout(8)
s.connect("/run/robotd.sock")
s.sendall((json.dumps({"jsonrpc":"2.0","id":1,"method":"robot.busStatus"}) + "\n").encode())
buf = b""
while True:
    c = s.recv(65536)
    if not c:
        break
    buf += c
    if b"\n" in buf:
        break
s.close()
d = json.loads(buf.decode(errors="replace").strip().split("\n")[0]).get("result") or {}
n = d.get("native") or {}
g = d.get("home_start_guard") or {}
print("guard: tilt=%.3f err=%.3f ready=%s" % (
    g.get("tilt_deg", -1), g.get("max_joint_error_deg", -1), g.get("ready")))
print("policy_enabled=%s phase=%s homed=%s torque=%s" % (
    d.get("policy_enabled"), d.get("phase"), d.get("homed"), n.get("torque_enabled")))
print("action_scale=%s hold_scale=%s walk_scale=%s" % (
    d.get("action_scale"), d.get("hold_action_scale"), d.get("walk_action_scale")))
j = {x["id"]: x for x in n.get("joints", [])}
for i, name in ((30,"neck_pitch"),(31,"head_pitch"),(32,"head_yaw"),(33,"head_roll")):
    x = j.get(i, {})
    print("id%d %-11s raw=%s rad=%s goal_raw=%s goal_rad=%s" % (
        i, name, x.get("position_raw"), x.get("position_rad"),
        x.get("goal_raw"), x.get("goal_rad")))
print("native keys:", [k for k in n.keys() if any(w in k.lower() for w in ("head","goal","target","hold","torque"))])
