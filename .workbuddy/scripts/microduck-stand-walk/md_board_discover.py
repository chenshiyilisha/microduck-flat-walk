#!/usr/bin/env python3
"""板子发现与连接诊断（完全只读，零写、零认证）—— 补 U01 的 IP 未知缺口。

执行单 §2 假设 192.168.50.216 直连；但未验证清单 U01 明确有三条热点路线
（A 底包卡 / B kissqy:8088 / C Microduck-xxxx:8000），换热点后 IP 会变。
本工具只对候选主机做三件只读事：
  1) ping 判活；
  2) TCP 22 OPEN + 9999 CLOSED 正负对照（9999 是清单 U01 指定的负对照端口）；
  3) SSH server key 指纹锚定 —— 在 Socket 层取 host key，**不需要口令、不认证、
     不写 known_hosts**。口令不进本工具，绝不出现在 argv / 文件 / 日志。

不猜热点 SSID、不读 `netsh wlan show networks` 缓存（清单 U01 明写它不能判热点消失）、
不改配置、不停服务、不碰串口。WiFi 侧只按 U01 的人工步骤做。

一手出处（不是自造）：
  - SSH 指纹锚、22 OPEN/9999 CLOSED 正负对照：未验证清单 U01:40-41；
    11-14 终裁文档 §表9、烧卡操作卡 §174、踩坑与正确流程SOP §29、完整教程 §133。
  - host key 在认证前取：paramiko 官方文档 Transport.connect() = start_client +
    get_remote_server_key + auth_password/auth_publickey（docs.paramiko.org/en/stable/api/transport.html）。
  - Windows ping -n/-w（毫秒）：learn.microsoft.com/en-us/windows-server/administration/windows-commands/ping。

用法（paramiko 只在项目 .venv-mjlab 里；自检可用它，系统 python 会降级到 NO_PARAMIKO）：
  E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe md_board_discover.py
  E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe md_board_discover.py --hosts 192.168.50.216,192.168.0.11
  E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe md_board_discover.py --selfcheck

退出码：0=FOUND_AUTHENTIC；5=NONE_REACHABLE；6=FOUND_UNVERIFIED/AMBIGUOUS/HOST_ALIVE_NO_SSH；
        2=自检失败或参数错。
"""
import argparse
import base64
import hashlib
import json
import os
import socket
import subprocess
import sys

try:
    import paramiko
except ImportError:  # 自检与纯判定不需要 paramiko
    paramiko = None

DEFAULT_HOSTS = ("192.168.50.216", "192.168.0.11", "microduck.local")
# 来自 md_preflight_rezero.py（本机已有的一手锚），不是本工具自造
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
PORT_SSH = 22
PORT_NEG = 9999


def fp(key):
    """SSH host key -> SHA256 指纹，与 md_preflight_rezero.py 逐字一致。"""
    return "SHA256:" + base64.b64encode(
        hashlib.sha256(base64.b64decode(key.get_base64())).digest()
    ).decode().rstrip("=")


def real_ping(host, timeout=3):
    """只读 ping；Windows 用 -n/-w，POSIX 用 -c/-W。"""
    if os.name == "nt":
        args = ["ping", "-n", "1", "-w", "800", host]
    else:
        args = ["ping", "-c", "1", "-W", "1", host]
    try:
        return subprocess.run(args, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,
                              timeout=timeout).returncode == 0
    except Exception:
        return False


