#!/usr/bin/env python3
"""Host-side runner for md_body_explore.py: one command = full sense snapshot + eye PNG.

Zero physical writes. Uploads nothing persistent to the board: the board-side
script is piped over stdin, runs once, writes /tmp artifacts, and the host pulls
them back and renders the IMX219 UYVY frame into a PNG.

Usage:
  python md_body_explore_fetch.py            # full sense pass + PNG
  python md_body_explore_fetch.py --selftest
"""
import argparse
import base64
import hashlib
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from md_body_explore import PHYSICAL_WRITE_TOKENS, selftest as probe_selftest, uyvy_to_rgb_pixel  # noqa: E402

EVIDENCE = ROOT / ".workbuddy" / "evidence"
BOARD_SCRIPT = HERE / "md_body_explore.py"


def import_paramiko():
    try:
        import paramiko
        return paramiko
    except ImportError as e:
        raise RuntimeError("paramiko requires project .venv-mjlab/Scripts/python.exe") from e


def connect():
    """Own SSH transport: read stdout BEFORE recv_exit_status, and use SFTP for large files.

    Error 143: md_control69_clients.ssh() calls recv_exit_status() before out.read();
    a >2 MB stdout fills the paramiko channel window and deadlocks forever.
    """
    paramiko = import_paramiko()
    import md_control69_clients as c
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cli.connect(c.BOARD, username=c.USER, password=c.password(), timeout=12,
                allow_agent=False, look_for_keys=False)
    return cli


def run(cli, cmd, timeout=90):
    _, out, err = cli.exec_command(cmd, timeout=timeout)
    body = out.read().decode("utf-8", "replace")
    errs = err.read().decode("utf-8", "replace")
    return out.channel.recv_exit_status(), body, errs


