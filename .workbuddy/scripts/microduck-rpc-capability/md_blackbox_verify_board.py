#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""黑匣子落板后只读验证：服务 active + 录制文件真实产生 + 含有效数据（非全 rec_error）。零写 intent。"""
import json, pathlib, subprocess, time

def run(argv, timeout=20):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[:3000], "err": p.stderr.strip()[:600]}
    except Exception as exc:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(exc).__name__, exc)}

def sample_file(base):
    """列出目录里匹配前缀的最新文件，统计行数/有效行/rec_error 行。"""
    d = pathlib.Path("/home/radxa/r17/rec")
    if not d.exists():
        return None
    files = sorted([p for p in d.glob(base + "*")], key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return {"found": False, "dir": str(d)}
    p = files[0]
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    good = [l for l in lines if l.startswith("{") and "rec_error" not in l]
    errs = [l for l in lines if "rec_error" in l]
    header = lines[0] if lines else ""
    data_lines = [l for l in lines[1:] if l.strip()] if base == "health-" else lines
    return {"found": True, "path": str(p), "size": p.stat().st_size,
            "total_lines": len(lines), "good_lines": len(good), "rec_error_lines": len(errs),
            "has_joints": any('"joints"' in l for l in good),
            "last_line": (lines[-1] if lines else "")[:240],
            "header": header[:160], "data_rows": len(data_lines)}

def main():
    time.sleep(6)  # 给服务几秒产生文件
    r = {"provenance": "BLACKBOX_VERIFY_BOARD", "captured_at_epoch": time.time()}
    r["services"] = {u: run(["systemctl", "is-active", u], 10)["out"]
                     for u in ("duck-rec.service", "duck-journal.service")}
    r["units_enabled"] = {u: run(["systemctl", "is-enabled", u], 10)["out"]
                          for u in ("duck-rec.service", "duck-journal.service")}
    r["run_jsonl"] = sample_file("run-")
    r["health_csv"] = sample_file("health-")
    r["journal_log"] = sample_file("journal-")
    rec = r["run_jsonl"]
    r["recording_real"] = bool(rec and rec.get("found") and rec.get("good_lines", 0) > 0
                               and rec.get("has_joints"))
    r["journal_real"] = bool(r["journal_log"] and r["journal_log"].get("found")
                             and r["journal_log"].get("total_lines", 0) > 0)
    r["verdict"] = ("BLACKBOX_VERIFIED" if all(v == "active" for v in r["services"].values())
                    and r["recording_real"] and r["journal_real"] else "BLACKBOX_PARTIAL")
    print(json.dumps(r, ensure_ascii=False, sort_keys=True))

if __name__ == "__main__":
    main()
