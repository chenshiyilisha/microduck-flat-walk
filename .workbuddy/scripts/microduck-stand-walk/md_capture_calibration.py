#!/usr/bin/env python3
"""SSH 上板只读抓 robot.busCommand{"action":"calibration-status"}。

为什么需要它（control.48 一手源码）：
  - `robotd/src/feetech_commissioning.rs:31-70` 定义 `BusCommand::CalibrationStatus`；
    `:180-192` 把它放在 commissioning 模式检查**之前**，所以只读、不占 UART、不需要停服务。
  - CLI 等价命令 `robotd bus calibration-status`（`robotd/src/main.rs:302-315,1070-1076`）
    也是经 `/run/robotd.sock` 发给同一个 IPC；本工具不依赖 robotctl 是否有该子命令。
  - 回包含 calibration_path / calibration / uncalibrated_joints / imu_source /
    motion_validation / note；bus IMU 的 mount 在 calibration.imu_mount_* 顶层字段，
    `imu_mount` 子对象只在 module IMU 时出现（feetech_commissioning.rs:360-379）。

安全边界：
  - 方法和 params 都写死，只接受 `calibration-status` 这一种 action；无写寄存器、无 sudo、
    无服务重启、无私钥生成。
  - SSH 主机指纹锚定；口令 stdin 一次读入，不进 argv/文件/日志。

用法：
  printf '%s\\n' '<口令>' | python md_capture_calibration.py --samples 3 \
      --out E:/tmp/md-calibration-status.ndjson
  python md_capture_calibration.py --selfcheck
"""
import argparse
import base64
import hashlib
import json
import os
import sys
import time

HOST = os.environ.get("MD_HOST", "192.168.50.216")
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
SOCK = "/run/robotd.sock"
METHOD = "robot.busCommand"
ACTION = "calibration-status"
MAX_SAMPLES = 30
RPC_LINE = json.dumps({"jsonrpc": "2.0", "id": 1, "method": METHOD,
                       "params": {"action": ACTION}},
                      separators=(",", ":"))

REMOTE_PY = (
    'import socket,json,sys;'
    's=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);'
    's.settimeout(2);'
    's.connect(sys.argv[1]);'
    'f=s.makefile("rwb");'
    'f.write((sys.argv[2]+"\\n").encode());'
    'f.flush();'
    'print(f.readline().decode("utf-8",errors="replace"))'
)


def fp(key):
    """与 md_capture_busstatus.py 完全一致。"""
    raw = base64.b64decode(key.get_base64())
    return "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")


def remote_cmd():
    """固定 socket + 固定方法 + 固定 action，杜绝命令注入与参数漂移。"""
    return "python3 -c '%s' %s '%s'" % (REMOTE_PY, SOCK, RPC_LINE)


def parse_reply(text):
    """JSON-RPC 一行回包 → (status, result_or_error)。缺字段一律不猜。"""
    if not text or not text.strip():
        return "EMPTY_REPLY", None
    try:
        obj = json.loads(text)
    except (ValueError, TypeError):
        return "BAD_REPLY", None
    if not isinstance(obj, dict) or obj.get("jsonrpc") != "2.0":
        return "BAD_REPLY", None
    if "error" in obj:
        return "RPC_ERROR", obj.get("error")
    if "result" not in obj:
        return "BAD_REPLY", None
    return "OK", obj["result"]


