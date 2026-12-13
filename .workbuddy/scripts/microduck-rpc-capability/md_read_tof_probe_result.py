#!/usr/bin/env python3
"""板级只读：把探针写到 /tmp 的结果 JSON 原样打印，供 runner 取回。"""
import json
import sys

DEFAULT_PATH = "/tmp/tof_probe_afterreplug.json"

def main():
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PATH
    try:
        with open(path, "r", encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception as e:
        print(json.dumps({"error": "%s: %s" % (type(e).__name__, e)}))
        return 1
    print(json.dumps(d, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    sys.exit(main())
