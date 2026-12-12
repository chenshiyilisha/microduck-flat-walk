#!/usr/bin/env python3
"""Simple IDM-like proxied downloader (offline-testable, no credentials in logs).

Reference (official IDM docs, checked 2026-12-12):
  - http://internetdownloadmanager.com/support/segmentation.html
    dynamic segmentation, connection reuse, resume from saved positions
  - http://internetdownloadmanager.com/support/about.html
    proxy/socks support, comprehensive error recovery and resume

This is a deliberately small implementation of the same *idea*, not a clone:
  - fixed small chunk work queue instead of IDM's dynamic largest-segment halving;
  - chunk files are resumable, then assembled atomically;
  - sha256 is mandatory for trust, optional at CLI but reported either way.

Exit codes: 0 OK, 2 config/arg error, 3 checksum mismatch, 4 transport/assembly error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_CHUNK = 1024 * 1024
DEFAULT_CONNECTIONS = 4
TIMEOUT = 45


class RangeIgnored(Exception):
    """Server declared Range support but answered 200 instead of 206."""


def parse_clash_mixed_port(path: str | os.PathLike) -> dict:
    """Read only local listener fields from a Clash YAML; never expose proxies/keys."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^mixed-port:\s*(\d{2,5})\s*$", text, re.M)
    if not m:
        raise ValueError("clash_mixed_port_missing")
    port = int(m.group(1))
    if not (1 <= port <= 65535):
        raise ValueError("clash_mixed_port_out_of_range")
    allow = re.search(r"^allow-lan:\s*(true|false)\s*$", text, re.M | re.I)
    return {
        "proxy": "http://127.0.0.1:%d" % port,
        "mixed_port": port,
        "allow_lan": allow.group(1).lower() == "true" if allow else None,
    }


def redact_proxy(proxy: str | None) -> str | None:
    if not proxy:
        return None
    parts = urllib.parse.urlsplit(proxy)
    if parts.username or parts.password:
        host = parts.hostname or ""
        if parts.port:
            host = "%s:%d" % (host, parts.port)
        return urllib.parse.urlunsplit((parts.scheme, "***@" + host, parts.path, "", ""))
    return proxy


def plan_chunks(size: int, chunk_size: int) -> list[tuple[int, int]]:
    """Inclusive [start,end] chunks. No gaps, no overlaps, no zero-size chunk."""
    if size <= 0:
        raise ValueError("size_must_be_positive")
    if chunk_size <= 0:
        raise ValueError("chunk_size_must_be_positive")
    chunks = []
    start = 0
    while start < size:
        end = min(start + chunk_size, size) - 1
        chunks.append((start, end))
        start = end + 1
    return chunks


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def make_opener(proxy: str | None):
    # aria2/wget behavior: honor *_proxy env vars when no explicit proxy is given.
    if proxy:
        return urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener()


def proxy_mode(proxy: str | None) -> str:
    if proxy:
        return "EXPLICIT"
    env = urllib.request.getproxies()
    if any(env.get(k) for k in ("https", "http", "all")):
        return "ENV"
    return "NONE"


def is_transient_status(code: int) -> bool:
    # wget: 404/refused are fatal; 429/5xx are transient. 408 added as a read timeout.
    return code in (408, 429, 500, 502, 503, 504)


def backoff_seconds(attempt: int) -> int:
    # wget --waitretry linear backoff, capped at 10 s.
    return min(max(attempt, 1), 10)


def head_info(url: str, opener) -> dict:
    req = urllib.request.Request(url, method="HEAD")
    with opener.open(req, timeout=TIMEOUT) as r:
        raw_len = r.headers.get("Content-Length")
        accept = r.headers.get("Accept-Ranges", "")
        return {
            "size": int(raw_len) if raw_len and raw_len.isdigit() else None,
            "range_supported": "bytes" in accept.lower(),
            "final_url": r.geturl(),
        }


def probe_range(url: str, opener) -> bool:
    """Real Range probe: a 200 response means Range is ignored, whatever HEAD said."""
    req = urllib.request.Request(url, headers={"Range": "bytes=0-0"})
    with opener.open(req, timeout=TIMEOUT) as r:
        status = getattr(r, "status", None) or r.getcode()
        if status != 206:
            return False
        return len(r.read(2)) == 1


