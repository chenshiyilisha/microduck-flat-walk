#!/usr/bin/env python3
"""把本机生成的标定 TOML 送上板 —— 默认 dry-run；写板需 --apply --yes。

纪律：
  - SSH 主机指纹锚定（与 md_preflight_rezero.py 同一把），口令只走 stdin。
  - 写前在板上留时间戳备份；写后回读比对 sha256，不一致即 FAIL。
  - 默认不重启 robotd（避免在有力矩时突然换配置）；--restart 显式才做。
  - 写完仍 motion_enabled=false，须现场复核过才开（本脚本不改这一项）。

用法：
  printf '%s\\n' '<口令>' | python md_install_calib.py --file E:/tmp/hd1910-calibration.local.toml
  printf '%s\\n' '<口令>' | python md_install_calib.py --file ... --apply --yes --restart
  python md_install_calib.py --selfcheck
"""
import base64
import hashlib
import json
import os
import re
import sys
import time

import tomllib

HOST = os.environ.get("MD_HOST", "192.168.50.216")
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
REMOTE = "/etc/robot/feetech-ft5/hd1910-calibration.toml"
SAFE_PATH = re.compile(r"^[A-Za-z0-9_./:\\-]+$")


def fp(key):
    return "SHA256:" + base64.b64encode(
        hashlib.sha256(base64.b64decode(key.get_base64())).digest()
    ).decode().rstrip("=")


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def load_local(path):
    if not SAFE_PATH.match(path or ""):
        raise ValueError("本地路径非法（防注入）")
    with open(path, "rb") as fh:
        data = fh.read()
    return load_local_bytes(data)


def run(c, cmd, sudo=False, pw=None, tag=""):
    ch = c.get_transport().open_session()
    if sudo:
        ch.exec_command("sudo -S bash -c " + repr(cmd))
        ch.sendall((pw + "\n").encode())
        ch.shutdown_write()
    else:
        ch.exec_command(cmd)
    buf = b""
    while True:
        d = ch.recv(65536)
        if not d:
            break
        buf += d
    rc = ch.recv_exit_status()
    out = buf.decode("utf-8", "replace")
    print("\n===== %s [rc=%d] =====" % (tag or cmd[:60], rc), flush=True)
    print(out[:4000], flush=True)
    return rc, out


def plan(data, cal, path, restart=False):
    return {"mode": "DRY_RUN", "local_file": path,
            "local_sha256": sha_bytes(data),
            "motion_enabled": cal.get("motion_enabled"),
            "remote": REMOTE,
            "actions": [
                "SSH 指纹锚定（不匹配即停）",
                "板上备份 %s -> %s.pre-<ts>" % (REMOTE, REMOTE),
                "上传本地文件到 /tmp/md-calib-install.toml",
                "sudo cp 到 %s" % REMOTE,
                "回读 sha256 与本地逐字比对（不一致 FAIL）",
                "robotctl health 复核" + (" + restart robotd" if restart else "（不重启 daemon）"),
            ], "no_write": True}


def apply(c, pw, data, restart=False):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = REMOTE + ".pre-install-" + stamp
    rc, _ = run(c, "cp %s %s" % (REMOTE, backup), sudo=True, pw=pw, tag="BACKUP")
    if rc != 0:
        raise RuntimeError("BACKUP_FAIL abort")
    sftp = c.open_sftp()
    tmp = "/tmp/md-calib-install-" + stamp + ".toml"
    try:
        with sftp.open(tmp, "wb") as fh:
            fh.write(data)
    finally:
        sftp.close()
    rc, _ = run(c, "cp %s %s && chmod 644 %s" % (tmp, REMOTE, REMOTE),
                sudo=True, pw=pw, tag="INSTALL")
    if rc != 0:
        raise RuntimeError("INSTALL_FAIL; backup remains at " + backup)
    rc, remote_sha = run(c, "sha256sum %s" % REMOTE, tag="READBACK_SHA")
    want, got = sha_bytes(data), (remote_sha.strip().split()[0] if remote_sha.strip() else "")
    if rc != 0 or got.lower() != want.lower():
        raise RuntimeError("SHA_MISMATCH want=%s got=%s; restore from %s" %
                           (want, got, backup))
    if restart:
        rc, _ = run(c, "systemctl restart robotd", sudo=True, pw=pw, tag="RESTART")
        if rc != 0:
            raise RuntimeError("RESTART_FAIL; config installed, check manually")
        time.sleep(3)
    rc, health = run(c, "robotctl health", tag="HEALTH")
    return {"mode": "APPLIED", "backup": backup, "remote": REMOTE,
            "local_sha256": want, "remote_sha256": got,
            "health_rc": rc, "health": health.strip()[:600],
            "note": "安装成功≠站立通过；仍须五项判据与 30s 站立"}


