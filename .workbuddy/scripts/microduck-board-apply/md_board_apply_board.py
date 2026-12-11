#!/usr/bin/env python3
"""板侧执行器（root 下运行）：最小必要上板变更，幂等，只读/写入边界清晰。

写入范围严格限定：
  1. btd 用户补充组 robot（usermod -aG）
  2. /opt/robot/wifi-qr/ 目录 + 6 个 py 文件 + .venv（pip 装 zxingcpp/numpy/pillow）
不碰：固件、configd.service、robotd.toml、寄存器、BLE PIN、8080/8443 监听。
"""
import argparse
import grp
import hashlib
import json
import os
import pwd
import shutil
import subprocess
from pathlib import Path

SRC = Path("/tmp/md-wifi-qr-src")
DST = Path("/opt/robot/wifi-qr")
VENV = DST / ".venv"
MODULES = (
    "md_wifi_qr_parse.py", "md_wifi_qr_decode.py", "md_wifi_qr_ipc.py",
    "md_wifi_qr_state.py", "md_wifi_qr_run.py", "verify_board.py",
)
DEPS = ("zxing-cpp", "numpy", "pillow")


def run(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[-1200:],
                "err": p.stderr.strip()[-800:]}
    except Exception as e:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(e).__name__, str(e)[:200])}


def as_btd(cmd, timeout=180):
    pw = pwd.getpwnam("btd")
    prefix = ["setpriv", "--reuid", str(pw.pw_uid), "--regid", str(pw.pw_gid),
              "--init-groups"]
    return run(prefix + cmd, timeout=timeout)


def group_list(name):
    pw = pwd.getpwnam(name)
    return [grp.getgrgid(g).gr_name for g in os.getgrouplist(name, pw.pw_gid)]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def preflight():
    return {
        "btd_groups_before": group_list("btd"),
        "robot_gid": grp.getgrnam("robot").gr_gid,
        "python": run(["python3", "--version"]),
        "ensurepip": run(["python3", "-c", "import ensurepip;print(ensurepip.version())"]),
        "pip": run(["python3", "-m", "pip", "--version"]),
        "setpriv": shutil.which("setpriv"),
        "dst_exists": DST.exists(),
        "venv_exists": VENV.exists(),
        "src_files": {n: (SRC / n).exists() for n in MODULES},
    }


def apply_changes():
    report = {"preflight": preflight(), "steps": {}, "deployed": {}, "verify": {}}
    pre = report["preflight"]

    if "robot" in pre["btd_groups_before"]:
        report["steps"]["usermod"] = {"rc": 0, "out": "already_member", "err": ""}
    else:
        report["steps"]["usermod"] = run(["usermod", "-aG", "robot", "btd"], timeout=30)
    report["btd_groups_after"] = group_list("btd")

    report["steps"]["mkdir"] = run(["mkdir", "-p", str(DST)])
    pw = pwd.getpwnam("btd")
    gid = grp.getgrnam("robot").gr_gid
    report["steps"]["chown_dir"] = run(["chown", "%s:%d" % (pw.pw_name, gid), str(DST)])
    report["steps"]["chmod_dir"] = run(["chmod", "0755", str(DST)])

    for name in MODULES:
        src, dst = SRC / name, DST / name
        shutil.copy2(src, dst)
        os.chown(dst, pw.pw_uid, gid)
        os.chmod(dst, 0o644)
        report["deployed"][name] = sha256(dst)

    report["steps"]["venv"] = as_btd(["python3", "-m", "venv", str(VENV)], timeout=240)
    py = str(VENV / "bin" / "python")
    report["steps"]["pip"] = as_btd(
        [py, "-m", "pip", "install", "--disable-pip-version-check", *DEPS], timeout=420)
    if report["steps"]["pip"]["rc"] != 0:
        report["steps"]["pip_mirror"] = as_btd(
            [py, "-m", "pip", "install", "--disable-pip-version-check",
             "-i", "https://pypi.tuna.tsinghua.edu.cn/simple", *DEPS], timeout=420)

    report["verify"]["id"] = as_btd(["id"])
    report["verify"]["deps"] = as_btd(
        [py, "-c", "import zxingcpp,numpy,PIL;print('IMPORT_OK')"])
    report["verify"]["board"] = as_btd([py, str(DST / "verify_board.py")], timeout=40)
    report["deployed_python"] = py
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()
    if args.verify:
        report = {"verify": {"board": as_btd(
            ["python3", str(SRC / "verify_board.py")], timeout=40)},
            "btd_groups_after": group_list("btd")}
    else:
        report = apply_changes() if args.apply else {"preflight": preflight()}
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
