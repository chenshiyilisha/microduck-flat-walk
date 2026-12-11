#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：看 /opt/robot/wifi-qr 现有内容（部署前基线，避免覆盖）。输出一行 JSON。"""
from __future__ import annotations
import json
import os
import stat


def walk(path, cap=200):
    rows = []
    for root, dirs, files in os.walk(path):
        for d in dirs:
            p = os.path.join(root, d)
            rows.append("d " + p)
        for f in files:
            p = os.path.join(root, f)
            try:
                rows.append("f %s (%d)" % (p, os.path.getsize(p)))
            except OSError:
                rows.append("f " + p)
        if len(rows) >= cap:
            rows.append("... capped at %d" % cap)
            break
    return rows


def main():
    facts = {"provenance": "PERSIST_BASELINE_READONLY"}
    p = "/opt/robot/wifi-qr"
    try:
        facts["exists"] = os.path.isdir(p)
        facts["entries"] = walk(p)
        facts["entry_count"] = len(os.listdir(p)) if os.path.isdir(p) else 0
    except Exception as e:
        facts["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
