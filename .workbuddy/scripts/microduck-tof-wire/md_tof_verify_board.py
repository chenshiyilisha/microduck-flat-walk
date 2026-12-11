"""板上执行：I2C 扫描（只认 aarch64 ioctl 0x0707）+ tofd 日志 + 服务状态。

只读，不写 GPIO、不供 5V、不改任何配置。结果落 /tmp/md_tof_verify_result.json 并打印 RESULT 行。
口令不在本脚本出现；由 runner 以 sudo -S stdin 注入。
"""
import os
import fcntl
import ctypes
import json
import subprocess

I2C_RDWR = 0x0707  # /usr/include/linux/i2c-dev.h L35，aarch64；x86 常见 0x4807 会全 ENOTTY
I2C_M_RD = 0x0001
BUSES = ("i2c-0", "i2c-2", "i2c-3", "i2c-4", "i2c-6")
RESULT_PATH = "/tmp/md_tof_verify_result.json"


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


def scan_buses():
    lines = []
    errors = []
    for name in BUSES:
        path = "/dev/" + name
        try:
            fd = os.open(path, os.O_RDWR)
        except OSError as exc:
            errors.append("%s: open errno=%d" % (name, exc.errno))
            lines.append("%s -> OPEN_FAIL errno=%d" % (name, exc.errno))
            continue
        acked = []
        try:
            for addr in range(0x03, 0x78):
                if probe(fd, addr):
                    acked.append("0x%02X" % addr)
        finally:
            os.close(fd)
        lines.append("%s -> %s" % (name, acked))
    return lines, errors


def read_service():
    try:
        out = subprocess.run(["systemctl", "status", "tofd", "--no-pager"],
                             capture_output=True, text=True, timeout=20)
        return (out.stdout or "") + (out.stderr or "")
    except Exception as exc:
        return "SERVICE_READ_FAIL:%s" % exc


def read_log():
    try:
        out = subprocess.run(["journalctl", "-u", "tofd", "-n", "80", "--no-pager"],
                             capture_output=True, text=True, timeout=30)
        return (out.stdout or "") + (out.stderr or "")
    except Exception as exc:
        return "LOG_READ_FAIL:%s" % exc


def main():
    lines, errors = scan_buses()
    result = {
        "scan_text": "\n".join(lines),
        "tofd_log": read_log(),
        "service_status": read_service(),
        "vin_volts": None,  # 板上无 sysfs 电源节点；电压由用户万用表实量后回填，不猜
        "scan_errors": errors,
        "ioctl": "0x%04X" % I2C_RDWR,
    }
    for line in lines:
        print(line, flush=True)
    with open(RESULT_PATH, "w") as handle:
        json.dump(result, handle, indent=2, ensure_ascii=False)
    print("\nRESULT " + json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
