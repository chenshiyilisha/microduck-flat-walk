"""本地 runner：上传 I2C 探测脚本到板，执行并拉回结果。口令 stdin，不落盘。"""
import sys
import paramiko

PW = sys.stdin.readline().rstrip("\n")
if not PW:
    print("NO_CREDENTIAL"); sys.exit(2)

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.50.216", username="radxa", password=PW, timeout=20)


def run(cmd, timeout=60, feed=None):
    stdin, stdout, stderr = c.exec_command(cmd, timeout=timeout)
    if feed is not None:
        stdin.write(feed + "\n")
        stdin.flush()
        stdin.channel.shutdown_write()
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    rc = stdout.channel.recv_exit_status()
    return rc, out, err


try:
    sftp = c.open_sftp()
    sftp.put(r"E:/tmp/md_i2c_scan_board.py", "/tmp/md_i2c_scan_board.py")
    print("uploaded -> /tmp/md_i2c_scan_board.py")
    # sudo -S 从 stdin 读口令；口令不进 argv、不落盘
    rc, out, err = run("sudo -S -p '' python3 -u /tmp/md_i2c_scan_board.py 2>&1", 90, feed=PW)
    print("\n=== SCAN (rc=%d) ===" % rc)
    print(out.rstrip() or "(empty)")
    if err.strip():
        print("stderr:", err.strip())
    if rc == 0:
        try:
            sftp.get("/tmp/md_i2c_scan_result.json", r"E:/tmp/md_i2c_scan_result.json")
            print("\nresult pulled -> E:/tmp/md_i2c_scan_result.json")
        except Exception as e:
            print("PULL_FAIL", e)
    sftp.close()
finally:
    c.close()
    print("SESSION_CLOSED")
