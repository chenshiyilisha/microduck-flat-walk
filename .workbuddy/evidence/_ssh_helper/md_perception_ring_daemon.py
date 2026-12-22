#!/usr/bin/env python3
"""MicroDuck 全硬件感知环常驻守护进程（基于 md_perception_ring_v3.run）。

设计护栏（不重写采集逻辑，只加循环与状态落盘）：
- 直接复用 v3 已验证的 run()：摄像头 + ToF + i2c 头 IMU + 麦克风输入 + 音频输出。
- 零 intent、零 robotd 写、零关节物理；quack-on-avoid 默认关闭，不制造声音。
- 每轮状态原子写 /tmp/md-perception-ring/state.json（先写 .tmp 再 rename）。
- flock 单实例，避免双开抢摄像头/dsnoop/i2c。
- systemd 可按开关启停：systemctl start|stop|status md-perception-ring。
- 感知结果当前不进 65D 策略 obs（OBS_LEN=65）；接策略需改 obs 并重训，不在本环范围。
"""
import argparse
import fcntl
import json
import os
import signal
import sys
import time
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import md_perception_ring_v3 as ring  # noqa: E402

STATE_DIR = Path(os.environ.get("MD_RING_STATE_DIR", "/tmp/md-perception-ring"))
STATE_FILE = STATE_DIR / "state.json"
LOCK_FILE = STATE_DIR / "daemon.lock"

STOP = False


def _handle_sig(signum, _frame):
    global STOP
    STOP = True


def atomic_write(path, text):
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def main():
    global STOP
    signal.signal(signal.SIGTERM, _handle_sig)
    signal.signal(signal.SIGINT, _handle_sig)

    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=5.0, help="每轮最小间隔秒")
    ap.add_argument("--camera", type=int, default=1)
    ap.add_argument("--tof", type=int, default=5)
    ap.add_argument("--imu", type=int, default=2)
    ap.add_argument("--mic", action="store_true", help="开启第4路麦克风输入")
    ap.add_argument("--mic-ms", type=int, default=1500)
    ap.add_argument("--quack-on-avoid", action="store_true")
    ap.add_argument("--once", action="store_true", help="只跑一轮后退出（验收用）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    lf = open(LOCK_FILE, "w")
    try:
        fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("RING_DAEMON another instance holds", LOCK_FILE, flush=True)
        return 2

    round_no = 0
    ok_rounds = 0
    try:
        while not STOP:
            t0 = time.time()
            round_no += 1
            try:
                r = ring.run(a.camera, a.tof, a.imu, a.quack_on_avoid, a.mic, a.mic_ms)
            except Exception as e:
                r = {"ok": False, "errors": ["run: %s: %s" % (type(e).__name__, str(e)[:200])]}
            r["round"] = round_no
            r["daemon_ts"] = time.time()
            r["interval_s"] = a.interval
            if r.get("ok"):
                ok_rounds += 1
            atomic_write(STATE_FILE, json.dumps(r, ensure_ascii=False, separators=(",", ":")))
            summary = (
                "RING_DAEMON round=%d ok=%s cam=%d/%d imu=%d/%d tof=%d/%d mic=%s errors=%s"
                % (
                    round_no,
                    r.get("ok"),
                    r.get("camera_ok", 0),
                    r.get("n_camera", 0),
                    r.get("imu_ok", 0),
                    r.get("n_imu", 0),
                    r.get("n_tof", 0),
                    r.get("n_tof", 0),
                    "ON" if r.get("mic_ok") else "OFF",
                    r.get("errors", []),
                )
            )
            if a.json:
                print(json.dumps(r, ensure_ascii=False, separators=(",", ":")), flush=True)
            else:
                print(summary, flush=True)
            if a.once:
                return 0 if r.get("ok") else 1
            wait = a.interval - (time.time() - t0)
            if wait > 0:
                deadline = time.time() + wait
                while not STOP and time.time() < deadline:
                    time.sleep(min(0.2, deadline - time.time()))
    finally:
        try:
            fcntl.flock(lf, fcntl.LOCK_UN)
        except Exception:
            pass
        lf.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