def fetch_chunk(url: str, part: Path, start: int, end: int, proxy: str | None,
                retries: int = 3) -> str:
    """Download one inclusive range into a resumable part file.

    Retries are wget-like: only transient statuses/URLErrors, linear backoff,
    and the already-written bytes are kept so the retry resumes from them.
    """
    want = end - start + 1
    started_existing = part.stat().st_size if part.exists() else 0
    if started_existing >= want:
        return "RESUMED_COMPLETE" if started_existing == want else "TRUNCATED"
    if started_existing > want:
        part.unlink()
        started_existing = 0
    attempt = 0
    while True:
        existing = part.stat().st_size if part.exists() else 0
        headers = {}
        if existing:
            headers["Range"] = "bytes=%d-%d" % (start + existing, end)
        req = urllib.request.Request(url, headers=headers)
        opener = make_opener(proxy)
        try:
            with opener.open(req, timeout=TIMEOUT) as r:
                status = getattr(r, "status", None) or r.getcode()
                if headers and status != 206:
                    raise RangeIgnored("server ignored Range: status=%s" % status)
                mode = "ab" if existing else "wb"
                with part.open(mode) as f:
                    while True:
                        block = r.read(65536)
                        if not block:
                            break
                        f.write(block)
            break
        except urllib.error.HTTPError as e:
            if is_transient_status(e.code) and attempt < retries:
                attempt += 1
                time.sleep(backoff_seconds(attempt))
                continue
            raise
        except urllib.error.URLError as e:
            reason = str(e.reason).lower()
            fatal = "refused" in reason or "name or service not known" in reason
            if not fatal and attempt < retries:
                attempt += 1
                time.sleep(backoff_seconds(attempt))
                continue
            raise
    got = part.stat().st_size
    if got != want:
        raise IOError("chunk_size_mismatch got=%d want=%d" % (got, want))
    return "RESUMED" if started_existing else "FETCHED"


def download(url: str, out: Path, proxy: str | None, connections: int,
             chunk_size: int, expected_sha: str | None, retries: int = 3) -> dict:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    opener = make_opener(proxy)
    info = head_info(url, opener)
    size = info["size"]
    range_ok = bool(info["range_supported"] and size and probe_range(url, opener))
    if size is None or not range_ok:
        # Single connection, no resume state. Still checksum-verified.
        part = out.with_name(out.name + ".single")
        if part.exists():
            part.unlink()
        fetch_chunk(url, part, 0, size - 1 if size else 0, proxy, retries)
        os.replace(str(part), str(out))
        actual = sha256_file(out)
        result = {
            "status": "OK", "mode": "SINGLE", "bytes": out.stat().st_size,
            "sha256": actual, "proxy": redact_proxy(proxy),
            "proxy_mode": proxy_mode(proxy),
            "range_advertised": info["range_supported"],
            "range_usable": range_ok,
        }
        if expected_sha and actual != expected_sha.lower():
            out.unlink(missing_ok=True)
            result.update(status="CHECKSUM_FAIL", expected_sha256=expected_sha.lower())
        return result

    chunks = plan_chunks(size, chunk_size)
    parts = out.with_name(out.name + ".parts")
    meta_path = parts / "meta.json"
    meta = {
        "url_sha256": hashlib.sha256(url.encode("utf-8")).hexdigest(),
        "size": size, "chunk_size": chunk_size, "expected_sha256": expected_sha,
    }
    if parts.exists():
        old = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else None
        if old != meta:
            for p in parts.iterdir():
                if p.is_file():
                    p.unlink()
            parts.rmdir()
    parts.mkdir(exist_ok=True)
    meta_path.write_text(json.dumps(meta, sort_keys=True), encoding="utf-8")

    work = queue.SimpleQueue()
    for idx, (s, e) in enumerate(chunks):
        work.put((idx, s, e))
    lock = threading.Lock()
    states = {"FETCHED": 0, "RESUMED": 0, "RESUMED_COMPLETE": 0}
    errors = []

    def worker():
        while True:
            try:
                idx, s, e = work.get_nowait()
            except queue.Empty:
                return
            part = parts / ("chunk-%05d" % idx)
            try:
                state = fetch_chunk(url, part, s, e, proxy, retries)
                with lock:
                    states[state] = states.get(state, 0) + 1
            except Exception as e:
                with lock:
                    errors.append(e)

    workers = [threading.Thread(target=worker, daemon=True)
               for _ in range(min(connections, len(chunks)))]
    for t in workers:
        t.start()
    for t in workers:
        t.join()
    if errors:
        raise errors[0]

    tmp = out.with_name(out.name + ".assembling")
    total = 0
    with tmp.open("wb") as dst:
        for idx, _ in enumerate(chunks):
            part = parts / ("chunk-%05d" % idx)
            with part.open("rb") as src:
                while True:
                    block = src.read(1024 * 1024)
                    if not block:
                        break
                    dst.write(block)
                    total += len(block)
    if total != size:
        tmp.unlink(missing_ok=True)
        raise IOError("assembled_size_mismatch got=%d want=%d" % (total, size))
    os.replace(str(tmp), str(out))
    actual = sha256_file(out)
    result = {
        "status": "OK", "mode": "SEGMENTED", "bytes": total,
        "chunks": len(chunks), "connections": len(workers),
        "chunk_states": states, "sha256": actual,
        "proxy": redact_proxy(proxy), "proxy_mode": proxy_mode(proxy),
        "range_advertised": info["range_supported"], "range_usable": True,
    }
    if expected_sha and actual != expected_sha.lower():
        out.unlink(missing_ok=True)
        result.update(status="CHECKSUM_FAIL", expected_sha256=expected_sha.lower())
    return result


