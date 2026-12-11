"""板上执行：用 fcntl.ioctl(I2C_RDWR=0x0707) 扫全部 I2C 总线，只读。"""
import os, fcntl, ctypes, json

I2C_RDWR = 0x0707  # aarch64 /usr/include/linux/i2c-dev.h L35
I2C_M_RD = 0x0001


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


def main():
    buses = {}
    tof_on = []
    for name in ["i2c-0", "i2c-2", "i2c-3", "i2c-4", "i2c-6"]:
        path = "/dev/" + name
        try:
            fd = os.open(path, os.O_RDWR)
        except OSError as e:
            buses[name] = {"error": "errno=%d" % e.errno}
            continue
        acked = []
        try:
            for a in range(0x03, 0x78):
                if probe(fd, a):
                    acked.append("0x%02X" % a)
        finally:
            os.close(fd)
        buses[name] = {"acked": acked}
        if "0x52" in acked:
            tof_on.append(name)
        print("%s -> %s" % (name, acked), flush=True)

    result = {"buses": buses, "tof_on": tof_on}
    with open("/tmp/md_i2c_scan_result.json", "w") as f:
        json.dump(result, f, indent=2)
    print("\nRESULT " + json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