def real_port(host, port, timeout=0.8):
    """TCP 连接探测；只建立连接不收发任何数据。"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def real_key(host, port=PORT_SSH, timeout=3):
    """Socket 层 SSH 握手取 server key —— 认证前，不需要口令，不落 known_hosts。"""
    if paramiko is None:
        return "NO_PARAMIKO"
    sock = socket.create_connection((host, port), timeout=timeout)
    t = paramiko.Transport(sock)
    try:
        t.start_client(timeout=timeout)
        return fp(t.get_remote_server_key())
    finally:
        t.close()


def probe(host, pinger, porter, keyer, port=PORT_SSH, neg_port=PORT_NEG):
    """单主机探测；依赖注入，便于自检用假探针做负对照。"""
    alive = bool(pinger(host))
    p22 = bool(porter(host, port))
    p9999 = bool(porter(host, neg_port))
    key = None
    if p22:
        try:
            key = keyer(host)
        except Exception as exc:
            key = "KEY_ERROR:%s" % type(exc).__name__
    return {"host": host, "ping": alive, "port22": p22,
            "port9999_neg_control": p9999, "fingerprint": key}


def classify(rows, anchor=ANCHOR):
    """按 U01 判据分类；任何异常都不放宽成 FOUND_AUTHENTIC。"""
    good = [r for r in rows if r["ping"] and r["port22"] and
            not r["port9999_neg_control"] and r["fingerprint"] == anchor]
    any22 = [r for r in rows if r["port22"]]
    any_alive = [r for r in rows if r["ping"]]
    if len(good) == 1:
        return "FOUND_AUTHENTIC", good[0]["host"]
    if len(good) > 1:
        return "AMBIGUOUS", ",".join(r["host"] for r in good)
    if any22:
        return "FOUND_UNVERIFIED", ",".join(r["host"] for r in any22)
    if any_alive:
        return "HOST_ALIVE_NO_SSH", ",".join(r["host"] for r in any_alive)
    return "NONE_REACHABLE", ""


def selfcheck():
    checks = []

    class FakeKey:
        def __init__(self, data):
            self.data = data

        def get_base64(self):
            return base64.b64encode(self.data).decode()

    k1, k2 = FakeKey(b"one"), FakeKey(b"two")
    checks.append(("anchor_format", ANCHOR.startswith("SHA256:")))
    checks.append(("fp_deterministic", fp(k1) == fp(k1)))
    checks.append(("fp_changes_with_key_negative_control", fp(k1) != fp(k2)))

    good = {"host": "h1", "ping": True, "port22": True,
            "port9999_neg_control": False, "fingerprint": ANCHOR}
    bad_port = dict(good, host="h2", port9999_neg_control=True)
    bad_fp = dict(good, host="h3", fingerprint="SHA256:WRONG")
    bad_ping = dict(good, host="h4", ping=False)
    checks.append(("classify_authentic", classify([good])[0] == "FOUND_AUTHENTIC"))
    checks.append(("neg_port_open_negative_control",
                   classify([bad_port])[0] != "FOUND_AUTHENTIC"))
    checks.append(("neg_bad_fingerprint_negative_control",
                   classify([bad_fp])[0] == "FOUND_UNVERIFIED"))
    checks.append(("neg_ping_dead_negative_control",
                   classify([bad_ping])[0] != "FOUND_AUTHENTIC"))
    checks.append(("classify_none", classify([
        dict(good, ping=False, port22=False, host="x")])[0] == "NONE_REACHABLE"))
    checks.append(("classify_ambiguous",
                   classify([good, dict(good, host="h5")])[0] == "AMBIGUOUS"))

    # 端口 22 关时不得调用 keyer（防止无谓认证/误取指纹）
    called = []

    def explode(host):
        called.append(host)
        raise AssertionError("keyer must not be called")

    r = probe("h6", lambda h: True, lambda h, p: False, explode)
    checks.append(("no_keyer_when_22_closed", not called and
                   r["port22"] is False and r["fingerprint"] is None))
    # 正对照：22 OPEN 时必须取指纹，否则整条判据链是死的
    got = probe("h7", lambda h: True, lambda h, p: p == 22, lambda h: ANCHOR)
    checks.append(("keyer_called_when_22_open",
                   got["fingerprint"] == ANCHOR and
                   classify([dict(got, port9999_neg_control=False)])[0] == "FOUND_AUTHENTIC"))

    ok = True
    for name, passed in checks:
        print("%-42s %s" % (name, "PASS" if passed else "FAIL"))
        ok = ok and passed
    print("SELFCHECK %d/%d %s" %
          (sum(1 for _, p in checks if p), len(checks), "ALL_PASS" if ok else "FAIL"))
    return 0 if ok else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description="只读发现 MicroDuck 板并锚定 SSH 指纹")
    ap.add_argument("--hosts", help="逗号分隔候选主机，默认三段已知地址")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args(argv)
    if a.selfcheck:
        return selfcheck()

    hosts = [h.strip() for h in a.hosts.split(",") if h.strip()] if a.hosts else list(DEFAULT_HOSTS)
    if not hosts:
        print("NO_HOSTS", file=sys.stderr)
        return 2

    rows = [probe(h, real_ping, real_port, real_key) for h in hosts]
    verdict, detail = classify(rows, ANCHOR)
    print(json.dumps({"verdict": verdict, "detail": detail, "anchor": ANCHOR,
                      "hosts": rows, "read_only": True,
                      "note": "WiFi 热点路线按未验证清单 U01 人工处理；本工具只读，不认证、不写。"},
                     ensure_ascii=False, indent=2))
    if verdict == "FOUND_AUTHENTIC":
        print("下一步：printf '<口令>\\n' | MD_HOST=%s python md_preflight_rezero.py" % detail)
        return 0
    if verdict == "NONE_REACHABLE":
        print("NONE_REACHABLE：先按 U01 判卡路线/主动 WlanScan，勿盲改配置或重烧。")
        return 5
    print("连接到非可信主机或候选不唯一：核对指纹与 22/9999 负对照后再继续。")
    return 6


if __name__ == "__main__":
    sys.exit(main())
