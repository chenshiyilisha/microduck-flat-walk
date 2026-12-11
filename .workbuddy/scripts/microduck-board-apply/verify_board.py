#!/usr/bin/env python3
"""板侧验收：以当前用户（btd）只读实跑 net.status + media.frame + QR 解析/导入。

绝不调用 net.connect；不回显帧内容，只回显几何与 sha256 前缀。
"""
import hashlib
import json
import sys

sys.path.insert(0, "/opt/robot/wifi-qr")

out = {}

try:
    import md_wifi_qr_ipc as ipc
    st = ipc.net_status()
    out["net_status"] = {"state": st.get("state"), "ssid": st.get("ssid"),
                         "ip4": st.get("ip4")}
except Exception as e:
    out["net_status"] = {"error": "%s: %s" % (type(e).__name__, str(e)[:160])}

try:
    import md_wifi_qr_ipc as ipc
    fr = ipc.fetch_frame()
    out["frame"] = {"width": fr.width, "height": fr.height, "rotate": fr.rotate,
                    "bytes": len(fr.data),
                    "sha256_16": hashlib.sha256(fr.data).hexdigest()[:16]}
except Exception as e:
    out["frame"] = {"error": "%s: %s" % (type(e).__name__, str(e)[:160])}

# 只读原始 hello：抓板载 media.sock 实际声明的 api_version（源码与板行为冲突时以板为准）
try:
    import socket
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(5)
    s.connect("/run/mediad/media.sock")
    f, w = s.makefile("rb"), s.makefile("wb")
    w.write(b'{"jsonrpc":"2.0","id":1,"method":"hello","params":{"api_version":37}}\n')
    w.flush()
    out["hello_raw"] = json.loads(f.readline().decode()).get("result", {})
    s.close()
except Exception as e:
    out["hello_raw"] = {"error": "%s: %s" % (type(e).__name__, str(e)[:160])}

try:
    import md_wifi_qr_parse as par
    payload = "WIFI:T:WPA;S:probe-ssid;P:probe-pass;;"
    creds = par.parse_wifi_qr(payload)
    out["parse"] = {"ok": creds.get("ssid") == "probe-ssid",
                    "auth": creds.get("auth")}
except Exception as e:
    out["parse"] = {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:160])}

try:
    import numpy  # noqa: F401
    import zxingcpp  # noqa: F401
    import md_wifi_qr_decode  # noqa: F401
    out["decode_import"] = "OK"
except Exception as e:
    out["decode_import"] = "FAIL:%s:%s" % (type(e).__name__, str(e)[:160])

print(json.dumps(out, ensure_ascii=False, sort_keys=True))
