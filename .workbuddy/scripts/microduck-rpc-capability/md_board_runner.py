#!/usr/bin/env python3
"""通用板上 runner：口令 stdin + 指纹锚 + sftp 上传板侧脚本 + sudo -S -p ''。

用法：
  PY md_board_runner.py <local_board_script.py> [--out PATH] [--no-sudo] [--args '...']

板侧脚本打印一行 JSON 到 stdout。口令从 credentials.local.md 读一次进内存，
不进 argv / 日志 / 证据。 sudo 走独立 runner（stdin 写口令），避免 heredoc PipeTimeout。
"""
import argparse
import base64
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
CRED = WORKSPACE / ".workbuddy" / "credentials.local.md"
HOST = "192.168.50.216"
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"


def load_cred():
    text = CRED.read_text(encoding="utf-8")
    pm = re.search(r"^-\s*口令：`?([^`\n]+)`?\s*$", text, re.M)
    tm = re.search(r"^-\s*目标：`?(\w+)@([\d.]+)`?", text, re.M)
    if not pm or not tm:
        raise RuntimeError("credential_parse_failed")
    return pm.group(1).strip(), tm.group(1), tm.group(2)


def fp(key):
    raw = base64.b64decode(key.get_base64())
    return "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")


def build_cmd(remote, use_sudo, extra_args=""):
    """纯函数：构造板上执行命令。sudo 固定 -S -p ''，脚本路径来自文件名。"""
    tail = (" " + extra_args) if extra_args else ""
    if use_sudo:
        return "sudo -S -p '' python3 -u %s%s" % (remote, tail)
    return "python3 -u %s%s" % (remote, tail)


def extract_json(text):
    """纯函数：从 stdout 取第一个 JSON 对象起点；无则 None。"""
    i = text.find("{")
    return text[i:] if i >= 0 else None


def remote_layout(local, push_dir=None):
    """纯函数：算出 (上传项列表[(本地路径, 远端路径)], 入口远端路径)。

    - 无 push_dir：单文件 → /tmp/<name>，入口即它（向后兼容）。
    - 有 push_dir：目录下所有 *.py → /tmp/<dirname>/<name>，入口为
      /tmp/<dirname>/<local.name>。用于多模块 import（如 wifi-qr 5 模块）。
    """
    local = Path(local)
    if not push_dir:
        return [(local, "/tmp/" + local.name)], "/tmp/" + local.name
    d = Path(push_dir)
    entries = [(p, "/tmp/%s/%s" % (d.name, p.name)) for p in sorted(d.glob("*.py"))]
    entry = "/tmp/%s/%s" % (d.name, local.name)
    return entries, entry


