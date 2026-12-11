#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
md_include_audit.py — 源码 include_str!/include_bytes! 编译期引用盘点（2026-12-02）

一手背景：
  - control48 `duck-control/src/deployment.rs:648+` 的合约 JSON 全部位于 `#[cfg(test)] mod tests`；
    `feetech.rs:3124` 与 `robotd/src/main.rs:9192` 引用的 packaging/hd1910-calibration.robot.toml
    同样是测试夹具（`#[test]` 内写临时文件）。它们不会把样机零位烘焙进运行时二进制。
  - 裁剪源码树（control48-source-20261202）原缺 packaging/policies 目录；13 处引用对应
    12 个唯一文件，已于 2026-12-02 按原相对路径从完整 kissqy 树回填，清单与 sha256 见
    <control48 firmware>/INCLUDE_BACKFILL_MANIFEST.json。未改任何 .rs，运行时二进制语义不变。
    随包 hd1910-calibration.robot.toml 是 duck-10e4（ID20=2035），不是板上样机（ID20=2281）。

用法：
  $PY md_include_audit.py --root <源码树1> --root <源码树2> \
      --resolve-root <完整源码树> [--json]
  $PY md_include_audit.py --verify-manifest <回填清单.json>   # 校验文件存在 + sha256
  $PY md_include_audit.py --selfcheck

