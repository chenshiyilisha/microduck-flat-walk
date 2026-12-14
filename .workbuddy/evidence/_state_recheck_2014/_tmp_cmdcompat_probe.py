"""只读核实站立执行链在当前板 build 下的命令可用性：
- health 原文 repr（确认 imu/ready 之间空格 -> judge_health 假红）
- robotctl robot --help / policy --help 是否含 init/enable/relax/load
- policy list 短超时复现（确认是否在旧 client 下挂起）
- RPC 层方法探针（列举 robotd.sock 支持的 robot.* 方法，如可 introspect）
纯只读：所有命令均为 --help/list/health，零 init、零 enable、零 intent、零寄存器写。
"""
import json, os, socket, subprocess

def sh(c, t=10):
    try:
        p = subprocess.run(c, shell=True, capture_output=True, text=True, timeout=t)
        return {"rc": p.returncode, "out": p.stdout.strip()[:2500], "err": p.stderr.strip()[:600]}
    except subprocess.TimeoutExpired:
        return {"rc": -99, "out": "TIMEOUT", "err": "exceeded %ss" % t}
    except Exception as e:
        return {"rc": -98, "out": "", "err": str(e)[:200]}

def rpc(method, params=None, timeout=4):
    path = "/run/robotd.sock"
    if not os.path.exists(path):
        return {"error": "socket_absent"}
    req = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        req["params"] = params
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout); s.connect(path)
        s.sendall((json.dumps(req) + "\n").encode())
        buf = b""
        while len(buf) < 262144:
            d = s.recv(8192)
            if not d: break
            buf += d
            if b"\n" in buf: break
        s.close()
        return json.loads(buf.decode("utf-8", "replace").split("\n", 1)[0])
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, str(e)[:150])}

out = {"kind": "cmdcompat_readonly_probe", "date": "2026-12-14"}

h = sh("robotctl health 2>&1", t=12)
out["health_text"] = h
hout = h.get("out") or ""
out["imu_ready_line"] = [repr(ln) for ln in hout.splitlines() if "imu" in ln.lower()]
out["imu_ready_contiguous"] = "imu ready" in hout.lower()

out["robot_help"] = sh("robotctl robot --help 2>&1", t=10)
out["policy_help"] = sh("robotctl policy --help 2>&1", t=10)
out["policy_list_short"] = sh("timeout 8 robotctl policy list 2>&1", t=11)
out["robot_status"] = sh("timeout 8 robotctl robot status 2>&1", t=11)

# RPC 只读方法探测（列举常见只读方法；不调用任何 init/enable/intent 写方法）
out["rpc_methods_probe"] = {}
for m in ("rpc.discover", "robot.health", "robot.busStatus", "robot.capabilities", "robot.status"):
    out["rpc_methods_probe"][m] = rpc(m, timeout=3)

# robotctl 版本 / daemon 版本
out["versions"] = {
    "robotctl_ver": sh("robotctl --version 2>&1", t=8),
    "which": sh("which robotctl; ls -l $(which robotctl) 2>&1", t=8),
}

print(json.dumps(out, ensure_ascii=False))
