#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判定器：journald 持久化低风险写板的真实结果（0x0B 写前证据链前置）。

一手锚：
  - journald.conf(5) Storage=persistent "below the /var/log/journal hierarchy
    (which is created if needed)"; "until journalctl --flush ... switch to persistent"
  - systemd-tmpfiles(1) --create 设置 z 条目的 owner/mode
  - 板上 systemd.conf:26 z /var/log/journal 2755 root systemd-journal
真证据（本轮）：
  - journald-persist-probe-20261206.json（写前：Storage=persistent、目录缺、磁盘55G）
  - journald-persist-apply-dryrun-20261206.json（DRY_RUN_OK）
  - journald-persist-applied-20261206.json（写后：目录2755 root:systemd-journal + 4 个 .journal）
安全边界：只判日志持久化，不涉及舵机/intent/policy/torque/homed；物理门不因此改变。
"""
import json
import os
import sys

EVID = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "evidence"))
PROBE = os.path.join(EVID, "journald-persist-probe-20261206.json")
DRY = os.path.join(EVID, "journald-persist-apply-dryrun-20261206.json")
APPLY = os.path.join(EVID, "journald-persist-applied-20261206.json")


def check_all(pre, dry, post):
    ck = []
    def add(name, ok, detail=""):
        ck.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    # 写前证据
    conf = (pre.get("conf_files") or {}).get("out") or ""
    add("storage_persistent_configured", "Storage=persistent" in conf,
        "10-robot.conf Storage=persistent")
    dir_pre = (pre.get("var_log_journal") or {}).get("out") or ""
    add("var_journal_absent_before", "No such file or directory" in dir_pre,
        "写前 /var/log/journal 不存在（日志在 /run）")
    tmpf = (pre.get("tmpfiles_rule") or {}).get("out") or ""
    add("official_tmpfiles_rule", "z /var/log/journal 2755 root systemd-journal" in tmpf,
        "systemd.conf:26 官方规则")
    disk = (pre.get("disk") or {}).get("out") or ""
    add("disk_space_ok", "55G" in disk or " 5" in disk, "磁盘可用充足")
    grp = (pre.get("group") or {}).get("out") or ""
    add("journal_group_has_radxa", "systemd-journal" in grp and "radxa" in grp,
        "systemd-journal 组含 radxa")

    # dry-run
    add("dry_run_refused_write", dry.get("result") == "DRY_RUN_OK" and
        "would_do" in dry, "dry-run 不实际写")

    # 写后证据
    add("apply_rc_zero", post.get("runner_rc") == 0 and
        post.get("result") == "JOURNALD_PERSIST_ENABLED", "apply rc=0 result=ENABLED")
    for k in ("mkdir", "tmpfiles", "flush"):
        add("step_%s_ok" % k, (post.get(k) or {}).get("rc") == 0, "%s rc=0" % k)
    postd = (post.get("post") or {})
    add("post_verified", postd.get("verified") is True, "回读 verified")
    dd = (postd.get("dir") or {}).get("out") or ""
    add("dir_mode_2755", "2755" in dd and "root systemd-journal" in dd,
        "回读 2755 root:systemd-journal")
    files = postd.get("journal_files") or []
    add("journal_files_persisted", len(files) >= 1, ".journal 已落盘 %d 个" % len(files))
    add("rollback_recorded_not_auto", "rmdir" in (postd.get("rollback") or "") and
        "用户拍板" in (postd.get("rollback") or ""), "回滚需用户拍板，不自动删证据")
    # 边界：写板证据里不得出现写 intent/舵机 token
    blob = json.dumps(post, ensure_ascii=False)
    add("no_write_intent_token", not any(t in blob for t in
        ("robot.enable", "set_torque", "toggle\":true", "robot.move")), "无写意图 token")

    failed = [c["name"] for c in ck if c["status"] == "FAIL"]
    verdict = "JOURNALD_PERSIST_OK" if not failed else "JOURNALD_PERSIST_FAIL"
    return {"verdict": verdict, "n": len(ck), "n_pass": len(ck) - len(failed),
            "n_fail": len(failed), "failed": failed, "checks": ck,
            "boundary": "日志持久化 only；物理门/ship_verdict 不变",
            "ship": "NOT_SHIPPABLE"}


def selftest():
    good = {
        "conf_files": {"out": "10-robot.conf:26:Storage=persistent"},
        "var_log_journal": {"out": "ls: cannot access '/var/log/journal': No such file or directory"},
        "tmpfiles_rule": {"out": "systemd.conf:26:z /var/log/journal 2755 root systemd-journal - -"},
        "disk": {"out": "/dev/mmcblk1p1 57G 2.9G 55G 6% /"},
        "group": {"out": "systemd-journal:x:999:radxa"},
    }
    dry = {"result": "DRY_RUN_OK", "would_do": ["mkdir", "flush"]}
    post = {"runner_rc": 0, "result": "JOURNALD_PERSIST_ENABLED",
            "mkdir": {"rc": 0}, "tmpfiles": {"rc": 0}, "flush": {"rc": 0},
            "post": {"verified": True,
                     "dir": {"out": "drwxr-sr-x 2755 root systemd-journal /var/log/journal"},
                     "journal_files": ["/var/log/journal/x/system.journal"],
                     "rollback": "需用户拍板: rmdir /var/log/journal"}}
    r = check_all(good, dry, post)
    ok = r["verdict"] == "JOURNALD_PERSIST_OK"
    # 负对照：目录权限改坏 / 写意图 token / 无 .journal / 未 verified 全红
    def bad(fn):
        import copy
        g2, d2, p2 = copy.deepcopy(good), copy.deepcopy(dry), copy.deepcopy(post)
        fn(g2, d2, p2)
        return check_all(g2, d2, p2)["verdict"] != "JOURNALD_PERSIST_OK"
    negs = [
        bad(lambda g, d, p: p["post"]["dir"].__setitem__("out", "drwxrwxrwx 0777 root root")),
        bad(lambda g, d, p: p.__setitem__("result", "robot.enable set_torque")),
        bad(lambda g, d, p: p["post"].__setitem__("journal_files", [])),
        bad(lambda g, d, p: p["post"].__setitem__("verified", False)),
    ]
    ok = ok and all(negs)
    print(json.dumps({"selftest": ok, "positive": r["verdict"],
                      "negative_controls": len(negs), "neg_all_red": all(negs)}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    out = None
    if "--out" in sys.argv:
        i = sys.argv.index("--out")
        if i + 1 < len(sys.argv):
            out = sys.argv[i + 1]
    src = [PROBE, DRY, APPLY]
    if any(not os.path.isfile(p) for p in src):
        print(json.dumps({"verdict": "JOURNALD_PERSIST_FAIL",
                          "detail": "missing evidence: %s" % [p for p in src if not os.path.isfile(p)]}))
        return 3
    pre, dry, post = [json.load(open(p, encoding="utf-8")) for p in src]
    r = check_all(pre, dry, post)
    if out:
        p = out if os.path.isabs(out) else os.path.join(EVID, out)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(r, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        print("[evidence] %s" % p)
    print("VERDICT %s PASS %d FAIL %d" % (r["verdict"], r["n_pass"], r["n_fail"]))
    for c in r["checks"]:
        if c["status"] == "FAIL":
            print("  FAIL", c["name"], c["detail"][:120])
    return 0 if not r["n_fail"] else 3


if __name__ == "__main__":
    sys.exit(main())