只读取证：只读 .rs 文件与引用目标是否存在，不修改任何文件。
"""
import argparse
import hashlib
import json
import os
import re
import sys

REF = re.compile(r'include_(?:str|bytes)!\s*\(\s*"([^"]+)"')
SKIP_DIRS = {".cargo-home-wsl", "target", ".git", "node_modules", ".venv-mjlab"}


def scan(root, resolve_root=None):
    """返回 (refs, stats)：refs 每项含来源、行号、引用、本地/交叉解析存在性。"""
    refs = []
    bad_roots = []
    for base in root:
        base = os.path.normpath(base)
        if not os.path.isdir(base):
            # 2026-12-03：路径写错/挂载失败不能静默变成 AUDIT_OK。
            bad_roots.append(base)
            continue
        for dp, dn, fn in os.walk(base):
            dn[:] = [d for d in dn if d not in SKIP_DIRS]
            for name in fn:
                if not name.endswith(".rs"):
                    continue
                path = os.path.join(dp, name)
                try:
                    text = open(path, encoding="utf-8", errors="replace").read()
                except OSError:
                    continue
                for m in REF.finditer(text):
                    rel = m.group(1)
                    target = os.path.normpath(os.path.join(dp, rel))
                    present = os.path.isfile(target)
                    resolved = None
                    if not present and resolve_root:
                        parts = [p for p in rel.replace("\\", "/").split("/")
                                 if p not in ("", ".", "..")]
                        tail = parts[-1]
                        dirname = os.path.join(*parts[:-1]) if len(parts) > 1 else ""
                        for rb in resolve_root:
                            rb = os.path.normpath(rb)
                            for rdp, rdn, rfn in os.walk(rb):
                                rdn[:] = [d for d in rdn if d not in SKIP_DIRS]
                                if tail in rfn and (not dirname or rdp.endswith(dirname)):
                                    resolved = os.path.join(rdp, tail)
                                    break
                            if resolved:
                                break
                    refs.append({
                        "source": os.path.relpath(path, base).replace("\\", "/"),
                        "line": text.count("\n", 0, m.start()) + 1,
                        "ref": rel,
                        "present": present,
                        "resolved_in": resolved,
                    })
    missing = [r for r in refs if not r["present"] and not r["resolved_in"]]
    stats = {
        "refs": len(refs),
        "present": sum(1 for r in refs if r["present"]),
        "resolved_cross_tree": sum(1 for r in refs if not r["present"] and r["resolved_in"]),
        "missing": len(missing),
        "bad_roots": bad_roots,
        "verdict": ("ROOT_MISSING" if bad_roots
                    else "AUDIT_OK" if not missing else "MISSING_REFS"),
    }
    return refs, stats


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def verify_manifest(manifest_path):
    """校验回填清单：每条 path 存在且 sha256 匹配；返回判定字典。"""
    out = {"verdict": "UNVERIFIED", "checked": 0, "mismatches": []}
    try:
        with open(manifest_path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        out["error"] = "manifest_unreadable"
        return out
    rows = data.get("files") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        out["error"] = "manifest_empty"
        return out
    base = os.path.dirname(os.path.abspath(manifest_path))
    for row in rows:
        if not isinstance(row, dict):
            out["mismatches"].append({"path": "<not-a-dict>", "reason": "bad_row"})
            continue
        rel, want = row.get("path"), row.get("sha256")
        if not isinstance(rel, str) or not isinstance(want, str):
            out["mismatches"].append({"path": str(rel), "reason": "bad_row"})
            continue
        path = os.path.normpath(os.path.join(base, rel))
        if not os.path.isfile(path):
            out["mismatches"].append({"path": rel, "reason": "missing"})
            continue
        got = sha256_file(path)
        out["checked"] += 1
        if got.lower() != want.lower():
            out["mismatches"].append({"path": rel, "reason": "sha256",
                                      "got": got[:16], "want": want[:16]})
    out["counts_match"] = (data.get("file_count") == len(rows) and
                           data.get("ref_count") == sum(
                               len(r.get("refs", [])) for r in rows
                               if isinstance(r, dict)))
    if not out["counts_match"]:
        out["mismatches"].append({"path": "<manifest>", "reason": "count_mismatch"})
    out["verdict"] = ("MANIFEST_OK" if not out["mismatches"] else "MANIFEST_MISMATCH")
    return out


def selfcheck():
    import tempfile
    checks = []
    with tempfile.TemporaryDirectory() as td:
        t = os.path.join(td, "tree")
        os.makedirs(os.path.join(t, "src"))
        open(os.path.join(t, "src", "asset.txt"), "w").write("ok")
        open(os.path.join(t, "src", "lib.rs"), "w").write(
            'const A: &str = include_str!("asset.txt");\n'
            'const B: &str = include_str!("missing.txt");\n')
        refs, st = scan([t])
        checks.append(("finds_two_refs", st["refs"] == 2))
        checks.append(("present_one", st["present"] == 1))
        checks.append(("negative_missing", st["verdict"] == "MISSING_REFS" and st["missing"] == 1))
        r2 = os.path.join(td, "resolve")
        os.makedirs(os.path.join(r2, "src"))
        open(os.path.join(r2, "src", "missing.txt"), "w").write("x")
        _, st2 = scan([t], [r2])
        checks.append(("cross_tree_resolves", st2["verdict"] == "AUDIT_OK" and
                       st2["resolved_cross_tree"] == 1))
        missing_root = os.path.join(td, "none")
        empty = scan([missing_root])[1]
        checks.append(("negative_bad_root",
                       empty["verdict"] == "ROOT_MISSING" and
                       missing_root in empty["bad_roots"]))
        mf = os.path.join(t, "manifest.json")
        mf_rows = {"files": [{"path": "src/asset.txt", "sha256": sha256_file(os.path.join(t, "src", "asset.txt")),
                              "refs": ["lib.rs:1"]}], "file_count": 1, "ref_count": 1}
        with open(mf, "w", encoding="utf-8") as fh:
            json.dump(mf_rows, fh)
        checks.append(("manifest_ok", verify_manifest(mf)["verdict"] == "MANIFEST_OK"))
        open(os.path.join(t, "src", "asset.txt"), "w").write("tampered")
        bad = verify_manifest(mf)
        checks.append(("negative_manifest_tampered", bad["verdict"] == "MANIFEST_MISMATCH" and
                       any(x["reason"] == "sha256" for x in bad["mismatches"])))
        os.remove(os.path.join(t, "src", "asset.txt"))
        bad2 = verify_manifest(mf)
        checks.append(("negative_manifest_missing", bad2["verdict"] == "MANIFEST_MISMATCH" and
                       any(x["reason"] == "missing" for x in bad2["mismatches"])))
    passed = sum(1 for _, p in checks if p)
    print("SELFCHECK %d/%d" % (passed, len(checks)))
    for n, p in checks:
        if not p:
            print("  FAIL:", n)
    return 0 if passed == len(checks) else 3


def main(argv):
    ap = argparse.ArgumentParser(description="编译期 include 引用盘点（只读取证）")
    ap.add_argument("--root", action="append", default=[], help="待扫描源码树（可多次）")
    ap.add_argument("--resolve-root", action="append", default=[], help="交叉解析树（可多次）")
    ap.add_argument("--json", action="store_true", help="输出全部引用明细")
    ap.add_argument("--verify-manifest", help="校验回填清单的文件存在性与 sha256")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args(argv)
    if a.selfcheck:
        return selfcheck()
    if a.verify_manifest:
        rep = verify_manifest(a.verify_manifest)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["verdict"] == "MANIFEST_OK" else 3
    if not a.root:
        ap.print_usage(sys.stderr)
        return 2
    refs, st = scan(a.root, a.resolve_root)
    out = {"stats": st}
    if a.json:
        out["refs"] = refs
    else:
        out["missing_refs"] = [r for r in refs if not r["present"] and not r["resolved_in"]]
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if st["verdict"] == "AUDIT_OK" else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
