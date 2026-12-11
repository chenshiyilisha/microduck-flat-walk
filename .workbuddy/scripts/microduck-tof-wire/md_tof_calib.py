"""本地 runner：板上采原始帧 -> 注入真值 -> 判据 -> 累积点 -> 多点拟合。

用法（口令只从 stdin 读，不进 argv/文件/日志；MD_HOST 覆盖 IP）：
  # 采一个已知距离点（靶距 mm、靶材 white/gray、光照 dark/ambient）
  printf '<口令>\\n' | MD_HOST=<IP> PY md_tof_calib.py --true-mm 500 --target white --ambient dark --frames 30
  # 多点拟合（读累积文件）
  PY md_tof_calib.py --fit [--points <累积文件>]
  PY md_tof_calib.py selftest

真值由 --true-mm 外部给定；板上采集脚本不知道真值，判据不从被测值自洽。
累积文件默认 .workbuddy/evidence/tof-calib-20261203/points.json（相对项目根）。
"""
import os
import sys
import json
import hashlib
import base64
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import md_tof_calib_judge as judge  # noqa: E402

DEFAULT_HOST = "192.168.50.216"
HOST = os.environ.get("MD_HOST", DEFAULT_HOST)
FINGERPRINT_ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
BOARD_SCRIPT = "/tmp/md_tof_calib_board.py"
BOARD_RESULT = "/tmp/md_tof_calib_result.json"
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
DEFAULT_POINTS = os.path.join(PROJECT_ROOT, ".workbuddy", "evidence",
                              "tof-calib-20261203", "points.json")


def fingerprint_ssh_key(key):
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")


def load_points(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, list) else []
    except Exception:
        return []


def append_point(path, point):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pts = load_points(path)
    pts.append(point)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(pts, fh, ensure_ascii=False, indent=2)
    return len(pts)


def dryrun_selftest():
    """端到端 dry-run：合成 64 区帧 + 外部注入真值，走 runner 全链。

    不是纯函数测试：走的就是真机 main 用的 process_capture + compute_fit，
    覆盖 append_point 落盘 -> 按 tier 过滤 -> 最小二乘拟合。
    """
    import tempfile
    failures = []
    tmpdir = tempfile.mkdtemp(prefix="md-tof-calib-dryrun-")

    def report(name, cond, detail=""):
        ok = bool(cond)
        if not ok:
            failures.append(name + " " + detail)
        print("DRYRUN %-36s %s %s" % (name, "PASS" if ok else "FAIL", detail))

    def synth(true, measured, nframes=3, acked=None):
        cap = {"frames": [judge._frame(true, measured) for _ in range(nframes)],
               "acked": acked if acked is not None else ["0x18", "0x6A", "0x29"],
               "frame_count": nframes, "stream": {"sensor": "VL53L5CX"}}
        return cap

    # 正对照：3 个真值点按 datasheet 容差内实测，全链应 usable=3、fit ok
    pts_path = os.path.join(tmpdir, "points-good.json")
    cases = [(200, 205), (400, 408), (700, 710)]
    for true, measured in cases:
        v, p, n = process_capture(synth(true, measured), true, "white", "dark",
                                  3, None, pts_path)
        report("point_%dmm_PASS" % true, v["tier"] == "PASS", v["tier"])
    good = compute_fit(pts_path)
    fit = good["fit"]
    report("runner_end_to_end_usable_3", good["total"] == 3 and good["usable"] == 3,
           "total=%d usable=%d" % (good["total"], good["usable"]))
    report("runner_fit_ok", fit.get("ok") is True, str(fit.get("reason", "")))
    report("runner_fit_scale_near_1", 0.97 < fit.get("scale", 0) < 1.03,
           "scale=%.4f" % fit.get("scale", 0))
    report("runner_fit_offset_reasonable", abs(fit.get("offset_mm", 999)) < 30,
           "offset=%.2f" % fit.get("offset_mm", 999))

    # 负对照 1：不写 tier 的旧点集 -> usable=0 -> fit 必须 False
    # （证明"tier 随点落盘"这处修复是真实生效的，不是装饰）
    old_bug_path = os.path.join(tmpdir, "points-old-bug.json")
    with open(old_bug_path, "w", encoding="utf-8") as fh:
        json.dump([{"true_mm": t, "measured_mm": m} for t, m in cases], fh)
    old = compute_fit(old_bug_path)
    report("neg_no_tier_usable_zero", old["usable"] == 0 and old["fit"]["ok"] is False,
           "usable=%d" % old["usable"])

    # 负对照 2：实测超 datasheet 容差 -> tier FAIL -> 不进可用点
    fail_path = os.path.join(tmpdir, "points-fail.json")
    v_bad, p_bad, _ = process_capture(synth(500, 700), 500, "white", "dark", 3, None, fail_path)
    fb = compute_fit(fail_path)
    report("neg_out_of_tolerance_FAIL", v_bad["tier"] == "FAIL", v_bad["tier"])
    report("neg_fail_point_excluded", fb["usable"] == 0 and fb["fit"]["ok"] is False,
           "usable=%d" % fb["usable"])

    # 负对照 3：缺板上正对照设备 0x18 -> PRECONDITION_FAIL，且不得进拟合
    guard_path = os.path.join(tmpdir, "points-guard.json")
    vg, pg, _ = process_capture(synth(200, 205, acked=["0x6A", "0x29"]),
                                200, "white", "dark", 3, None, guard_path)
    fg = compute_fit(guard_path)
    report("neg_missing_i2c_positive_guard",
           vg.get("capture_guard") == "PRECONDITION_FAIL:positive_missing"
           and vg["tier"] == "PRECONDITION_FAIL", vg["tier"])
    report("neg_guard_point_excluded", fg["usable"] == 0, "usable=%d" % fg["usable"])

    # 负对照 4：零有效中心区（status=0 残留）-> UNVERIFIED，不进拟合
    zero_path = os.path.join(tmpdir, "points-zero.json")
    zero_frame = judge._frame(200, 205)
    zero_frame["status"] = [0] * judge.ZONE_COUNT
    cap0 = {"frames": [zero_frame] * 3, "acked": ["0x18", "0x6A", "0x29"], "frame_count": 3}
    v0, p0, _ = process_capture(cap0, 200, "white", "dark", 3, None, zero_path)
    f0 = compute_fit(zero_path)
    report("neg_status0_residual_UNVERIFIED", v0["tier"] == "UNVERIFIED", v0["tier"])
    report("neg_zero_point_excluded", f0["usable"] == 0, "usable=%d" % f0["usable"])

    print("DRYRUN %d/%d %s" % (
        11 - len(failures), 11, "ALL_PASS" if not failures else "FAIL"))
    return 0 if not failures else 1