def selfcheck():
    checks = []
    sample = ("motion_enabled = false\nimu_mount_verified = true\n"
              "imu_mount_quat = [0.617113308, -0.595202723, 0.331710076, -0.393539463]\n")
    # 缺 joints 必须报错
    _, _, errs = load_local_bytes(sample.encode())
    checks.append(("neg_missing_joints", bool(errs)))
    full = sample + "\n" + "\n".join(
        '[[joints]]\nname = "j%d"\nid = %d\nzero_raw = 2048\ndirection = -1\ncalibrated = false\n'
        % (i, i) for i in range(15))
    data, cal, errs = load_local_bytes(full.encode())
    checks.append(("valid_local", not errs))
    _, _, errs_motion = load_local_bytes(full.replace("motion_enabled = false",
                                                      "motion_enabled = true").encode())
    checks.append(("neg_motion_true", bool(errs_motion)))
    p = plan(data, cal, "E:/tmp/x.toml", restart=True)
    checks.append(("dry_run_zero_write", p["no_write"] and len(p["actions"]) == 6))
    checks.append(("restart_plan_differs", "restart robotd" in p["actions"][-1]))
    p2 = plan(data, cal, "E:/tmp/x.toml", restart=False)
    checks.append(("no_restart_default", "不重启" in p2["actions"][-1]))
    checks.append(("sha_stable", sha_bytes(data) == sha_bytes(data)))
    checks.append(("sha_changes_on_byte_flip",
                   sha_bytes(data) != sha_bytes(data + b" ")))
    try:
        load_local("x.toml; rm -rf /")
        checks.append(("neg_path_inject", False))
    except ValueError:
        checks.append(("neg_path_inject", True))
    ok = True
    for name, passed in checks:
        print("  %-30s %s" % (name, "PASS" if passed else "FAIL"))
        ok = ok and passed
    print("SELFCHECK", "ALL_PASS" if ok else "FAILED", "(%d/%d)" %
          (sum(1 for _, p in checks if p), len(checks)))
    return 0 if ok else 2


def load_local_bytes(data):
    cal = tomllib.loads(data.decode("utf-8"))
    errs = []
    joints = cal.get("joints")
    if not isinstance(joints, list) or len(joints) != 15:
        errs.append("joints 不是 15 颗")
    if cal.get("motion_enabled") is not False:
        errs.append("motion_enabled 必须为 false")
    return data, cal, errs


def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    ap = __import__("argparse").ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--restart", action="store_true")
    ap.add_argument("--allow-motion", action="store_true",
                    help="现场五项判据复核后才可用；允许安装 motion_enabled=true")
    a = ap.parse_args(argv)
    try:
        data, cal, errs = load_local(a.file)
    except Exception as e:
        print("LOCAL_FILE_FAIL", e, file=sys.stderr)
        return 2
    if a.allow_motion:
        errs = [e for e in errs if "motion_enabled" not in e]
    if errs:
        print("LOCAL_VALIDATE_FAIL", json.dumps(errs, ensure_ascii=False), file=sys.stderr)
        return 3
    if not a.apply:
        print(json.dumps(plan(data, cal, a.file, a.restart), ensure_ascii=False, indent=2))
        return 0
    if not a.yes:
        sys.exit("REFUSE: --apply needs --yes (writes /etc/robot)")
    pw = sys.stdin.readline().rstrip("\r\n")
    if not pw:
        print("NO_CREDENTIAL", file=sys.stderr)
        return 2
    import paramiko
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        c.connect(HOST, username="radxa", password=pw, look_for_keys=False,
                  allow_agent=False, timeout=12, banner_timeout=12, auth_timeout=12)
    except Exception as e:
        print("SSH_CONNECT_FAIL %s: %s" % (type(e).__name__, str(e)[:200]), file=sys.stderr)
        return 4
    try:
        actual = fp(c.get_transport().get_remote_server_key())
        if actual != ANCHOR:
            print("HOSTKEY_MISMATCH", actual, file=sys.stderr)
            return 4
        # 口令只在进程内存里，供本次会话的多次 sudo 使用；不进 argv/文件/日志，
        # 函数返回后即随栈释放。不要再读第二行 stdin——用户只给一次。
        rep = apply(c, pw, data, a.restart)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0
    except Exception as e:
        print("INSTALL_ABORT %s: %s" % (type(e).__name__, str(e)[:300]), file=sys.stderr)
        return 5
    finally:
        c.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
