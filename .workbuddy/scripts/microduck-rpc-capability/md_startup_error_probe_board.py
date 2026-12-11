#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板上只读探针：抓 robotd 启动等待期 open_bus() 的完整 error 原文。

背景（control48-source-20261202 main.rs open_bus()）：
  hardware initialization waiting error=<e> 中的 <e> 来自 Feetech open() 闭包，
  可能是：标定文件缺失/校验失败、串口打不开、confirm_startup_limp 扭矩回读超时等。
  上一轮探针把行截断在 220 字符，丢了 missing IDs。本探针抓完整原文。

目的：确认 waiting 的 error 是否稳定为 reg40 扭矩回读 Sync Read 超时，
      以及 missing IDs 是全部 15 舵机还是子集、恢复后是否仍有同类超时。
只收集不修改；字段取不到一律 None；输出单行 JSON。
"""
from __future__ import annotations

import json
import re
import subprocess

OPEN_WAIT = "hardware initialization waiting"
TAKEOFF = "startup torque OFF confirmed"
SYNC_TIMEOUT = "Sync Read timeout"
REG40 = "register 40"


def run(argv, timeout=60):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout, "err": (p.stderr or "")[:800]}
    except Exception as exc:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(exc).__name__, exc)}


def main():
    # 当前 boot 全量 journal（short-iso，不截断单行的 error 部分）
    jr = run(["journalctl", "-u", "robotd.service", "-b", "--no-pager",
              "-o", "short-iso", "--since", "-8h"], timeout=90)

    waits = []
    takeoffs = []
    for ln in (jr.get("out") or "").splitlines():
        if OPEN_WAIT in ln:
            waits.append(ln.strip())
        elif TAKEOFF in ln:
            takeoffs.append(ln.strip())

    # 分类 error：是否 reg40 扭矩回读 / Sync Read timeout，抓完整 missing IDs
    errors = []
    ids_sets = []
    for ln in waits:
        m = re.search(r"error=(.*)$", ln)
        err = m.group(1).strip() if m else None
        ids = None
        mid = re.search(r"missing IDs\s*(\[[^\]]*\])", err or "")
        if mid:
            ids = mid.group(1)
            try:
                parsed = json.loads(ids.replace(" ", ""))
                if isinstance(parsed, list):
                    ids_sets.append(sorted(set(int(x) for x in parsed if str(x).isdigit())))
            except Exception:
                pass
        errors.append({
            "line": ln,
            "error": err,
            "is_reg40_timeout": bool(err and REG40 in err and SYNC_TIMEOUT in err),
            "missing_ids_raw": ids,
        })

    # 唯一 error 类别 + missing IDs 模式
    uniq_err = sorted(set(e["error"] for e in errors if e["error"]))
    id_signatures = []
    for s in ids_sets:
        sig = ",".join(str(x) for x in s)
        if sig not in [x["signature"] for x in id_signatures]:
            id_signatures.append({"signature": sig, "count": 1})
        else:
            for x in id_signatures:
                if x["signature"] == sig:
                    x["count"] += 1

    # 恢复后是否仍有 reg40 超时（takeoff 最后一条之后）
    last_takeoff = takeoffs[-1] if takeoffs else None
    post_takeoff_waits = 0
    if last_takeoff:
        idx = (jr.get("out") or "").find(last_takeoff)
        if idx >= 0:
            post = (jr.get("out") or "")[idx + len(last_takeoff):]
            post_takeoff_waits = post.count(OPEN_WAIT)

    out = {
        "journal_rc": jr.get("rc"),
        "journal_err": jr.get("err"),
        "journal_lines": len((jr.get("out") or "").splitlines()),
        "wait_count": len(waits),
        "takeoff_count": len(takeoffs),
        "takeoff_last": last_takeoff,
        "errors": errors,
        "unique_error_count": len(uniq_err),
        "all_reg40_timeout": bool(errors) and all(e["is_reg40_timeout"] for e in errors),
        "id_signatures": id_signatures,
        "id_set_count": len(ids_sets),
        "post_takeoff_wait_count": post_takeoff_waits,
    }
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