def selftest():
    py = sys.executable
    failures = []
    r = subprocess.run([py, os.path.join(HERE, "md_tof_calib_judge.py"), "selftest"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        failures.append("judge selftest rc=%d" % r.returncode)
    print("judge CLI:", (r.stdout or "").strip().splitlines()[-1] if r.stdout.strip() else "")

    # CLI 真跑：好点 JSON -> PASS
    good = json.dumps(judge._point(500, 505))
    r2 = subprocess.run([py, os.path.join(HERE, "md_tof_calib_judge.py")],
                        input=good, capture_output=True, text=True)
    try:
        v = json.loads(r2.stdout)["tier"]
    except Exception:
        v = "PARSE_ERROR"
    if v != "PASS":
        failures.append("judge CLI good tier=%s" % v)
    print("judge CLI good tier:", v)

    # 负对照 CLI：偏离点必须 FAIL
    bad = json.dumps(judge._point(500, 700))
    r3 = subprocess.run([py, os.path.join(HERE, "md_tof_calib_judge.py")],
                        input=bad, capture_output=True, text=True)
    try:
        bv = json.loads(r3.stdout)["tier"]
    except Exception:
        bv = "PARSE_ERROR"
    if bv != "FAIL":
        failures.append("judge CLI bad tier=%s" % bv)
    print("judge CLI bad tier:", bv)

    # 拟合 CLI 真跑
    fit_in = json.dumps({"points": [
        {"true_mm": 500, "measured_mm": 505}, {"true_mm": 1000, "measured_mm": 1012}]})
    r4 = subprocess.run([py, os.path.join(HERE, "md_tof_calib_judge.py")],
                        input=fit_in, capture_output=True, text=True)
    try:
        ok = json.loads(r4.stdout)["ok"]
    except Exception:
        ok = False
    if not ok:
        failures.append("fit CLI not ok")
    print("fit CLI ok:", ok)

    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print("SELFTEST ALL_PASS")
    # 端到端 dry-run（runner 全链，非纯函数），失败并入 selftest rc。
    dry_rc = dryrun_selftest()
    if dry_rc != 0:
        failures.append("dryrun rc=%d" % dry_rc)
    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    return 0


def process_capture(capture, true_mm, target, ambient, frames, temp_c, points_path):
    """runner 处理链单一权威：capture -> point -> judge -> guard -> append。

    真机 main 与 --dry-run 共用同一段代码，dry-run 才算是真跑 runner 路径，
    而不是只测纯函数。2026-12-03 抓出：旧版内联代码 append 的 point 没写
    tier，而 do_fit 只收 tier==PASS 的点 ⇒ 真机多点拟合永远 usable=0 假绿。
    """
    point = {"true_mm": true_mm, "target": target, "ambient": ambient,
             "temp_c": temp_c, "frames": capture.get("frames", []),
             "capture": {k: capture.get(k) for k in
                         ("acked", "scan_error", "stream", "stream_error", "frame_count")}}
    verdict = judge.judge_point(point)
    # 采集层正对照：0x18/0x6A 缺一，判据直接 PRECONDITION_FAIL
    acked = set(capture.get("acked") or [])
    if not {"0x18", "0x6A"}.issubset(acked):
        verdict["capture_guard"] = "PRECONDITION_FAIL:positive_missing"
        verdict["tier"] = judge._worse(verdict["tier"], "PRECONDITION_FAIL")
    # 判据输出键是 measured（见 judge_point._finalize）；runner 落盘键是
    # measured_mm（compute_fit 读它）。历史 bug：两边写错 ⇒ 真机拟合永远
    # usable=0 却显示 ok，端到端 dry-run 才抓得到。
    if verdict.get("measured") is not None:
        point["measured_mm"] = verdict["measured"]
    # 🔴 必须把 tier 随点落盘：do_fit 按 tier==PASS 过滤可用点。
    point["tier"] = verdict["tier"]
    n = append_point(points_path, point)
    return verdict, point, n


def compute_fit(points_path):
    """结构化结果版拟合，供 CLI 与 dry-run 共用（do_fit 只负责打印+rc）。"""
    pts = load_points(points_path)
    usable = [{"true_mm": p.get("true_mm"), "measured_mm": p.get("measured_mm")}
              for p in pts if p.get("tier") == "PASS"
              and isinstance(p.get("measured_mm"), (int, float))]
    return {"points_file": points_path, "total": len(pts), "usable": len(usable),
            "fit": judge.fit_compensation(usable)}


def do_fit(points_path):
    r = compute_fit(points_path)
    print("POINTS_FILE", r["points_file"], "total=", r["total"], "usable=", r["usable"])
    print(json.dumps(r["fit"], ensure_ascii=False, indent=2))
    return 0


def main(argv):
    if "--fit" in argv:
        p = DEFAULT_POINTS
        if "--points" in argv:
            try:
                p = argv[argv.index("--points") + 1]
            except IndexError:
                pass
        return do_fit(p)

    def arg(name, default=None, cast=str):
        if name in argv:
            try:
                return cast(argv[argv.index(name) + 1])
            except (IndexError, ValueError):
                return default
        return default

    true_mm = arg("--true-mm", None, float)
    target = arg("--target", "white")
    ambient = arg("--ambient", "dark")
    frames = arg("--frames", 30, int)
    temp_c = arg("--temp-c", None, float)
    points_path = arg("--points", DEFAULT_POINTS)
    if true_mm is None:
        print("NEED_TRUE_MM: --true-mm <已知靶距mm>")
        return 2

    password = sys.stdin.readline().rstrip("\n")
    if not password:
        print("NO_CREDENTIAL")
        return 2
    try:
        import paramiko
    except ImportError:
        print("PARAMIKO_MISSING: use .venv-mjlab/Scripts/python.exe")
        return 3

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        print("CONNECT", HOST, flush=True)
        client.connect(HOST, username="radxa", password=password,
                       look_for_keys=False, allow_agent=False, timeout=15)
        fp = fingerprint_ssh_key(client.get_transport().get_remote_server_key())
        print("FINGERPRINT", fp, flush=True)
        if fp != FINGERPRINT_ANCHOR:
            print("FINGERPRINT_MISMATCH expected", FINGERPRINT_ANCHOR)
            return 4

        sftp = client.open_sftp()
        sftp.put(os.path.join(HERE, "md_tof_calib_board.py"), BOARD_SCRIPT)
        cmd = "sudo -S -p '' python3 -u %s --frames %d 2>&1" % (BOARD_SCRIPT, frames)
        stdin, stdout, stderr = client.exec_command(cmd, timeout=120)
        stdin.write(password + "\n")
        stdin.flush()
        stdin.channel.shutdown_write()
        out = stdout.read().decode("utf-8", "replace")
        rc = stdout.channel.recv_exit_status()
        print("=== BOARD (rc=%d) ===" % rc)
        print(out.rstrip() or "(empty)")
        capture = None
        if rc == 0:
            try:
                with sftp.file(BOARD_RESULT, "r") as fh:
                    capture = json.loads(fh.read().decode("utf-8"))
            except Exception as exc:
                print("PULL_FAIL", exc)
        sftp.close()

        if capture is None:
            print("VERDICT UNVERIFIED (no evidence pulled)")
            return 5
        verdict, point, n = process_capture(
            capture, true_mm, target, ambient, frames, temp_c, points_path)
        print("\n=== VERDICT ===")
        print(json.dumps(verdict, ensure_ascii=False, indent=2))
        print("POINT_APPENDED n=%d path=%s" % (n, points_path))
        return 0
    finally:
        client.close()
        password = ""
        print("SESSION_CLOSED")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(selftest())
    sys.exit(main(sys.argv[1:]))