def selftest() -> int:
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %r (want %r)" % (name, got, want)))

    chunks = plan_chunks(10, 3)
    ck("chunk_plan", chunks, [(0, 2), (3, 5), (6, 8), (9, 9)])
    ck("chunk_coverage", chunks[-1][1] + 1, 10)
    ck("chunk_no_gap", all(chunks[i][1] + 1 == chunks[i + 1][0]
                           for i in range(len(chunks) - 1)), True)
    for bad_size, bad_chunk in ((0, 3), (10, 0), (-1, 3)):
        try:
            plan_chunks(bad_size, bad_chunk)
            ck("reject_bad_chunk_%d_%d" % (bad_size, bad_chunk), False, True)
        except ValueError:
            ck("reject_bad_chunk_%d_%d" % (bad_size, bad_chunk), True, True)
    ck("redact_credentials", "pw" in (redact_proxy("http://u:pw@127.0.0.1:7890") or ""), False)
    ck("redact_keeps_plain", redact_proxy("http://127.0.0.1:7890"), "http://127.0.0.1:7890")
    ck("redact_none", redact_proxy(None), None)
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        cfg = Path(d) / "clash.yaml"
        cfg.write_text("mixed-port: 7890\nallow-lan: false\nproxies:\n  - name: SECRET\n", encoding="utf-8")
        got = parse_clash_mixed_port(cfg)
        ck("clash_port", got["proxy"], "http://127.0.0.1:7890")
        ck("clash_no_secret", "SECRET" in json.dumps(got), False)
        bad = Path(d) / "bad.yaml"
        bad.write_text("mixed-port: 70000\n", encoding="utf-8")
        try:
            parse_clash_mixed_port(bad)
            ck("clash_reject_bad_port", False, True)
        except ValueError:
            ck("clash_reject_bad_port", True, True)
        h = Path(d) / "blob"
        h.write_bytes(b"microduck")
        want = hashlib.sha256(b"microduck").hexdigest()
        ck("sha_ok", sha256_file(h), want)
        ck("sha_bad_rejected", sha256_file(h) == "0" * 64, False)
    ck("transient_503", is_transient_status(503), True)
    ck("transient_404", is_transient_status(404), False)
    ck("transient_refused_code", is_transient_status(0), False)
    ck("backoff_linear", [backoff_seconds(i) for i in (1, 2, 3)], [1, 2, 3])
    ck("backoff_cap", backoff_seconds(99), 10)

    class FakeResp:
        def __init__(self, status, data):
            self.status = status
            self._data = data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            out, self._data = self._data[:n], self._data[n:]
            return out

        def getcode(self):
            return self.status

    class FakeOpener:
        def __init__(self, status, data):
            self.status, self.data = status, data

        def open(self, req, timeout):
            return FakeResp(self.status, self.data)

    ck("range_probe_rejects_200", probe_range("http://x", FakeOpener(200, b"123")), False)
    ck("range_probe_accepts_206", probe_range("http://x", FakeOpener(206, b"1")), True)
    failed = [n for n, ok, _ in checks if not ok]
    for _, ok, detail in checks:
        print(("PASS " if ok else "FAIL ") + detail)
    print("SELFTEST %d/%d %s" % (len(checks) - len(failed), len(checks),
                                 "PASS" if not failed else "FAIL=" + ",".join(failed)))
    return 0 if not failed else 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url")
    ap.add_argument("--out")
    ap.add_argument("--proxy", default=None, help="http://127.0.0.1:7890；不要写凭据到 argv")
    ap.add_argument("--proxy-from-clash", default=None, help="从 Clash YAML 仅读 mixed-port")
    ap.add_argument("--connections", type=int, default=DEFAULT_CONNECTIONS)
    ap.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK)
    ap.add_argument("--retries", type=int, default=3,
                    help="瞬时错误重试次数；404/拒绝连接不重试")
    ap.add_argument("--sha256", default=None)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.url or not args.out:
        print("ERROR: --url and --out required (or --selftest)", file=sys.stderr)
        return 2
    proxy = args.proxy
    if args.proxy_from_clash:
        try:
            proxy = parse_clash_mixed_port(args.proxy_from_clash)["proxy"]
        except Exception as e:
            print("ERROR: clash_profile: %s" % e, file=sys.stderr)
            return 2
    if args.connections < 1 or args.chunk_size < 1:
        print("ERROR: --connections and --chunk-size must be positive", file=sys.stderr)
        return 2
    started = time.time()
    try:
        result = download(args.url, Path(args.out), proxy, args.connections,
                          args.chunk_size, args.sha256, args.retries)
    except Exception as e:
        print(json.dumps({"status": "TRANSPORT_ERROR",
                          "detail": "%s: %s" % (type(e).__name__, str(e)[:240]),
                          "proxy": redact_proxy(proxy)}, ensure_ascii=False))
        return 4
    result["seconds"] = round(time.time() - started, 3)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 3 if result.get("status") == "CHECKSUM_FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())
