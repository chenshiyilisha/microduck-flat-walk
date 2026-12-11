#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧验证：模拟重启清空 /tmp，从固定路径跑通扫码链条。

- 临时把 /tmp/md-qr 重命名为 /tmp/md-qr.__persist_test__（模拟重启丢失）
- 只把固定路径 /opt/robot/wifi-qr + /opt/robot/wifi-qr/libs 放进 sys.path
- 真实 import 5 模块 + 依赖，记录每个 __file__ 确认来自固定路径
- 跑 net.status（只读）+ media.frame（只读取一帧）+ 假 socket 负对照
- finally 恢复 /tmp/md-qr 名字（保证可回滚）

输出一行 JSON。
"""
from __future__ import annotations
import json
import os
import sys

BASE = "/opt/robot/wifi-qr"
LIBS = BASE + "/libs"
TMP = "/tmp/md-qr"
TMP_HIDDEN = "/tmp/md-qr.__persist_test__"


def main():
    facts = {"provenance": "PERSIST_VERIFY_TMP_HIDDEN"}
    hidden = False
    # 1) 模拟重启清空 /tmp：重命名依赖目录
    try:
        if os.path.isdir(TMP) and not os.path.exists(TMP_HIDDEN):
            os.rename(TMP, TMP_HIDDEN)
            hidden = True
        facts["tmp_hidden"] = hidden
    except Exception as e:
        facts["tmp_hide_error"] = "%s: %s" % (type(e).__name__, str(e)[:150])

    try:
        # 2) 清空 sys.path 中任何 /tmp 项，只留固定路径
        sys.path[:] = [p for p in sys.path if "wifi-qr" not in p and not p.startswith("/tmp")]
        sys.path.insert(0, LIBS)
        sys.path.insert(0, BASE)
        facts["sys_path"] = [p for p in sys.path if p]

        # 3) 真实 import + 记录来源
        mods = {}
        try:
            import numpy, PIL, zxingcpp
            import md_wifi_qr_parse as par
            import md_wifi_qr_decode as dec
            import md_wifi_qr_ipc as ipc
            import md_wifi_qr_state as state
            import md_wifi_qr_run as run
            for name, mod in (("numpy", numpy), ("PIL", PIL), ("zxingcpp", zxingcpp),
                              ("parse", par), ("decode", dec), ("ipc", ipc),
                              ("state", state), ("run", run)):
                f = getattr(mod, "__file__", "?")
                mods[name] = {"ok": True, "from_base": str(f).startswith(BASE), "file": str(f)[:120]}
        except Exception as e:
            mods["_error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        facts["imports"] = mods
        facts["all_from_base"] = all(v.get("ok") and v.get("from_base")
                                     for k, v in mods.items() if k != "_error") and "_error" not in mods

        # 4) 版本协商修复版确认
        facts["has_supported_set"] = hasattr(sys.modules.get("md_wifi_qr_ipc"), "SUPPORTED_API_VERSIONS")

        # 5) net.status 真连
        try:
            st = ipc.net_status(timeout=5)
            facts["net_status"] = {"status": "OK", "state": st.get("state"), "ip4": st.get("ip4")}
        except Exception as e:
            facts["net_status"] = {"status": "ERROR", "error": "%s: %s" % (type(e).__name__, str(e)[:150])}

        # 6) 负对照：假 socket 必须失败
        try:
            ipc.net_status(path="/tmp/persist-no-such-xyz.sock", timeout=2)
            facts["negative_control"] = {"status": "INVALID_PASS"}
        except Exception as e:
            facts["negative_control"] = {"status": "REJECTED", "error": type(e).__name__}

        # 7) media.frame 真帧（只读，不回传图像）
        try:
            fr = ipc.fetch_frame(timeout=5)
            facts["media_frame"] = {"status": "OK", "width": fr.width, "height": fr.height,
                                    "bytes": len(fr.data), "rotate": fr.rotate,
                                    "header_ok": len(fr.data) == fr.width * fr.height * 2}
        except Exception as e:
            facts["media_frame"] = {"status": "ERROR", "error": "%s: %s" % (type(e).__name__, str(e)[:150])}

        ok = (facts.get("all_from_base") and facts.get("has_supported_set")
              and facts.get("net_status", {}).get("status") == "OK"
              and facts.get("negative_control", {}).get("status") == "REJECTED"
              and facts.get("media_frame", {}).get("status") == "OK"
              and facts.get("media_frame", {}).get("header_ok") is True)
        facts["verdict"] = "PERSIST_CHAIN_PASS" if ok else "PERSIST_CHAIN_FAIL"
    finally:
        # 8) 恢复 /tmp/md-qr（可回滚）
        if hidden:
            try:
                os.rename(TMP_HIDDEN, TMP)
                facts["tmp_restored"] = True
            except Exception as e:
                facts["tmp_restore_error"] = "%s: %s" % (type(e).__name__, str(e)[:150])

    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
