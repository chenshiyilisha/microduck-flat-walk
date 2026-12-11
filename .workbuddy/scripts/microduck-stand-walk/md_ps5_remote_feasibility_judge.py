#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判定器：PS5 DualSense 遥控能否接进这块 MicroDuck 板（分层判定，不执行配对/不写板）。

一手证据：
  - pollen-v0.15.1-full/padd/src/main.rs：padd 是 intent client，gilrs 读手柄 -> robotd.sock
  - control48 padd/Cargo.toml (blob 66ab958...)：gilrs = "0.11"（按板上 build 锚）
  - gilrs 0.11.2 SDL_GameControllerDB：4 条 Linux PS5 Controller(054c:0ce6) 映射，
    其中 2 条 0500... 前缀(BT bus) = 蓝牙 DualSense 走 hid-generic 时的按钮编号
  - 官方 pair-a-gamepad.md：DualSense = Create+PS 进配对，`sudo robotctl pad pair`
  - 内核 hid-playstation.c：BT input report 0x31 需专用驱动解析；但映射库已为 hid-generic
    在 BT 下另给一套映射 => 不强制需要 hid-playstation

板级真证据 ps5-pad-stack-probe.json（只读）：
  - 内核 CONFIG_HID_PLAYSTATION 三态
  - BlueZ 版本、UserspaceHID、Privacy、Pairable
  - 已配对设备、/dev/input 设备名、padd.service 状态、pad.status

判定（诚实分层，禁止把「栈支持」当成「可遥控」）：
  PS5_STACK_SUPPORTED        = 映射库有 BT 条目 AND gilrs 同版本 AND 蓝牙栈在
                               AND UserspaceHID=false AND 官方配对路径存在
  PS5_BOARD_NOT_PAIRED       = 栈支持 BUT 无已配对手柄/无 DS 节点
  PS5_PADD_NOT_READY         = 栈支持 BUT padd.service failed
  PS5_REMOTE_READY           = 栈支持 AND 已配对 DS 节点 AND padd active
  PS5_STACK_INCOMPATIBLE     = 映射库缺 BT 条目 OR gilrs 版本分叉 OR 蓝牙栈缺

