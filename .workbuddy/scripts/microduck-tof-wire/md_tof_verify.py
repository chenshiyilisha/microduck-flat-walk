"""本地 runner：上传板上采集脚本 -> sudo 执行 -> 拉回 JSON -> 调判据输出 verdict。

用法（口令只从 stdin 读，不进 argv/文件/日志）：
  printf '<口令>\\n' | MD_HOST=<ip> PY md_tof_verify.py
  PY md_tof_verify.py selftest          # 离线自检：判据 + CLI 真跑，不连板

🔴HOST 硬编码会失效（历史 IP 漂移），一律支持 MD_HOST 覆盖。
"""
import os
import sys
import json
import hashlib
import base64
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import md_tof_judge as judge  # noqa: E402

DEFAULT_HOST = "192.168.50.216"
HOST = os.environ.get("MD_HOST", DEFAULT_HOST)
FINGERPRINT_ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
BOARD_SCRIPT = "/tmp/md_tof_verify_board.py"
BOARD_RESULT = "/tmp/md_tof_verify_result.json"


def fingerprint_ssh_key(key):
    """与 ssh-keygen 同口径：base64(sha256(rk.asbytes()))。paramiko 短格式不能用。"""
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")


def run_remote(client, cmd, timeout=90, feed=None):
    stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
    if feed is not None:
        stdin.write(feed + "\n")
        stdin.flush()
        stdin.channel.shutdown_write()
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    rc = stdout.channel.recv_exit_status()
    return rc, out, err


def selftest():
    """CLI 真跑：subprocess 调判据模块的 selftest 与无参 JSON 路径，不连板。"""
    py = sys.executable
    failures = []

    r = subprocess.run([py, os.path.join(HERE, "md_tof_judge.py"), "selftest"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        failures.append("judge selftest rc=%d: %s" % (r.returncode, r.stdout + r.stderr))
    print("judge CLI:", (r.stdout or "").strip())

    good = json.dumps({
        "scan_text": "i2c-3 -> [0x18,0x6A,0x52]",
        "tofd_log": "tofd: ok", "service_status": "Active: active (running)",
        "vin_volts": 3.3,
    })
    r2 = subprocess.run([py, os.path.join(HERE, "md_tof_judge.py")],
                        input=good, capture_output=True, text=True)
    try:
        verdict = json.loads(r2.stdout)["verdict"]
    except Exception:
        verdict = "PARSE_ERROR"
    if verdict != "PASS":
        failures.append("judge CLI json path verdict=%s (%s)" % (verdict, r2.stdout))
    print("judge JSON CLI verdict:", verdict)

    # 负对照：缺 0x52 的 CLI 必须变 FAIL，不能恒 PASS
    bad = json.dumps({
        "scan_text": "i2c-3 -> [0x18,0x6A]",
        "tofd_log": "tofd: ok", "service_status": "Active: active (running)",
        "vin_volts": 3.3,
    })
    r3 = subprocess.run([py, os.path.join(HERE, "md_tof_judge.py")],
                        input=bad, capture_output=True, text=True)
    try:
        bad_verdict = json.loads(r3.stdout)["verdict"]
    except Exception:
        bad_verdict = "PARSE_ERROR"
    if bad_verdict != "FAIL":
        failures.append("negative control expected FAIL got %s" % bad_verdict)
    print("negative control verdict:", bad_verdict)

    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print("SELFTEST ALL_PASS")
    return 0


def main():
    password = sys.stdin.readline().rstrip("\n")
    if not password:
        print("NO_CREDENTIAL")
        return 2
    try:
        import paramiko
    except ImportError:
        print("PARAMIKO_MISSING: use .venv-mjlab/Scripts/python.exe")
        return 3

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(HOST, username="radxa", password=password, timeout=20)
        key = client.get_transport().get_remote_server_key()
        fp = fingerprint_ssh_key(key)
        print("FINGERPRINT", fp)
        if fp != FINGERPRINT_ANCHOR:
            print("FINGERPRINT_MISMATCH expected", FINGERPRINT_ANCHOR)
            return 4

        sftp = client.open_sftp()
        sftp.put(os.path.join(HERE, "md_tof_verify_board.py"), BOARD_SCRIPT)
        print("uploaded ->", BOARD_SCRIPT)
        rc, out, err = run_remote(
            client,
            "sudo -S -p '' python3 -u %s 2>&1" % BOARD_SCRIPT,
            feed=password,
        )
        print("\n=== BOARD SCAN (rc=%d) ===" % rc)
        print(out.rstrip() or "(empty)")
        if err.strip():
            print("stderr:", err.strip())

        evidence = None
        if rc == 0:
            try:
                with sftp.file(BOARD_RESULT, "r") as fh:
                    evidence = json.loads(fh.read().decode("utf-8"))
                print("result pulled ->", BOARD_RESULT)
            except Exception as exc:
                print("PULL_FAIL", exc)
        sftp.close()

        if evidence is None:
            print("VERDICT UNVERIFIED (no evidence pulled)")
            return 5
        verdict = judge.judge_all(evidence)
        print("\n=== VERDICT ===")
        print(json.dumps(verdict, ensure_ascii=False, indent=2))
        return 0
    finally:
        client.close()
        password = ""  # 用后即弃，不写文件
        print("SESSION_CLOSED")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(selftest())
    sys.exit(main())
