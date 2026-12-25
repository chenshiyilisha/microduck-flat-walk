#!/bin/bash
set -e
cleanup(){ DBUS_SESSION_BUS_ADDRESS=unix:path=/run/dbus/system_bus_socket systemctl start autod 2>/dev/null||true; echo "autod active=$(systemctl is-active autod 2>/dev/null)"; }
trap cleanup EXIT
systemctl stop autod; echo "autod stopped"
# Safe relax first (official sit -> torque off / fanhao Select 2s); never bare relax from standing.
python3 "$(dirname "$0")/md_safe_relax.py" --json || true
python3 - <<"PY"
import socket,json,time,math
def req(m,p=None,to=5):
 s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);s.settimeout(to);s.connect("/run/robotd.sock")
 r={"jsonrpc":"2.0","method":m,"id":1}
 if p is not None:r["params"]=p
 s.sendall((json.dumps(r)+"\n").encode());b=b""
 while True:
  c=s.recv(65536)
  if not c:break
  b+=c
  if b"\n" in b:break
 s.close()
 try:return json.loads(b).get("result")
 except:return None
def snap(tag):
 d=req("robot.busStatus") or {};g=d.get("home_start_guard") or {}
 print("%s ready=%s max_err=%.3f tilt=%.3f stable=%s"%(tag,g.get("ready"),g.get("max_joint_error_deg",999),g.get("tilt_deg",999),g.get("stable_samples")))
snap("AFTER safe relax")
time.sleep(1)
snap("AFTER relax 1s")
time.sleep(2)
snap("AFTER relax 3s")
# 记录 relax 后关节角
import subprocess
out=subprocess.run(["timeout","2","robotctl","monitor","--json"],capture_output=True,text=True).stdout
for line in out.splitlines():
 try:
  pr=json.loads(line).get("params",{});break
 except:continue
else: pr={}
print("limp=%s fallen=%s grav_z=%.3f"%(pr.get("safety",{}).get("limp"),pr.get("safety",{}).get("fallen"),(pr.get("safety",{}).get("gravity") or [0,0,0])[2]))
print("joints:",[round(x,3) for x in pr.get("joints",[])])
print("targets:",[round(x,3) for x in pr.get("targets",[])])
PY
