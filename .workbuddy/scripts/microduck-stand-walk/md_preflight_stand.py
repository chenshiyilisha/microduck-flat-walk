import sys, os, base64, hashlib, paramiko

PW = sys.stdin.readline().strip()
HOST = os.environ.get("MD_HOST", "192.168.50.216")
ANCHOR = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
try:
    c.connect(HOST, username="radxa", password=PW, timeout=15)
except Exception as e:
    sys.exit("SSH_CONNECT_FAIL %s: %s" % (type(e).__name__, str(e)[:200]))

rk = c.get_transport().get_remote_server_key()
fp = "SHA256:" + base64.b64encode(hashlib.sha256(rk.asbytes()).digest()).decode().rstrip("=")
print("FINGERPRINT", fp, "ANCHOR_MATCH", fp == ANCHOR, flush=True)
if fp != ANCHOR:
    c.close()
    sys.exit("FINGERPRINT_MISMATCH_ABORT")

def run(cmd, sudo=False, tag=""):
    ch = c.get_transport().open_session()
    if sudo:
        ch.exec_command("sudo -S bash -c " + repr(cmd))
        ch.sendall((PW + "\n").encode())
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
    print("\n===== %s [rc=%d] =====" % (tag or cmd[:60], rc), flush=True)
    print(buf.decode("utf-8", "replace"), flush=True)
    return rc

run("hostname; uname -m; date '+%F %T'", tag="IDENTITY")
run("systemctl is-active robotd; systemctl show -p MainPID --value robotd; ps -eo pid,args | grep '[r]obotd'", tag="ROBOTD_PROC")
run("robotctl health 2>&1", tag="HEALTH")
run("robotctl policy list 2>&1", tag="POLICY_LIST")
run("robotctl --help 2>&1 | head -70", tag="ROBOTCTL_HELP")
run("robotctl robot --help 2>&1 | head -70", tag="ROBOTCTL_ROBOT_HELP")
run("robotctl policy --help 2>&1 | head -70", tag="ROBOTCTL_POLICY_HELP")
run("fuser -v /dev/ttyS2 2>&1", sudo=True, tag="SERIAL")
run("journalctl -u robotd --since '-120 sec' --no-pager 2>&1 | tail -45", sudo=True, tag="JOURNAL")
run("ls -la /opt/robot/policies/releases/seed-v5/ 2>&1 | head -25; echo '--- self-trained onnx ---'; find /opt/robot/feetech-ft5-r5 -name '*.onnx' 2>/dev/null | head -20", tag="POLICY_FILES")
run("ls -la /opt/robot/feetech-ft5-r5/*.sh 2>&1; echo '--- service.sh status ---'; bash /opt/robot/feetech-ft5-r5/service.sh status 2>&1 | head -50", tag="SERVICE_SH")
c.close()
print("\nPROBE_DONE (READ-ONLY, NO TORQUE, NO INIT)", flush=True)
