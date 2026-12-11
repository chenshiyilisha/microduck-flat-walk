"""板上执行：触点测试采集。只读，不改配置、不供 5V、不写 GPIO。

一次订阅 /run/tofd/tof.sock（tof.stream），循环 N 轮：每轮扫 i2c-3 的
0x18/0x6A/0x52（正对照+目标）+ 收一帧 tof.frame。用户临时搭线时边碰边跑，
落地 JSON 供 md_tof_touch_judge 判。口令不进本脚本，由 runner sudo -S 注入。
"""
import os
import fcntl
import ctypes
import json
import socket
import time

I2C_RDWR = 0x0707  # aarch64 /usr/include/linux/i2c-dev.h
I2C_M_RD = 0x0001
I2C_BUS = "/dev/i2c-3"
# ⚠️ Linux i2c-dev ioctl 用 7-bit 地址。VL53L5CX 数据手册的 0x52 是 8-bit
# (写 0x52 / 读 0x53)，7-bit = 0x52 >> 1 = 0x29。正对照 0x18/0x6A 同为 7-bit。
# 旧版写 0x52 ⇒ 探测的是不存在的地址 ⇒ 芯片真在线也报 tof_absent（2026-12-03 实测踩坑）。
PROBE_ADDRS = (0x18, 0x6A, 0x29)
TOF_SOCK = "/run/tofd/tof.sock"
RESULT_PATH = "/tmp/md_tof_touch_result.json"
STATUS_VALID = (5, 9)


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


def frame_summary(params):
    if not isinstance(params, dict):
        return None
    dist = params.get("distance_mm") or []
    status = params.get("status") or []
    n = len(status)
    valid = sum(1 for i in range(min(n, len(dist)))
                if status[i] in STATUS_VALID and dist[i] > 0)
    return {
        "rows": params.get("rows", 0),
        "cols": params.get("cols", 0),
        "distance_mm": dist,
        "status": status,
        "valid_count": valid,
    }


def run(rounds=6, gap=0.5):
    ack_sets, scan_err = [], None
    stream, stream_err = None, None
    frames_by_round = [[] for _ in range(rounds)]

    sk = None
    try:
        sk = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sk.settimeout(gap + 0.5)
        sk.connect(TOF_SOCK)
        sk.sendall(json.dumps({"jsonrpc": "2.0", "id": 1,
                               "method": "tof.stream", "params": {}}).encode() + b"\n")
        f = sk.makefile("rb")
        first = f.readline()
        if first:
            try:
                resp = json.loads(first.decode("utf-8", "replace"))
                stream = resp.get("result") if isinstance(resp, dict) else None
                if resp.get("error"):
                    stream_err = "rpc_error:" + str(resp["error"])
            except Exception as exc:
                stream_err = "bad_response:%s" % exc
        else:
            stream_err = "empty_response"

        # 首应答之后是 tof.frame 通知流；逐轮读，触点不稳时某一轮抓到即可
        if stream is not None:
            for i in range(rounds):
                acked, err = scan()
                ack_sets.append(acked)
                if err and not scan_err:
                    scan_err = err
                line = f.readline()
                if line:
                    try:
                        msg = json.loads(line.decode("utf-8", "replace"))
                        if msg.get("method") == "tof.frame":
                            s = frame_summary(msg.get("params"))
                            if s:
                                frames_by_round[i].append(s)
                    except Exception:
                        pass
                print("round %d/%d acked=%s frames=%d valid=%d" % (
                    i + 1, rounds, ",".join(acked), len(frames_by_round[i]),
                    max((x["valid_count"] for x in frames_by_round[i]), default=0)), flush=True)
    except Exception as exc:
        stream_err = "socket_fail:%s" % exc
        # socket 失败也要把 I2C 扫描做完，保留正对照证据
        ack_sets = []
        for i in range(rounds):
            acked, err = scan()
            ack_sets.append(acked)
            if err and not scan_err:
                scan_err = err
            print("round %d/%d acked=%s (no tofd socket)" % (
                i + 1, rounds, ",".join(acked)), flush=True)
    finally:
        if sk is not None:
            try:
                sk.close()
            except Exception:
                pass

    result_rounds = []
    for i in range(rounds):
        result_rounds.append({
            "acked": ack_sets[i] if i < len(ack_sets) else [],
            "scan_error": scan_err if i == 0 else None,
            "stream": stream if i == 0 else None,
            "stream_error": stream_err if i == 0 else None,
            "frames": frames_by_round[i],
        })
    with open(RESULT_PATH, "w") as fh:
        json.dump(result_rounds, fh, indent=2, ensure_ascii=False)
    print("\nRESULT " + json.dumps(result_rounds, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    import sys
    n = 6
    if len(sys.argv) > 2 and sys.argv[1] == "--rounds":
        try:
            n = max(1, min(30, int(sys.argv[2])))
        except ValueError:
            n = 6
    run(rounds=n)
