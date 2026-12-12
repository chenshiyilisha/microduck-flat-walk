#!/usr/bin/env python3
"""列出 Cargo.lock 中未进入 WSL cargo 缓存的 registry crate。

用法（在 WSL 内）：
  python3 list_missing_crates.py <firmware_dir> [cache_dir]

输出：TOTAL/HAVE/MISSING 汇总 + 每个缺失项的 NAME VERSION CHECKSUM。
只做只读比较，不改缓存、不改配置。
"""
import os
import sys
import tomllib


def main():
    root = sys.argv[1]
    cache = sys.argv[2] if len(sys.argv) > 2 else os.path.expanduser(
        "~/.cargo/registry/cache/rsproxy.cn-e3de039b2554c837"
    )
    with open(os.path.join(root, "Cargo.lock"), "rb") as f:
        lock = tomllib.load(f)
    packages = [
        p for p in lock.get("package", [])
        if str(p.get("source", "")).startswith("registry+")
    ]
    have = set(os.listdir(cache)) if os.path.isdir(cache) else set()
    present = []
    missing = []
    for p in packages:
        filename = "%s-%s.crate" % (p["name"], p["version"])
        if filename in have:
            present.append(p)
        else:
            missing.append(p)
    print("TOTAL %d HAVE %d MISSING %d" % (len(packages), len(present), len(missing)))
    for p in missing:
        print("MISS %s %s %s" % (p["name"], p["version"], p.get("checksum", "")))


if __name__ == "__main__":
    main()