def write_bundle(out, replies, captured_at, host):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        for item in replies:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    meta = {
        "captured_at_epoch": captured_at,
        "captured_at_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(captured_at)),
        "source": "robot.busCommand calibration-status over /run/robotd.sock",
        "host": host,
        "method": METHOD,
        "action": ACTION,
        "samples": len(replies),
        "ok_samples": sum(1 for r in replies if r["status"] == "OK"),
        "hostkey_policy": "pinned-at-connect",
        "note": "只读；不打开 UART、不进 commissioning 模式；口令不落盘",
    }
    mp = os.path.splitext(out)[0] + ".meta.json"
    with open(mp, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    return meta


def selfcheck():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, got, want))

    cmd = remote_cmd()
    ck("cmd_fixed_socket", SOCK in cmd, True)
    ck("cmd_fixed_method", METHOD in cmd, True)
    ck("cmd_fixed_action", '"action":"%s"' % ACTION in cmd, True)
    ck("cmd_no_capture", '"action":"capture"' in cmd, False)
    ck("cmd_no_verify_imu", "verify-imu" in cmd, False)
    ck("cmd_no_shell_chain", not any(x in cmd for x in (";rm", "&&", "|sh", "`")), True)
    ck("cmd_stable", cmd == remote_cmd(), True)
    line = json.loads(RPC_LINE)
    ck("rpc_method", line["method"] == METHOD, True)
    ck("rpc_params_exact", line["params"] == {"action": ACTION}, True)

    good = json.dumps({"jsonrpc": "2.0", "id": 1,
                       "result": {"calibration_path": "/etc/robot/x.toml"}})
    st, val = parse_reply(good)
    ck("parse_ok", st == "OK" and "calibration_path" in val, True)
    ck("parse_rpc_error", parse_reply(json.dumps({"jsonrpc": "2.0", "id": 1,
                                                 "error": {"code": -32601}}))[0], "RPC_ERROR")
    for bad in ("", "not json", "{}", '{"jsonrpc":"1.0","result":{}}',
                '{"jsonrpc":"2.0","id":1}'):
        ck("neg_parse_%s" % (bad[:8] or "empty"), parse_reply(bad)[0] != "OK", True)
    # 负对照：action / 方法 / 路径改坏必须红
    ck("neg_action_tamper", ACTION == "capture", False)
    ck("neg_method_tamper", METHOD == "robot.busStatus", False)
    ck("neg_socket_tamper", SOCK == "/tmp/robotd.sock", False)

    ok = all(passed for _, passed, _, _ in checks)
    for name, passed, got, want in checks:
        print("  [%-4s] %-24s got=%s want=%s" %
              ("PASS" if passed else "FAIL", name, got, want))
    print("SELFCHECK %d/%d %s" % (sum(1 for _, p, _, _ in checks if p),
                                  len(checks), "ALL_PASS" if ok else "FAILED"))
    return 0 if ok else 2


def main():
    ap = argparse.ArgumentParser(description="只读抓 calibration-status（零位/方向/IMU 快照）")
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--interval", type=float, default=0.15)
    ap.add_argument("--out", default=r"E:\tmp\md-calibration-status.ndjson")
    ap.add_argument("--host", default=HOST)
    args = ap.parse_args()
    if args.selfcheck:
        return selfcheck()
    if not 1 <= args.samples <= MAX_SAMPLES:
        print("samples 必须 1..%d" % MAX_SAMPLES, file=sys.stderr)
        return 2
    if not 0.0 <= args.interval <= 5.0:
        print("interval 必须 0..5", file=sys.stderr)
        return 2
    pw = sys.stdin.readline().rstrip("\r\n")
    if not pw:
        print("NO_CREDENTIAL", file=sys.stderr)
        return 2

    import paramiko

    class Pinned(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            got = fp(key)
            print("HOSTKEY " + ("MATCH" if got == ANCHOR else "MISMATCH"))
            if got != ANCHOR:
                raise paramiko.SSHException("HOSTKEY_MISMATCH")

    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(Pinned())
    try:
        c.connect(args.host, username="radxa", password=pw, look_for_keys=False,
                  allow_agent=False, timeout=12, banner_timeout=12, auth_timeout=12)
    except Exception as e:
        print("SSH_CONNECT_FAIL %s: %s" % (type(e).__name__, str(e)[:200]), file=sys.stderr)
        return 4

    captured = time.time()
    replies = []
    cmd = remote_cmd()
    try:
        for i in range(args.samples):
            _, so, se = c.exec_command(cmd, timeout=10)
            text = so.read().decode("utf-8", errors="replace").strip()
            status, value = parse_reply(text)
            replies.append({"seq": i, "at_epoch": time.time(), "status": status,
                            "result": value if status == "OK" else None,
                            "_raw": text[:1000] if status != "OK" else None})
            if i + 1 < args.samples and args.interval:
                time.sleep(args.interval)
        meta = write_bundle(args.out, replies, captured, args.host)
        rep = {"verdict": "CAPTURED" if meta["ok_samples"] else "NO_VALID_REPLY",
               "file": os.path.abspath(args.out),
               "meta": os.path.splitext(args.out)[0] + ".meta.json",
               "samples": meta["samples"], "ok_samples": meta["ok_samples"],
               "sha256": hashlib.sha256(open(args.out, "rb").read()).hexdigest(),
               "next": "python md_calib_forensics.py --from-calibration-status %s "
                       "--toml <local-calibration-copy>" % args.out}
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if meta["ok_samples"] else 3
    finally:
        c.close()


if __name__ == "__main__":
    raise SystemExit(main())