无论哪层，物理门（policy/torque/homed/零位）未开 => 栈 READY 也不等于可走。
"""
import json
import sys

PROBE = "ps5-pad-stack-probe.json"
# 一手锚：gilrs 0.11.2 SDL DB 里 Linux BT bus 的 DualSense GUID 前缀
BT_DS_GUID_PREFIX = "050000004c050000e60c"
USB_DS_GUID_PREFIX = "030000004c050000e60c"


def find(o, key):
    """递归找第一个 key（runner 包了一层 payload）。"""
    if isinstance(o, dict):
        if key in o:
            return o[key]
        for v in o.values():
            r = find(v, key)
            if r is not None:
                return r
    return None


def parse_gilrs_db(text):
    """纯函数：从 gamecontrollerdb 文本抽 Linux 平台 DS 映射。"""
    lines = [l.strip() for l in text.splitlines() if "platform:Linux" in l]
    bt = [l for l in lines if l.lower().startswith(BT_DS_GUID_PREFIX)]
    usb = [l for l in lines if l.lower().startswith(USB_DS_GUID_PREFIX)]
    return {"bt": bt, "usb": usb, "all_linux_ds": bt + usb}


def verdict_for(stack_ok, paired, padd_ok, phys_gate_open):
    """纯函数：分层判定。物理门单列，绝不混入栈就绪。"""
    if not stack_ok:
        return "PS5_STACK_INCOMPATIBLE"
    if not paired:
        return "PS5_BOARD_NOT_PAIRED"
    if not padd_ok:
        return "PS5_PADD_NOT_READY"
    if not phys_gate_open:
        return "PS5_REMOTE_READY_BUT_WALK_BLOCKED"
    return "PS5_REMOTE_READY"


def check_all(d, gilrs_db_text, cargo_text):
    ck = []
    def add(name, ok, detail=""):
        ck.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    db = parse_gilrs_db(gilrs_db_text)
    add("gilrs_db_bt_dualsense_mapping", len(db["bt"]) >= 1,
        "Linux BT DualSense GUID 0500... 条目数=%d" % len(db["bt"]))
    add("gilrs_db_usb_dualsense_mapping", len(db["usb"]) >= 1,
        "Linux USB DualSense GUID 0300... 条目数=%d" % len(db["usb"]))
    add("control48_gilrs_0_11", 'gilrs = "0.11"' in cargo_text,
        "control48 padd Cargo.toml gilrs=0.11（按 build 锚）")

    uver = find(d, "uname") or {}
    uname = uver.get("out", "") if isinstance(uver, dict) else ""
    add("kernel_present", "6.1" in uname or "Linux" in uname, "uname=%s" % uname.strip())

    hp = find(d, "hid_ps_verdict")
    add("hid_playstation_status_recorded", hp in ("disabled", "module", "builtin", "absent"),
        "CONFIG_HID_PLAYSTATION=%s (disabled 不等于不可用：BT 有 hid-generic 映射)" % hp)

    bz = find(d, "bluez") or {}
    bzout = bz.get("out", "") if isinstance(bz, dict) else ""
    bz_ok = "bluetoothctl" in bzout
    add("bluez_present", bz_ok, "bluetoothctl %s" % bzout.strip())

    btc = find(d, "bt_config") or {}
    inp = (btc.get("input_conf", {}) if isinstance(btc, dict) else {}).get("out", "")
    add("userspace_hid_off", "UserspaceHID=false" in inp,
        "UserspaceHID=false 表示走内核 hidp（BT 手柄低 CPU）")

    st = find(d, "pad_status") or {}
    stout = st.get("out", "") if isinstance(st, dict) else ""
    add("official_pair_path_exists", "pad pair" in stout,
        "pad.status 指示 `sudo robotctl pad pair` 官方配对路径存在")

    macs = find(d, "paired_macs") or []
    ds_node = find(d, "dualsense_node_present")
    paired = bool(macs) and bool(ds_node)
    # 配对状态是「板现状记录」，不是必须无配对的判据 —— 配对后场景不能因此 AUDIT_FAIL。

    ps = find(d, "padd_show") or {}
    psout = ps.get("out", "") if isinstance(ps, dict) else ""
    padd_ok = "ActiveState=active" in psout
    add("padd_status_recorded", "ActiveState=" in psout,
        "padd.service ActiveState=%s" % ("active" if padd_ok else "failed/other"))

    mapping_ok = len(db["bt"]) >= 1 and len(db["usb"]) >= 1
    # audit_fatal = 取证/锚点失败（不该出现的矛盾），与「栈不兼容」「未配对」分层区分。
    audit_fatal = (
        'gilrs = "0.11"' not in cargo_text
        or not bz_ok
        or "UserspaceHID=false" not in inp
        or "pad pair" not in stout
        or "6.1" not in uname
    )
    stack_ok = mapping_ok and not audit_fatal

    if audit_fatal:
        verdict = "PS5_FEASIBILITY_AUDIT_FAIL"
    elif not mapping_ok:
        verdict = "PS5_STACK_INCOMPATIBLE"
    else:
        verdict = verdict_for(stack_ok, paired, padd_ok, phys_gate_open=False)

    return {"verdict": verdict, "stack_ok": stack_ok, "paired": paired,
            "padd_ok": padd_ok, "phys_gate_open": False,
            "paired_macs": macs, "dualsense_node_present": ds_node,
            "hid_playstation": hp, "gilrs_db": db, "checks": ck}


def selftest():
    db = ("030000004c050000e60c000011010000,PS5 Controller,...,platform:Linux,\n"
          "050000004c050000e60c000000010000,PS5 Controller,...,platform:Linux,\n"
          "050000004c050000cc09000000010000,DS4,...,platform:Linux,\n"
          "030000004c050000e60c000011010000,PS5 Controller,...,platform:Windows,\n")
    cargo = 'gilrs = "0.11"\n'
    probe = {"uname": {"out": "6.1.115-vendor-rk35xx\n"},
             "hid_ps_verdict": "disabled",
             "bluez": {"out": "bluetoothctl: 5.82\n"},
             "bt_config": {"input_conf": {"out": "UserspaceHID=false\n"}},
             "pad_status": {"out": "pad none paired — run: sudo robotctl pad pair\n"},
             "paired_macs": [], "dualsense_node_present": False,
             "padd_show": {"out": "ActiveState=failed\n"}}
    r = check_all(probe, db, cargo)
    checks = []
    checks.append(("base_not_paired", r["verdict"] == "PS5_BOARD_NOT_PAIRED"))
    # 负对照：删 BT 映射 -> INCOMPATIBLE
    p2 = dict(probe); r2 = check_all(p2, db.replace(
        "050000004c050000e60c000000010000,PS5 Controller,...,platform:Linux,\n", ""), cargo)
    checks.append(("neg_no_bt_mapping", r2["verdict"] == "PS5_STACK_INCOMPATIBLE"))
    # 负对照：gilrs 版本分叉
    checks.append(("neg_gilrs_fork", check_all(probe, db, 'gilrs = "0.9"\n')["verdict"] ==
                   "PS5_FEASIBILITY_AUDIT_FAIL"))
    # 负对照：配对后 padd failed -> PADD_NOT_READY
    paired_probe = dict(probe); paired_probe["paired_macs"] = ["CC:DD:EE:FF:00:11"]
    paired_probe["dualsense_node_present"] = True
    checks.append(("padd_not_ready", check_all(paired_probe, db, cargo)["verdict"] ==
                   "PS5_PADD_NOT_READY"))
    # 正对照：全就绪但物理门关 -> READY_BUT_WALK_BLOCKED
    ready = dict(paired_probe); ready["padd_show"] = {"out": "ActiveState=active\n"}
    checks.append(("ready_but_walk_blocked", check_all(ready, db, cargo)["verdict"] ==
                   "PS5_REMOTE_READY_BUT_WALK_BLOCKED"))
    # 负对照：删 UserspaceHID=false -> FAIL
    badbt = dict(probe); badbt["bt_config"] = {"input_conf": {"out": "UserspaceHID=true\n"}}
    checks.append(("neg_userspace_hid_on", check_all(badbt, db, cargo)["verdict"] ==
                   "PS5_FEASIBILITY_AUDIT_FAIL"))
    ok = all(v for _, v in checks)
    print(json.dumps({"selftest": ok, "checks": len(checks), "negative_controls": 4,
                      "detail": {k: v for k, v in checks}}, ensure_ascii=False))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", default=PROBE)
    ap.add_argument("--gilrs-db", required=True, help="SDL_GameControllerDB/gamecontrollerdb.txt")
    ap.add_argument("--cargo", required=True, help="control48 padd Cargo.toml")
    ap.add_argument("--out", default="ps5-remote-feasibility.json")
    a = ap.parse_args()

    d = json.load(open(a.probe, encoding="utf-8"))
    db_text = open(a.gilrs_db, encoding="utf-8", errors="replace").read()
    cargo_text = open(a.cargo, encoding="utf-8").read()
    result = check_all(d, db_text, cargo_text)
    result["sources"] = {"probe": a.probe, "gilrs_db": a.gilrs_db, "cargo": a.cargo}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({"verdict": result["verdict"], "out": a.out,
                      "pass": sum(1 for c in result["checks"] if c["status"] == "PASS"),
                      "fail": sum(1 for c in result["checks"] if c["status"] == "FAIL")},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
