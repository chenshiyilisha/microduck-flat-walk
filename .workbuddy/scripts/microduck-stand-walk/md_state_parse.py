"""从 robotctl monitor --json 的 NDJSON 行提取倾角/摔倒/odom —— 单一权威解析函数。

一手依据（duck-ipc-proto/src/lib.rs + robotctl/src/monitor.rs）：
  - monitor --json 直接打印原始 robot.state 通知行（Request），无 envelope
  - RobotState: t/move/head/policy/safety/loop/joints/targets/odom
    （move、loop 是 serde rename，内部叫 movement、control_loop）
  - SafetyState: fallen, limp, gravity[3]（upright≈[0,0,-1]）, gain, picked_up
  - OdomState: position[3]（米）, yaw
  - pitch=asin(g[0]), roll=asin(g[1]) —— 与 sim_home_tilt.py 反推同口径

纯函数、无副作用、不连板，便于 selftest 直接测。
"""
import json, math

def parse_state_line(line):
    """一行 NDJSON -> dict(pitch, roll, fallen, picked_up, pos, policy, raw_keys)；
    非 state 行 / 解析失败 -> None。gravity 缺失时 pitch/roll=None（不假判 0）。"""
    if not isinstance(line, str):
        return None
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        d = json.loads(line)
    except Exception:
        return None
    st = d
    # 兼容带 envelope 的上游版本（本版本 monitor --json 直接发原始 Request 行）
    for key in ("state", "result", "params"):
        if isinstance(st, dict) and key in st and isinstance(st[key], dict):
            st = st[key]
            break
    if not isinstance(st, dict) or "safety" not in st:
        return None
    safety = st.get("safety", {})
    if not isinstance(safety, dict):
        return None
    g = safety.get("gravity")
    pitch = roll = None
    if isinstance(g, (list, tuple)) and len(g) >= 3:
        try:
            pitch = math.degrees(math.asin(max(-1.0, min(1.0, float(g[0])))))
            roll = math.degrees(math.asin(max(-1.0, min(1.0, float(g[1])))))
        except Exception:
            pass
    odom = st.get("odom", {})
    pos = odom.get("position") if isinstance(odom, dict) else None
    # 🔴 2026-12-03：字段缺失保留 None，不能默认 False。
    # 旧版把「没采到 fallen」当「没摔倒」，与 md_verify_five 的 UNVERIFIED 口径相反。
    return dict(pitch=pitch, roll=roll,
                fallen=safety.get("fallen"),
                picked_up=safety.get("picked_up"),
                pos=pos, policy=st.get("policy"),
                raw_keys=list(st.keys())[:12])

if __name__ == "__main__":
    def _line(g, fallen=False, pos=None, picked=False):
        return json.dumps({"t": 1.0, "move": {}, "policy": "walk",
                           "safety": {"fallen": fallen, "limp": False,
                                      "gravity": g, "picked_up": picked},
                           "loop": {}, "odom": {"position": pos or [0, 0, 0], "yaw": 0}})
    ok = tot = 0
    def chk(name, cond, detail=""):
        global ok, tot
        tot += 1; ok += 1 if cond else 0
        print("  [%s] %-22s %s" % ("PASS" if cond else "FAIL", name, detail), flush=True)
    s = parse_state_line(_line([0, 0, -1]))
    chk("upright_zero", s is not None and abs(s["pitch"]) < 0.01 and abs(s["roll"]) < 0.01,
        "pitch=%s roll=%s" % (s and s["pitch"], s and s["roll"]))
    s = parse_state_line(_line([0.05, -0.03, -0.998]))
    chk("tilt_detect", s is not None and s["pitch"] > 2.5 and s["roll"] < -1.5,
        "pitch=%.2f roll=%.2f" % (s["pitch"], s["roll"]))
    s = parse_state_line(_line([0, 0, -1], fallen=True))
    chk("fallen_flag", s is not None and s["fallen"] is True, "fallen=%s" % (s and s["fallen"]))
    s = parse_state_line(_line([0, 0, -1], pos=[1.23, -0.45, 0]))
    chk("odom_pos", s is not None and s["pos"] == [1.23, -0.45, 0], "pos=%s" % (s and s["pos"]))
    s = parse_state_line(_line([0, 0, -1], picked=True))
    chk("picked_up", s is not None and s["picked_up"] is True, "picked=%s" % (s and s["picked_up"]))
    chk("neg_nonjson", parse_state_line("not json") is None, "nonjson rejected")
    chk("neg_no_safety", parse_state_line('{"policy":"walk"}') is None, "no safety rejected")
    s = parse_state_line(json.dumps({"safety": {"fallen": False}}))
    chk("neg_missing_grav", s is not None and s["pitch"] is None, "gravity缺 -> pitch=None 不假判0")
    s = parse_state_line(json.dumps({"safety": {"gravity": [0, 0, -1]}}))
    chk("neg_missing_fallen_not_false", s is not None and s["fallen"] is None,
        "fallen 缺 -> None（不许默认 False 假判没摔倒）")
    s = parse_state_line(json.dumps({"safety": {"fallen": False,
                                               "gravity": [0, 0, -1]}}))
    chk("neg_missing_picked_not_false", s is not None and s["picked_up"] is None,
        "picked_up 缺 -> None（旧版默认 False 会假判没被提起）")
    print("SELFTEST %d/%d %s" % (ok, tot, "ALL_PASS" if ok == tot else "FAIL"), flush=True)
    raise SystemExit(0 if ok == tot else 1)
