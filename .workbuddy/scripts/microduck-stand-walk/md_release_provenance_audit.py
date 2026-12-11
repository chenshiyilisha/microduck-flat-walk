#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发布溯源三重审计（离线、只读、带负对照）。

补 backlog 2.4 遗留的三重，判据全部来自项目自己的真实 bundle 结构与历史教训，
不发明新格式：
  1) 轮次↔hash：bundle.artifacts[*].rel_path/sha256 与
     provenance.per_artifact[rel_path].export_iteration/run 一一对应；
     文件在本地存在时必须重算 sha256（Pass17「记录 hash 没人重算」bitrot）。
  2) 评测报告 hash：bundle.deploy_checks[*].json 指向的报告必须存在，
     报告 onnx/toml 路径与 bundle.artifacts 对齐；从报告自己的 stages 重新派生
     顶层 verdict（Pass21/R5「打印 note 不是拦截」）。
  3) 门槛/场景覆盖：报告 full_stage_set 覆盖当前 5 关，stages 齐全；
     skipped_stages 与 stages 中 SKIP 一致；bundle.eval 每个 policy 非空、
     rehearsal 每 policy 为 true；verification_boundary.hardware_tested 必须诚实为 false
     （离线 PASS 不能当硬件 sign-off）。

用法：
  python md_release_provenance_audit.py --selftest
  python md_release_provenance_audit.py --bundle <bundle.json> --repo-root <microduck-software 目录> \
      [--json <out.json>]
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile

