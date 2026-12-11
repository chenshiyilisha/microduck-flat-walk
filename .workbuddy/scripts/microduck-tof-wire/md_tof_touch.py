"""本地 runner：上传触点采集脚本 -> sudo 执行 -> 拉回 JSON -> 判据 -> 输出 verdict。

用法（口令只从 stdin 读，不进 argv/文件/日志；换网络用 MD_HOST 覆盖 IP）：
  printf '<口令>\\n' | MD_HOST=<新IP> PY md_tof_touch.py --rounds 8
  PY md_tof_touch.py selftest     # 离线自检，不连板
"""
import os
import sys
import json
import hashlib
import base64
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import md_tof_touch_judge as judge  # noqa: E402

DEFAULT_HOST = "192.168.50.216"
HOST = os.environ.get("MD_HOST", DEFAULT_HOST)
FINGERPRINT_ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
BOARD_SCRIPT = "/tmp/md_tof_touch_board.py"
BOARD_RESULT = "/tmp/md_tof_touch_result.json"


def fingerprint_ssh_key(key):
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")


def selftest():
    py = sys.executable
    failures = []
    r = subprocess.run([py, os.path.join(HERE, "md_tof_touch_judge.py"), "selftest"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        failures.append("judge selftest rc=%d: %s" % (r.returncode, r.stdout + r.stderr))
    print("judge CLI:", (r.stdout or "").strip())

    payload = json.dumps([judge._good_round()])
    r2 = subprocess.run([py, os.path.join(HERE, "md_tof_touch_judge.py")],
                        input=payload, capture_output=True, text=True)
    try:
        v = json.loads(r2.stdout)["verdict"]
    except Exception:
        v = "PARSE_ERROR"
    if v != "FULL_PASS":
        failures.append("judge JSON CLI verdict=%s (%s)" % (v, r2.stdout))
    print("judge JSON CLI verdict:", v)

    bad = json.dumps([judge._mut({"acked": ["0x18", "0x6A"]})(judge._good_round())])
    r3 = subprocess.run([py, os.path.join(HERE, "md_tof_touch_judge.py")],
                        input=bad, capture_output=True, text=True)
    try:
        bv = json.loads(r3.stdout)["verdict"]
    except Exception:
        bv = "PARSE_ERROR"
    if bv != "FAIL":
        failures.append("negative control expected FAIL got %s" % bv)
    print("negative control verdict:", bv)

    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print("SELFTEST ALL_PASS")
    return 0


def main(argv):
    rounds = 8
    if "--rounds" in argv:
        try:
            rounds = max(1, min(30, int(argv[argv.index("--rounds") + 1])))
        except (ValueError, IndexError):
            rounds = 8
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
        print("CONNECT", HOST, flush=True)
        client.connect(HOST, username="radxa", password=password,
                       look_for_keys=False, allow_agent=False, timeout=15)
        key = client.get_transport().get_remote_server_key()
        fp = fingerprint_ssh_key(key)
        print("FINGERPRINT", fp)
        if fp != FINGERPRINT_ANCHOR:
            print("FINGERPRINT_MISMATCH expected", FINGERPRINT_ANCHOR)
            return 4

        sftp = client.open_sftp()
        sftp.put(os.path.join(HERE, "md_tof_touch_board.py"), BOARD_SCRIPT)
        cmd = "sudo -S -p '' python3 -u %s --rounds %d 2>&1" % (BOARD_SCRIPT, rounds)
        stdin, stdout, stderr = client.exec_command(cmd, timeout=120)
        stdin.write(password + "\n")
        stdin.flush()
        stdin.channel.shutdown_write()
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
        rc = stdout.channel.recv_exit_status()
        print("\n=== BOARD (rc=%d) ===" % rc)
        print(out.rstrip() or "(empty)")
        if err.strip():
            print("stderr:", err.strip())

        rounds_data = None
        if rc == 0:
            try:
                with sftp.file(BOARD_RESULT, "r") as fh:
                    rounds_data = json.loads(fh.read().decode("utf-8"))
            except Exception as exc:
                print("PULL_FAIL", exc)
        sftp.close()

        if rounds_data is None:
            print("VERDICT UNVERIFIED (no evidence pulled)")
            return 5
        verdict = judge.judge_all(rounds_data)
        print("\n=== VERDICT ===")
        print(json.dumps(verdict, ensure_ascii=False, indent=2))
        return 0
    finally:
        client.close()
        password = ""
        print("SESSION_CLOSED")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(selftest())
    sys.exit(main(sys.argv[1:]))