def run(local, use_sudo, extra_args, cmd_timeout=90, push_dir=None):
    password, user, host = load_cred()
    try:
        import paramiko
    except ImportError as e:
        raise RuntimeError("paramiko_missing: %s" % e)

    class Pinned(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            got = fp(key)
            print("HOSTKEY " + ("MATCH" if got == ANCHOR else "MISMATCH"))
            if got != ANCHOR:
                raise paramiko.SSHException("HOSTKEY_MISMATCH")

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(Pinned())
    uploads, remote = remote_layout(local, push_dir)
    try:
        client.connect(host, username=user, password=password, look_for_keys=False,
                       allow_agent=False, timeout=15, banner_timeout=15, auth_timeout=15)
        sftp = client.open_sftp()
        if push_dir:
            rdir = "/tmp/" + Path(push_dir).name
            try:
                sftp.mkdir(rdir)
            except IOError:
                pass  # 目录已存在（重复运行），覆盖 *.py 即可
        for lp, rp in uploads:
            sftp.put(str(lp), rp)
        cmd = build_cmd(remote, use_sudo, extra_args)
        # 与已验证的 md_board_recon.py 完全一致：exec_command 返回的 stdin 写口令。
        stdin, so, se = client.exec_command(cmd, timeout=cmd_timeout)
        if use_sudo:
            stdin.write(password + "\n")
            stdin.flush()
            stdin.channel.shutdown_write()
        out = so.read().decode("utf-8", "replace")
        err = se.read().decode("utf-8", "replace")
        rc = so.channel.recv_exit_status()
        sftp.close()
    finally:
        password = None
        client.close()
    return rc, out, err


def selftest():
    """离线自检：命令构造 + JSON 提取 + 指纹计算的负对照，改坏必红。"""
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %r (want %r)" % (name, got, want)))

    c = build_cmd("/tmp/x.py", True)
    ck("sudo_flag", "-S -p ''" in c, True)
    ck("sudo_prefix", c.startswith("sudo "), True)
    ck("python_unbuffered", "python3 -u" in c, True)
    ck("script_path", "/tmp/x.py" in c, True)
    ck("no_sudo_prefix", build_cmd("/tmp/x.py", False).startswith("python3"), True)
    ck("args_passed", "--flag 7" in build_cmd("/tmp/x.py", True, "--flag 7"), True)
    ck("no_injection_shell", any(ch in c for ch in (";", "&&", "|sh", "`")), False)

    ck("extract_clean", extract_json('{"a":1}'), '{"a":1}')
    ck("extract_with_prefix", extract_json('log line\n{"a":2}\n'), '{"a":2}\n')
    ck("extract_none", extract_json("no json here"), None)

    # 超时参数：默认 90、可覆盖（长装包场景），函数签名必须接受第四参
    import inspect as _inspect
    sig = _inspect.signature(run)
    ck("run_timeout_default", sig.parameters["cmd_timeout"].default, 90)
    ck("run_timeout_override", sig.parameters["cmd_timeout"].default != 600, True)

    # push_dir 目录布局：单文件向后兼容 + 多模块入口 + 负对照
    one, one_entry = remote_layout("/tmp/driver.py")
    ck("layout_single_count", len(one), 1)
    ck("layout_single_entry", one_entry, "/tmp/driver.py")
    ck("layout_single_compat", one[0][1], "/tmp/driver.py")
    # 用真实 wifi-qr 目录验证：5 个 *.py 全上传、入口在同名子目录
    wq = HERE.parent / "microduck-wifi-qr"
    if wq.is_dir():
        ups, entry = remote_layout(wq / "md_wifi_qr_run.py", wq)
        names = {p.name for p, _ in ups}
        core = {"md_wifi_qr_parse.py", "md_wifi_qr_decode.py", "md_wifi_qr_ipc.py",
                "md_wifi_qr_state.py", "md_wifi_qr_run.py"}
        ck("layout_dir_has_core5", core.issubset(names), True)
        ck("layout_dir_entry", entry, "/tmp/microduck-wifi-qr/md_wifi_qr_run.py")
        ck("layout_dir_all_py", all(p.suffix == ".py" for p, _ in ups), True)
        ck("layout_dir_distinct", len(set(rp for _, rp in ups)) == len(ups), True)
        ck("layout_dir_no_shell", any(ch in entry for ch in (";", "&", "`")), False)
    ck("run_pushdir_supported", "push_dir" in sig.parameters, True)

    # 指纹：同 key 稳定、不同 key 必不同（锚定值不能被随意 key 命中）
    import base64 as _b64
    import hashlib as _hl
    k1 = type("K", (), {"get_base64": lambda s: _b64.b64encode(b"key-one").decode()})()
    k2 = type("K", (), {"get_base64": lambda s: _b64.b64encode(b"key-two").decode()})()
    ck("fp_stable", fp(k1) == fp(k1), True)
    ck("fp_differs", fp(k1) == fp(k2), False)
    ck("fp_format", fp(k1).startswith("SHA256:"), True)

    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("script", nargs="?")
    ap.add_argument("--out")
    ap.add_argument("--no-sudo", action="store_true")
    ap.add_argument("--args", default="")
    ap.add_argument("--push-dir", default=None,
                    help="上传该目录下所有 *.py 到 /tmp/<dirname>/，入口为 local script 同名文件")
    ap.add_argument("--timeout", type=int, default=90,
                    help="SSH exec_command timeout seconds (default 90; raise for long installs)")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.script:
        print("MISSING_SCRIPT", file=sys.stderr)
        return 2

    try:
        rc, out, err = run(args.script, not args.no_sudo, args.args, args.timeout, args.push_dir)
    except Exception as e:
        print("RUNNER_FAIL %s: %s" % (type(e).__name__, str(e)[:300]))
        return 2

    blob = extract_json(out)
    if blob is None:
        print("RUNNER_NO_JSON rc=%d err=%s" % (rc, err[-400:]))
        return 3
    facts = json.loads(blob)
    facts["runner_rc"] = rc
    facts["collected_at_utc"] = datetime.now(timezone.utc).isoformat()

    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(facts, ensure_ascii=False, indent=2, sort_keys=True),
                     encoding="utf-8")
        print("[evidence] %s" % p)
    print(json.dumps(facts, ensure_ascii=False, indent=2, sort_keys=True)[:3000])
    return 0 if rc == 0 else 4


if __name__ == "__main__":
    sys.exit(main())