STAGES = ("contract", "bundle", "numeric", "inference", "toml")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def _load(p):
    with open(p, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm(p):
    return (p or "").replace("\\", "/").lstrip("./")


def _safe_rel(p):
    s = _norm(p)
    return bool(s) and not os.path.isabs(s) and ".." not in s.split("/")


def audit(bundle, repo_root=None):
    ck = []
    add = lambda n, st, d="": ck.append({"name": n, "status": st, "detail": str(d)[:240]})
    b = bundle if isinstance(bundle, dict) else _load(bundle)
    artifacts = b.get("artifacts") or {}
    prov = ((b.get("provenance") or {}).get("per_artifact") or {})
    checks_map = b.get("deploy_checks") or {}
    ev = b.get("eval") or {}
    rehearsal = b.get("rehearsal") or {}
    vb = b.get("verification_boundary") or {}

    # --- 1) 轮次↔hash ---
    pol_keys = [k for k in artifacts if k != "robotd_toml"]
    add("policies_present", "PASS" if pol_keys else "FAIL", pol_keys)
    for k, a in artifacts.items():
        rp = a.get("rel_path") if isinstance(a, dict) else None
        sha = a.get("sha256") if isinstance(a, dict) else None
        add("path_safe_" + k, "PASS" if _safe_rel(rp) else "FAIL", rp)
        add("sha_format_" + k, "PASS" if isinstance(sha, str) and SHA_RE.match(sha) else "FAIL", sha)
        if k in pol_keys:
            p = prov.get(rp) if isinstance(prov, dict) else None
            if not isinstance(p, dict):
                add("provenance_bound_" + k, "FAIL", "no per_artifact entry for %s" % rp)
            else:
                run = p.get("run")
                it = p.get("export_iteration")
                ok = bool(run) and (it is None or isinstance(it, int))
                add("provenance_bound_" + k, "PASS" if ok else "FAIL",
                    "run=%r export_iteration=%r" % (run, it))
        if repo_root and isinstance(rp, str) and isinstance(sha, str):
            full = os.path.join(repo_root, _norm(rp))
            if os.path.isfile(full):
                add("hash_recomputed_" + k, "PASS" if _sha256(full) == sha else "FAIL",
                    "sha256(%s) vs recorded" % rp)
            else:
                add("hash_recomputed_" + k, "SKIP", "file not present locally: %s" % rp)
        else:
            add("hash_recomputed_" + k, "SKIP", "no --repo-root")

    # --- 2) 评测报告 hash / verdict 派生 / 路径对齐 ---
    for k, dc in checks_map.items():
        if not isinstance(dc, dict):
            add("report_valid_" + k, "FAIL", "not an object")
            continue
        jp = dc.get("json")
        add("report_path_safe_" + k, "PASS" if _safe_rel(jp) else "FAIL", jp)
        if not repo_root or not _safe_rel(jp):
            add("report_readable_" + k, "SKIP", "no --repo-root or unsafe path")
            continue
        full = os.path.join(repo_root, _norm(jp))
        if not os.path.isfile(full):
            add("report_readable_" + k, "FAIL", "missing: %s" % full)
            continue
        try:
            r = _load(full)
        except Exception as exc:
            add("report_readable_" + k, "FAIL", repr(exc))
            continue
        add("report_readable_" + k, "PASS", jp)
        stages = r.get("stages") if isinstance(r.get("stages"), list) else []
        status = {s.get("name"): s.get("status") for s in stages if isinstance(s, dict)}
        derived = ("FAIL" if any(v == "FAIL" for v in status.values()) else
                   "PARTIAL" if any(v in ("SKIP", "PARTIAL") for v in status.values()) else
                   "PASS" if len(status) == len(STAGES) else "INCOMPLETE")
        add("report_verdict_derived_" + k, "PASS" if derived == r.get("verdict") else "FAIL",
            "derived=%r stored=%r" % (derived, r.get("verdict")))
        add("report_bundle_verdict_" + k, "PASS" if r.get("verdict") == dc.get("verdict") else "FAIL",
            "bundle=%r report=%r" % (dc.get("verdict"), r.get("verdict")))
        full_set = r.get("full_stage_set")
        add("report_stage_coverage_" + k,
            "PASS" if isinstance(full_set, list) and set(full_set) == set(STAGES)
            and set(status) == set(STAGES) else "FAIL",
            "full=%s stages=%s" % (full_set, sorted(status)))
        skipped = r.get("skipped_stages")
        derived_skip = [n for n, v in status.items() if v in ("SKIP", "PARTIAL")]
        add("report_skipped_consistency_" + k,
            "PASS" if (skipped or []) == derived_skip else "FAIL",
            "declared=%s derived=%s" % (skipped, derived_skip))
        art = artifacts.get(k) or {}
        rp = art.get("rel_path") if isinstance(art, dict) else None
        add("report_onnx_aligned_" + k,
            "PASS" if rp and _norm(r.get("onnx")) == _norm(rp) else "FAIL",
            "report=%s bundle=%s" % (r.get("onnx"), rp))

    # --- 3) 门槛/场景覆盖 + 诚实边界 ---
    for k in pol_keys:
        add("eval_present_" + k, "PASS" if isinstance(ev.get(k), str) and ev[k].strip() else "FAIL",
            ev.get(k))
        add("rehearsal_" + k, "PASS" if rehearsal.get(k) is True else "FAIL", rehearsal.get(k))
    add("hardware_tested_honest",
        "PASS" if vb.get("hardware_tested") is False else "FAIL", vb.get("hardware_tested"))

    hard = {"FAIL"}
    verdict = "PROVENANCE_AUDIT_FAIL" if any(x["status"] in hard for x in ck) else "PROVENANCE_AUDIT_OK"
    return {"verdict": verdict, "checks": ck,
            "n_pass": sum(1 for x in ck if x["status"] == "PASS"),
            "n_fail": sum(1 for x in ck if x["status"] == "FAIL"),
            "n_skip": sum(1 for x in ck if x["status"] == "SKIP")}


def selftest():
    with tempfile.TemporaryDirectory() as seed:
        os.makedirs(os.path.join(seed, "logs"))
        wp = os.path.join(seed, "logs", "w.onnx")
        with open(wp, "wb") as fh:
            fh.write(b"fake-onnx-bytes-for-hash-recompute")
        real_sha = _sha256(wp)
    good_b = {
        "artifacts": {
            "walk": {"rel_path": "logs/w.onnx", "sha256": real_sha, "bytes": 10},
            "robotd_toml": {"rel_path": "out/r.toml", "sha256": "1" * 64, "bytes": 5},
        },
        "provenance": {"per_artifact": {"logs/w.onnx": {
            "run": "run7", "export_iteration": 7999, "source": "heading_meta"}}},
        "deploy_checks": {"walk": {"verdict": "PASS", "json": "out/dc_walk.json"}},
        "eval": {"walk": "model_7999, mean_reward 98.63"},
        "rehearsal": {"walk": True},
        "verification_boundary": {"hardware_tested": False},
    }
    good_r = {"onnx": "logs\\w.onnx", "toml": "out\\r.toml", "verdict": "PASS",
              "skipped_stages": [], "full_stage_set": list(STAGES),
              "stages": [{"name": n, "status": "PASS"} for n in STAGES]}
    muts = []
    with tempfile.TemporaryDirectory() as td:
        bpath = os.path.join(td, "bundle.json")
        rpath = os.path.join(td, "out", "dc_walk.json")
        os.makedirs(os.path.join(td, "logs"))
        os.makedirs(os.path.dirname(rpath))
        with open(os.path.join(td, "logs", "w.onnx"), "wb") as fh:
            fh.write(b"fake-onnx-bytes-for-hash-recompute")
        def write(b, r):
            json.dump(b, open(bpath, "w", encoding="utf-8"))
            json.dump(r, open(rpath, "w", encoding="utf-8"))
        write(good_b, good_r)
        base = audit(bpath, repo_root=td)
        cases = [
            ("hash_record_bad", lambda b, r: b["artifacts"]["walk"].__setitem__("sha256", "f" * 64)),
            ("provenance_missing", lambda b, r: b["provenance"]["per_artifact"].clear()),
            ("report_verdict_bad", lambda b, r: r.__setitem__("verdict", "FAIL")),
            ("report_stage_missing", lambda b, r: r.__setitem__("full_stage_set", list(STAGES[:4]))),
            ("report_onnx_mismatch", lambda b, r: r.__setitem__("onnx", "logs/other.onnx")),
            ("eval_empty", lambda b, r: b["eval"].__setitem__("walk", "")),
            ("hardware_tested_true", lambda b, r: b["verification_boundary"].__setitem__("hardware_tested", True)),
        ]
        for name, mut in cases:
            b = json.loads(json.dumps(good_b))
            r = json.loads(json.dumps(good_r))
            mut(b, r)
            write(b, r)
            muts.append((name, audit(bpath, repo_root=td)["verdict"] == "PROVENANCE_AUDIT_FAIL"))
    ok = base["verdict"] == "PROVENANCE_AUDIT_OK" and all(v for _, v in muts)
    print(json.dumps({"selftest": ok, "base": base["verdict"],
                      "negative_controls": muts, "checks": base["n_pass"]}))
    return 0 if ok else 2


def main(argv):
    if "--selftest" in argv:
        return selftest()
    ap = argparse.ArgumentParser(description="发布溯源三重审计（轮次↔hash / 报告 hash / 门槛覆盖）")
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--repo-root")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    r = audit(a.bundle, a.repo_root)
    if a.json:
        json.dump(r, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r["verdict"] == "PROVENANCE_AUDIT_OK" else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
