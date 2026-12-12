#!/usr/bin/env python3
"""按 Cargo.lock 校验和，从官方 crates.io 下载缺失 crate 到 Windows 暂存目录。

用法：
  python fetch_missing_crates.py <missing_list.txt> <staging_dir> [--workers 8]

只下载 MISS 行；已有且 sha256 一致则跳过。任何校验失败都不导入 WSL 缓存。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

BASE = "https://static.crates.io/crates/{name}/{name}-{version}.crate"


def parse_misses(path: Path):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("MISS "):
            continue
        _, name, version, checksum = line.split()
        rows.append((name, version, checksum))
    return rows


def fetch_one(row, staging: Path):
    name, version, checksum = row
    filename = "%s-%s.crate" % (name, version)
    dest = staging / filename
    if dest.exists():
        got = hashlib.sha256(dest.read_bytes()).hexdigest()
        if got == checksum:
            return {"name": name, "version": version, "status": "SKIP_OK"}
        dest.unlink()
    url = BASE.format(
        name=urllib.parse.quote(name, safe=""),
        version=urllib.parse.quote(version, safe=""),
    )
    try:
        with urllib.request.urlopen(url, timeout=45) as r:
            data = r.read()
        got = hashlib.sha256(data).hexdigest()
        if got != checksum:
            return {"name": name, "version": version, "status": "CHECKSUM_FAIL",
                    "want": checksum, "got": got}
        dest.write_bytes(data)
        return {"name": name, "version": version, "status": "DOWNLOADED",
                "bytes": len(data)}
    except Exception as e:
        return {"name": name, "version": version,
                "status": "ERROR", "detail": "%s: %s" % (type(e).__name__, str(e)[:180])}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("missing_list")
    ap.add_argument("staging_dir")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    misses = parse_misses(Path(args.missing_list))
    staging = Path(args.staging_dir)
    staging.mkdir(parents=True, exist_ok=True)
    results = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(fetch_one, row, staging) for row in misses]
        for fut in as_completed(futures):
            results.append(fut.result())
    bad = [r for r in results if r["status"] not in ("DOWNLOADED", "SKIP_OK")]
    report = {
        "source": BASE,
        "requested": len(misses),
        "downloaded": sum(r["status"] == "DOWNLOADED" for r in results),
        "skipped_ok": sum(r["status"] == "SKIP_OK" for r in results),
        "failed": len(bad),
        "failures": bad,
    }
    out = staging / "fetch-report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("requested", "downloaded", "skipped_ok", "failed")},
                     ensure_ascii=False))
    if bad:
        for r in bad[:20]:
            print("FAIL", r)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
