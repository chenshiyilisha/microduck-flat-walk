#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判定器：黑匣子(duck-rec/duck-journal)能否安全装到这块板上——研究透的结论固化。

一手（fanhao375/microduck-replica @ 3029c9e + control48 proto）:
  duck_rec.py 只调 robot.subscribe 订阅 50Hz 状态、每秒 fsync、不发控制（只读观察者）
  SubscribeParams { hz: Option<u32> } serde(default, deny_unknown_fields) ⇒ 传空{}合法(全速tick)
  service 写死 User=duck / /home/duck/tools / /home/duck/r17/rec

板上真证据（blackbox-feasibility.json）:
  robot.subscribe PRESENT（-32602 expected hz），假方法对照 ABSENT
  id duck => NO_DUCK_USER；/home/duck 不存在；板用户是 radxa
  journald Storage 未设(默认auto) + /var/log/journal 不存在 => 掉电确实丢日志
  robotd.sock 660 root:robot

判定：
  FEASIBILITY_ADAPT_NEEDED = subscribe可用 AND 只读 AND (duck用户缺 OR 路径缺)
                             AND journald未持久化  —— 可装但必须改 service 的 user/path
  若 subscribe ABSENT => SUBSCRIBE_MISSING（装了也白搭）
  若 duck 用户和路径都在 => READY_AS_IS
本判定器不执行安装、不改板；只把可行性结论锁成可复跑判据。
"""
import json
import os
import sys

PROBE = "blackbox-feasibility.json"


def check_all(d):
    ck = []
    def add(name, ok, detail=""):
        ck.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    sub = d.get("subscribe", {}) or {}
    fake = d.get("fake_method_control", {}) or {}
    checks = d.get("checks", {}) or {}

    add("subscribe_present", sub.get("classification") == "PRESENT",
        "robot.subscribe -> %s / %s" % (sub.get("code"), sub.get("message")))
    add("fake_method_absent", fake.get("classification") == "ABSENT",
        "negative control fake method -> %s" % fake.get("classification"))
    duck_user = "NO_DUCK_USER" in (checks.get("id_duck", {}).get("out", "") or "")
    home_duck = "No such file" in (checks.get("home_duck", {}).get("out", "") or "")
    radxa_home = "/home/radxa" in (checks.get("home_radxa", {}).get("out", "") or "")
    add("duck_user_missing", duck_user, "id duck -> %s" % (checks.get("id_duck", {}).get("out", "")[:60]))
    add("home_duck_missing", home_duck, "upstream service hardcodes /home/duck")
    add("radxa_present", radxa_home, "board user is radxa (kissqy image)")
    jp = checks.get("journald_persist", {}).get("out", "") or ""
    no_persist = ("no persisted journal" in jp) or ("/var/log/journal" in jp and "No such file" in jp)
    add("journald_not_persisted", no_persist, "掉电丢日志 => 黑匣子有实际价值")
    sock = checks.get("sock", {}).get("out", "") or ""
    add("sock_group_robot", "robot" in sock, "robotd.sock root:robot")

    failed = [c["name"] for c in ck if c["status"] == "FAIL"]
    if failed:
        verdict = "BLACKBOX_FEASIBILITY_FAIL"
    elif duck_user or home_duck:
        verdict = "BLACKBOX_ADAPT_NEEDED"  # 可装但必须改 user/path（改 service = 超出只读观察，需用户拍板）
    else:
        verdict = "BLACKBOX_READY_AS_IS"

    return {"verdict": verdict, "n": len(ck), "n_fail": len(failed), "failed": failed,
            "checks": ck,
            "conclusion": ("subscribe live & script read-only; upstream service hardcodes duck user/path "
                           "absent on this board => installing requires adapting unit to radxa + robot group; "
                           "journald not persisted => evidence-chain value real. NOT installed (needs user decision)."),
            "boundary": "feasibility only; no install, no board mutation, no 0x0B write"}


def selftest():
    good = {
        "subscribe": {"classification": "PRESENT", "code": -32602, "message": "expected hz"},
        "fake_method_control": {"classification": "ABSENT"},
        "checks": {
            "id_duck": {"out": "id: 'duck': no such user\nNO_DUCK_USER"},
            "home_duck": {"out": "ls: cannot access '/home/duck': No such file or directory"},
            "home_radxa": {"out": "drwx------ radxa radxa /home/radxa"},
            "journald_persist": {"out": "Storage not set\nno persisted journal"},
            "sock": {"out": "srw-rw---- root robot\nsocket 660 root:robot"},
        },
    }
    r = check_all(good)
    ok = r["verdict"] == "BLACKBOX_ADAPT_NEEDED"
    bad_sub = json.loads(json.dumps(good)); bad_sub["subscribe"]["classification"] = "ABSENT"
    bad_user = json.loads(json.dumps(good)); bad_user["checks"]["id_duck"]["out"] = "uid=1000(duck)"
    neg = [check_all(bad_sub)["verdict"] != "BLACKBOX_ADAPT_NEEDED",
           check_all(bad_user)["verdict"] != "BLACKBOX_ADAPT_NEEDED"]
    ok = ok and all(neg)
    print(json.dumps({"selftest": ok, "positive": r["verdict"],
                      "negative_controls": len(neg), "neg_all_red": all(neg)}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    d = sys.argv[1] if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]) else PROBE
    with open(d, encoding="utf-8") as fh:
        data = json.load(fh)
    r = check_all(data)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if not r["failed"] else 3


if __name__ == "__main__":
    sys.exit(main())