def uyvy_to_png(raw: bytes, width: int, height: int, rotate: int, out: Path):
    """Convert packed UYVY (2 px / 4 B) to RGB PNG using numpy + PIL on host."""
    import numpy as np
    from PIL import Image
    need = width * height * 2
    if len(raw) < need:
        raise ValueError("uyvy short: %d < %d" % (len(raw), need))
    buf = np.frombuffer(raw[:need], dtype=np.uint8).reshape(height, width // 2, 4)
    u = buf[:, :, 0].astype(np.float32) - 128.0
    v = buf[:, :, 2].astype(np.float32) - 128.0
    y0 = buf[:, :, 1].astype(np.float32) - 16.0
    y1 = buf[:, :, 3].astype(np.float32) - 16.0
    rgb = np.empty((height, width, 3), dtype=np.uint8)
    rgb[:, 0::2, 0] = np.rint(np.clip(1.164 * y0 + 1.596 * v, 0, 255)).astype(np.uint8)
    rgb[:, 0::2, 1] = np.rint(np.clip(1.164 * y0 - 0.392 * u - 0.813 * v, 0, 255)).astype(np.uint8)
    rgb[:, 0::2, 2] = np.rint(np.clip(1.164 * y0 + 2.017 * u, 0, 255)).astype(np.uint8)
    rgb[:, 1::2, 0] = np.rint(np.clip(1.164 * y1 + 1.596 * v, 0, 255)).astype(np.uint8)
    rgb[:, 1::2, 1] = np.rint(np.clip(1.164 * y1 - 0.392 * u - 0.813 * v, 0, 255)).astype(np.uint8)
    rgb[:, 1::2, 2] = np.rint(np.clip(1.164 * y1 + 2.017 * u, 0, 255)).astype(np.uint8)
    img = Image.fromarray(rgb, "RGB")
    if rotate:
        # media.frame rotate=90 means the sensor is physically rotated; undo for upright view.
        img = img.rotate(int(rotate), expand=True)
    img.save(out)
    return {"width": img.width, "height": img.height, "sha256_16": hashlib.sha256(out.read_bytes()).hexdigest()[:16]}


def selftest():
    checks = []

    def ck(name, cond, detail=""):
        checks.append({"name": name, "ok": bool(cond), "detail": detail})

    p = probe_selftest()
    ck("board_probe_selftest", p["ok"], "%d/%d" % (p["passed"], p["total"]))
    src = BOARD_SCRIPT.read_text(encoding="utf-8")
    bad = [t for t in PHYSICAL_WRITE_TOKENS if t in src]
    ck("board_script_zero_physical_write", not bad, str(bad))
    host_src = Path(__file__).read_text(encoding="utf-8")
    bad2 = [t for t in PHYSICAL_WRITE_TOKENS if t in host_src]
    ck("host_runner_zero_physical_write", not bad2, str(bad2))
    import re
    literal_pw = ("pass" + r"word\s*=\s*['\"]")
    ck("no_credentials_in_source", all(("MD_SSH_" + "PASS") not in s
                                       and not re.search(literal_pw, s)
                                       for s in (src, host_src)))
    # Exact UYVY contract on host vectorised path
    import numpy as np
    raw = bytes([128, 235, 128, 128, 128, 128, 128, 128])
    arr = np.frombuffer(raw, dtype=np.uint8).reshape(1, 2, 4)
    y0 = arr[0, 0, 1].astype(float) - 16
    r = int(np.clip(round(1.164 * y0 + 1.596 * (arr[0, 0, 2] - 128)), 0, 255))
    ck("host_uyvy_matches_probe_pixel", r == uyvy_to_rgb_pixel(bytes([128, 235, 128, 128]), 0)[0])
    return {"ok": all(c["ok"] for c in checks), "passed": sum(c["ok"] for c in checks),
            "total": len(checks), "checks": checks}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--tag", default=time.strftime("%Y%m%d-%H%M%S"))
    ap.add_argument("--mic-ms", type=int, default=800)
    ap.add_argument("--no-eye", action="store_true")
    ap.add_argument("--no-mic", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        r = selftest()
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1

    cli = connect()
    try:
        b64 = base64.b64encode(BOARD_SCRIPT.read_bytes()).decode()
        out_json = "/tmp/md_body_explore_%s.json" % a.tag
        out_eye = "/tmp/md_body_eye_%s.uyvy" % a.tag
        flags = "--out %s --eye %s --mic-ms %d" % (out_json, out_eye, a.mic_ms)
        if a.no_eye:
            flags += " --no-eye"
        if a.no_mic:
            flags += " --no-mic"
        cmd = "echo %s | base64 -d | python3 - %s" % (b64, flags)
        rc, o, e = run(cli, cmd, timeout=90)
        if rc != 0:
            print("BOARD_PROBE_FAIL rc=%s stderr=%s stdout=%s" % (rc, e[:600], o[:600]))
            return 1
        sftp = cli.open_sftp()
        try:
            json_path = EVIDENCE / ("body_explore_%s.json" % a.tag)
            sftp.get(out_json, str(json_path))
            data = json.loads(json_path.read_text(encoding="utf-8"))
            eye_png = None
            if not a.no_eye and data["senses"]["vision"].get("ok"):
                raw_path = EVIDENCE / ("body_explore_eye_%s.uyvy" % a.tag)
                sftp.get(out_eye, str(raw_path))
                v = data["senses"]["vision"]
                png_path = EVIDENCE / ("body_explore_eye_%s.png" % a.tag)
                try:
                    eye_png = uyvy_to_png(raw_path.read_bytes(), v["width"], v["height"],
                                          v.get("rotate") or 0, png_path)
                    eye_png["path"] = str(png_path)
                except Exception as ex:
                    eye_png = {"error": str(ex)[:160]}
        finally:
            sftp.close()
    finally:
        cli.close()

    brief = {"ts": data["ts"], "senses_ok": data["senses_ok"],
             "json": str(json_path), "eye_png": eye_png}
    d = data["senses"]["depth"]
    if d.get("ok"):
        brief["depth"] = {"zones_mm": d["zones_mm"], "front_center_min_mm": d["front_center_min_mm"],
                          "valid_count": d["valid_count"], "raw_min_mm": d["raw_min_mm"],
                          "too_close_fraction": d["too_close_fraction"],
                          "near_field_note": d["near_field_note"], "ascii": d["ascii"]}
    vi = data["senses"]["vestibular"]
    brief["vestibular"] = {"hz": vi.get("hz"), "accel_mean_mps2": vi.get("accel_mean_mps2")}
    pr = data["senses"]["proprioception"]
    brief["health"] = pr["health"]
    brief["policy"] = (pr.get("state") or {}).get("policy")
    brief["hearing"] = {k: data["senses"]["hearing"].get(k)
                        for k in ("ok", "peak_rms", "events", "frames")}
    print(json.dumps(brief, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
