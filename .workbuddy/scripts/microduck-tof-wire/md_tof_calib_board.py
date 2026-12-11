"""板上执行：测距标定原始帧采集。只读订阅 tofd，不写寄存器/不改配置。

与 md_tof_touch_board.py 的区别：保留每帧完整 64 区 distance_mm/status（标定
要用中心 4x4 的分布与中位数），不做 valid_count 摘要。真值由 PC 侧提供，
板上脚本不知道也不猜真值 —— 判据与被测值分离。

I2C 正对照扫描保留（0x18 codec / 0x6A IMU / 0x29 ToF 7-bit），证明扫描方法可信。
口令不进本脚本，由 runner sudo -S 注入。
"""
import os
import fcntl
import ctypes
import json
import socket

I2C_RDWR = 0x0707
I2C_M_RD = 0x0001
I2C_BUS = "/dev/i2c-3"
PROBE_ADDRS = (0x18, 0x6A, 0x29)   # 7-bit；0x52 是 8-bit 写法（2026-12-03 踩坑）
TOF_SOCK = "/run/tofd/tof.sock"
RESULT_PATH = "/tmp/md_tof_calib_result.json"
EXPECTED_ZONES = 64


class I2cMsg(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_ushort), ("flags", ctypes.c_ushort),
                ("len", ctypes.c_ushort), ("buf", ctypes.c_void_p)]


class I2cRdwrData(ctypes.Structure):
    _fields_ = [("msgs", ctypes.c_void_p), ("nmsgs", ctypes.c_uint)]


def probe(fd, addr):
    buf = ctypes.create_string_buffer(1)
    msg = I2cMsg(addr=addr, flags=I2C_M_RD, len=1, buf=ctypes.addressof(buf))
    data = I2cRdwrData(msgs=ctypes.addressof(msg), nmsgs=1)
    try:
        fcntl.ioctl(fd, I2C_RDWR, data)
        return True
    except OSError:
        return False


def scan():
    try:
        fd = os.open(I2C_BUS, os.O_RDWR)
    except OSError as exc:
        return [], "open_errno=%d" % exc.errno
    try:
        return ["0x%02X" % a for a in PROBE_ADDRS if probe(fd, a)], None
    finally:
        os.close(fd)


def raw_frame(params):
    if not isinstance(params, dict):
        return None
    dist, status = params.get("distance_mm") or [], params.get("status") or []
    if len(dist) != EXPECTED_ZONES or len(status) != EXPECTED_ZONES:
        return None
    return {"rows": params.get("rows", 0), "cols": params.get("cols", 0),
            "distance_mm": list(dist), "status": list(status)}


def run(frames=30, gap=0.15):
    acked, scan_err = scan()
    stream, stream_err = None, None
    out_frames = []
    sk = None
    try:
        sk = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sk.settimeout(max(3.0, gap * frames + 3.0))
        sk.connect(TOF_SOCK)
        sk.sendall(json.dumps({"jsonrpc": "2.0", "id": 1,
                               "method": "tof.stream", "params": {}}).encode() + b"\n")
        f = sk.makefile("rb")
        first = f.readline()
        if first:
            resp = json.loads(first.decode("utf-8", "replace"))
            stream = resp.get("result") if isinstance(resp, dict) else None
            if resp.get("error"):
                stream_err = "rpc_error:" + str(resp["error"])
        else:
            stream_err = "empty_response"

        if stream is not None:
            while len(out_frames) < frames:
                line = f.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line.decode("utf-8", "replace"))
                    if msg.get("method") == "tof.frame":
                        rf = raw_frame(msg.get("params"))
                        if rf:
                            out_frames.append(rf)
                except Exception:
                    pass
    except Exception as exc:
        stream_err = "socket_fail:%s" % exc
    finally:
        if sk is not None:
            try:
                sk.close()
            except Exception:
                pass

    result = {"acked": acked, "scan_error": scan_err,
              "stream": stream, "stream_error": stream_err,
              "frame_count": len(out_frames), "frames": out_frames}
    with open(RESULT_PATH, "w") as fh:
        json.dump(result, fh, ensure_ascii=False)
    print("CALIB_CAPTURE frames=%d acked=%s stream=%s" %
          (len(out_frames), ",".join(acked), (stream or {}).get("sensor")), flush=True)
    print("RESULT_PATH " + RESULT_PATH, flush=True)


if __name__ == "__main__":
    import sys
    n = 30
    if len(sys.argv) > 2 and sys.argv[1] == "--frames":
        try:
            n = max(1, min(300, int(sys.argv[2])))
        except ValueError:
            n = 30
    run(frames=n)
