#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用板侧只读：把指定 JSON 文件原样 dump 到 stdout（外层包一层来源元信息）。

零写操作。用法（--args='<path> <label>'），runner 会把参数透传。
输出单行 JSON：{"label":..., "path":..., "exists":..., "data": <原文对象或 null>}
"""
import json
import sys


def main():
    args = sys.argv[1:]
    path = args[0] if args else ""
    label = args[1] if len(args) > 1 else "dump"
    out = {"label": label, "path": path, "exists": False, "data": None}
    try:
        with open(path, encoding="utf-8") as fh:
            out["data"] = json.load(fh)
        out["exists"] = True
    except Exception as e:
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:160])
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
