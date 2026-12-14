#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读验收: 扶起后机身直立(tilt). 用 imu_to_dxl 板的 56/15 同步读格式(一手确认 identity=[1,1,0,68,77]).

一手依据(control48-full/Microduck-kissqy 现行源码树):
  feetech.rs:25-33 IMU_ID=200 SYNC_ADDRESS=56 SYNC_LENGTH=15 IMU_TO_DXL_MODEL=[0x44,0x4d]
  feetech.rs:824 decode_imu -> ImuSample::decode (56/15)
  feetech.rs:1036 decode: block=raw[..12], seq=raw[12], ready=(raw[13]&7)==0, status=raw[13]
  imu.rs:250 sflp_quaternion(packed=[u16 LE raw[6..12]]): w=sqrt(1-x2-y2-z2), scalar-first, 全0->None
  imu.rs:137 TrunkFrame.push: q=normalize(mul(sensor_quat,[w,-mx,-my,-mz])); gravity=normalise(rotate_inverse(q,[0,0,-1]))
  imu.rs:260 median3; home_start.rs:16 tilt_deg=acos(-z/norm), MAX_TILT_DEG=10
mount = 板上 calib.toml imu_mount_quat(scalar-first). 零写/零torque/不启robotd/零intent.
"""
import json, math, re, struct, subprocess, sys, time
sys.path.insert(0, "/tmp")
import md_rezero_0x0b as core

CAL="/etc/robot/feetech-ft5/hd1910-calibration.toml"
IMU_ID, ADDR, LEN = 200, 56, 15
MAX_TILT_DEG=10.0
LOG={"kind":"imu_tilt_5615","date":"2026-12-14",
     "never":["寄存器写","torque写","goal写","启停robotd","init","enable","relax","intent"]}

def sh(cmd,t=10):
    try: return subprocess.run(cmd,shell=True,capture_output=True,text=True,timeout=t).stdout.strip()
    except Exception as e: return "ERR:"+str(e)[:100]

def half(b):
    s=-1.0 if b&0x8000 else 1.0; e=(b>>10)&0x1F; f=b&0x3FF
    if e==0: return s*f*2.0**-24
    if e==0x1F: return float('nan') if f else s*float('inf')
    return s*(1.0+f/1024.0)*2.0**(e-15)
def mul(a,b):
    aw,ax,ay,az=a; bw,bx,by,bz=b
    return [aw*bw-ax*bx-ay*by-az*bz,aw*bx+ax*bw+ay*bz-az*by,
            aw*by-ax*bz+ay*bw+az*bx,aw*bz+ax*by-ay*bx+az*bw]
def rotinv(q,v):
    x,y,z=q[1],q[2],q[3]
    t=[(y*v[2]-z*v[1])*2,(z*v[0]-x*v[2])*2,(x*v[1]-y*v[0])*2]
    c=[y*t[2]-z*t[1],z*t[0]-x*t[2],x*t[1]-y*t[0]]
    return [v[0]-q[0]*t[0]+c[0],v[1]-q[0]*t[1]+c[1],v[2]-q[0]*t[2]+c[2]]
def norm(v):
    m=math.sqrt(sum(x*x for x in v)); return [x/m for x in v] if m>0.1 else [0.0,0.0,-1.0]
def tilt(g):
    n=math.sqrt(sum(x*x for x in g))
    if not (math.isfinite(n) and 0.5<n<1.5): return None
    return math.degrees(math.acos(max(-1.0,min(1.0,-g[2]/n))))
def med3(a,b,c): return max(min(a,b),min(max(a,b),c))

cal=sh("cat "+CAL+" 2>/dev/null")
m=re.search(r"imu_mount_quat\s*=\s*\[([^\]]+)\]",cal or "")
if not m:
    LOG["verdict"]="NO_MOUNT_QUAT"; print(json.dumps(LOG,ensure_ascii=False)); sys.exit(0)
mount=[float(x.strip()) for x in m.group(1).split(",")]
LOG["mount_quat"]=mount
LOG["svc_robotd"]=sh("systemctl is-active robotd")
LOG["fuser_ttyS2"]=sh("fuser /dev/ttyS2 2>&1; echo RC=$?")

# identity 一手确认板型
tty=core.Tty("/dev/ttyS2")
try: ident=core.query(tty,IMU_ID,0,5,0.1)
finally: tty.close()
LOG["identity"]=list(ident) if ident else None
LOG["imu_board"]=("imu_to_dxl" if (ident and len(ident)==5 and ident[2]==0 and list(ident[3:5])==[0x44,0x4D]) else "UNKNOWN")

# 幽灵负对照
tty=core.Tty("/dev/ttyS2")
try: ghost=core.query(tty,201,ADDR,LEN,0.05)
finally: tty.close()
LOG["negative_ghost201"]={"answered":ghost is not None,"pass":ghost is None}

# 连续5帧 56/15
samples=[]
for k in range(5):
    tty=core.Tty("/dev/ttyS2"); raw=None
    try: raw=core.query(tty,IMU_ID,ADDR,LEN,0.1)
    finally: tty.close()
    rec={"i":k,"len":len(raw) if raw else 0}
    if raw and len(raw)==LEN:
        packed=[struct.unpack("<H",bytes(raw[6+i*2:8+i*2]))[0] for i in range(3)]
        xyz=[half(p) for p in packed]; ns=sum(x*x for x in xyz)
        seq=raw[12]; ready=(raw[13]&7)==0; status=raw[13]
        rec.update({"seq":seq,"status":status,"ready":ready,"packed":[hex(p) for p in packed],
                    "norm_sq":round(ns,5)})
        if packed!=[0,0,0] and all(math.isfinite(x) for x in xyz) and ns<=1.02:
            w=math.sqrt(max(0.0,1.0-ns)); sq=[w]+xyz
            minv=[mount[0],-mount[1],-mount[2],-mount[3]]
            q=mul(sq,minv); qn=math.sqrt(sum(x*x for x in q))
            if qn>0.5:
                q=[x/qn for x in q]
                g=norm(rotinv(q,[0.0,0.0,-1.0]))
                rec["gravity"]=[round(x,5) for x in g]
                rec["tilt_deg"]=round(tilt(g),3) if tilt(g) is not None else None
    samples.append(rec); time.sleep(0.1)
LOG["samples"]=samples

seqs=[s["seq"] for s in samples if "seq" in s]
LOG["seq_advancing"]=len(seqs)>=2 and all((seqs[i+1]-seqs[i])%256>0 for i in range(len(seqs)-1))
good=[s for s in samples if s.get("ready") and s.get("gravity") and s.get("tilt_deg") is not None]
if not good:
    LOG["verdict"]="NO_VALID_SFLP"
else:
    gs=[s["gravity"] for s in good]
    gmed=[med3(gs[0][i],gs[len(gs)//2][i],gs[-1][i]) for i in range(3)]
    LOG["gravity_median"]=[round(x,5) for x in gmed]
    LOG["tilt_deg_median"]=round(tilt(gmed),3)
    LOG["fresh"]=LOG["seq_advancing"]
    LOG["upright"]=LOG["tilt_deg_median"]<=MAX_TILT_DEG
    LOG["verdict"]="UPRIGHT" if LOG["upright"] else "TILTED"
LOG["tilt_limit_deg"]=MAX_TILT_DEG
print(json.dumps(LOG,ensure_ascii=False))
