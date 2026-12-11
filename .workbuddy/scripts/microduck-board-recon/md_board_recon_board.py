#!/usr/bin/env python3
"""板侧只读侦察：socket 权限、用户组、Python 依赖、磁盘、监听端口、BLE 状态。

原则：
  - 不改任何配置 / 寄存器 / 文件；只 stat、systemctl show、ss、id、importlib.find_spec。
  - 对 unix socket 只做 connect + 立即 close，不发送任何 RPC。
  - 输出单行 JSON 到 stdout；错误走 stderr。
"""
import grp
import importlib.util
import json
import os
import pwd
import re
import shutil
import stat
import subprocess
from pathlib import Path

SOCKETS = {
    "media": "/run/mediad/media.sock",
    "config": "/run/configd.sock",
    "robotd": "/run/robotd.sock",
}
USERS = ("btd", "robot", "radxa", "root")


def run(cmd, timeout=8):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip(), "err": p.stderr.strip()[:300]}
    except Exception as e:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(e).__name__, str(e)[:200])}


def gid_name(gid):
    try:
        return grp.getgrgid(gid).gr_name
    except KeyError:
        return "gid:%d" % gid


def socket_stat(path):
    try:
        st = os.stat(path)
        return {
            "exists": True,
            "mode": stat.S_IMODE(st.st_mode),
            "uid": st.st_uid,
            "user": pwd.getpwuid(st.st_uid).pw_name,
            "gid": st.st_gid,
            "group": gid_name(st.st_gid),
        }
    except Exception as e:
        return {"exists": False, "error": "%s: %s" % (type(e).__name__, str(e)[:160])}


def user_info(name):
    try:
        pw = pwd.getpwnam(name)
        groups = os.getgrouplist(name, pw.pw_gid)
        return {
            "exists": True,
            "uid": pw.pw_uid,
            "user": name,
            "pgid": pw.pw_gid,
            "pgroup": gid_name(pw.pw_gid),
            "groups": [gid_name(g) for g in groups],
        }
    except Exception as e:
        return {"exists": False, "error": "%s: %s" % (type(e).__name__, str(e)[:160])}


def unit_flags(unit):
    r = run(["systemctl", "show", unit + ".service", "-p", "ExecStart", "-p", "User",
             "-p", "Group", "--no-pager"], timeout=10)
    text = r["out"]
    flags = {}
    for key in ("allow-user", "allow-group"):
        m = re.search(r"--" + re.escape(key) + r"(?:=|\s+)([^\s]+)", text)
        flags[key] = m.group(1).split(",") if m else []
    return {"rc": r["rc"], "exec_start": text, "allow_user": flags["allow-user"],
            "allow_group": flags["allow-group"], "err": r["err"]}


def connect_probe(user, path):
    info = user_info(user)
    if not info.get("exists"):
        return {"status": "USER_MISSING"}
    setpriv = shutil.which("setpriv")
    if not setpriv:
        return {"status": "SETPRIV_UNAVAILABLE"}
    code = ("import socket,sys;"
            "s=socket.socket(socket.AF_UNIX);s.settimeout(1.0);"
            "s.connect(sys.argv[1]);s.close()")
    cmd = [setpriv, "--reuid", str(info["uid"]), "--regid", str(info["pgid"]),
           "--init-groups", "python3", "-c", code, path]
    r = run(cmd, timeout=6)
    if r["rc"] == 0:
        return {"status": "CONNECT_OK"}
    lines = [ln.strip() for ln in (r["err"] or r["out"]).splitlines() if ln.strip()]
    return {"status": "CONNECT_DENIED", "err": lines[-1][:160] if lines else ""}


def deps():
    out = {}
    for name in ("zxingcpp", "numpy", "PIL"):
        try:
            spec = importlib.util.find_spec(name)
            out[name] = bool(spec is not None)
        except Exception:
            out[name] = False
    return out


def disk():
    r = run(["df", "-h", "/opt/robot", "/tmp"], timeout=6)
    return r["out"]


def running_units():
    r = run(["systemctl", "list-units", "--type=service", "--state=running",
             "--no-pager", "--plain"], timeout=10)
    keep = ("robotd", "configd", "btd", "mediad", "tofd", "webrtc", "padd", "updater")
    return [line for line in r["out"].splitlines() if any(k in line for k in keep)]


def listeners():
    r = run(["ss", "-lntp"], timeout=8)
    lines = r["out"].splitlines()
    return {
        "count": max(0, len(lines) - 1),
        "webrtc": [ln for ln in lines if ":8443" in ln],
        "selected": [ln for ln in lines if any(
            p in ln for p in (":22 ", ":80 ", ":443 ", ":8443", ":5555", ":8080"))],
    }


def ble():
    if not shutil.which("bluetoothctl"):
        return {"status": "BLUETOOTHCTL_UNAVAILABLE"}
    r = run(["bluetoothctl", "show"], timeout=6)
    keep = ("Powered", "Discoverable", "Pairable", "Pairing")
    return {"status": "OK" if r["rc"] == 0 else "RC_%s" % r["rc"],
            "lines": [ln.strip() for ln in r["out"].splitlines()
                      if any(k in ln for k in keep)]}


def identities():
    out = {}
    for name in ("robotd", "mediad", "configd", "tofd"):
        p = Path("/run/%s/identity.json" % name)
        try:
            out[name] = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            out[name] = None
    return out


def main():
    facts = {
        "provenance": "BOARD_READONLY_RECON",
        "sockets": {k: socket_stat(v) for k, v in SOCKETS.items()},
        "users": {u: user_info(u) for u in USERS},
        "groups": {g: {"exists": g in [x.gr_name for x in grp.getgrall()]}
                   for g in ("robot", "btd")},
        "configd": unit_flags("configd"),
        "connect": {
            "%s->%s" % (u, k): connect_probe(u, SOCKETS[k])
            for u in ("btd", "radxa", "robot") for k in ("media", "config")
        },
        "deps": deps(),
        "disk": disk(),
        "running_units": running_units(),
        "listeners": listeners(),
        "ble": ble(),
        "identities": identities(),
    }
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
