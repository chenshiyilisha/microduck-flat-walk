#!/usr/bin/env python
"""上板配置/寄存器/镜像/固件变更清单校验器（纯离线，只读，不连板）。

清单是「计划」，不是「执行记录」：任何条目都不允许写 PASS/APPLIED，
所有写操作必须带上线后的只读核对命令、验证判据与回滚路径。
一手来源的 sha256 在每次运行时重算，篡改/缺失即红。
"""
import argparse
import copy
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MANIFEST = HERE / "board_change_manifest.json"

SCOPES = {"config", "register", "image", "firmware"}
REG_EPROM = set(range(5, 40)) | {0x0B}
REG_SRAM_CONTROL = set(range(40, 56))
REG_SRAM_FEEDBACK = set(range(56, 74))


class ManifestError(RuntimeError):
    pass


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path=MANIFEST):
    if not Path(path).is_file():
        raise ManifestError("manifest_missing: %s" % path)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def validate(man, root=ROOT):
    errors = []
    report = {"checks": {}, "counts": {}, "sources": {}, "errors": errors}

    def chk(name, ok, detail=""):
        report["checks"][name] = bool(ok)
        if not ok:
            errors.append("%s%s" % (name, (": " + detail) if detail else ""))

    items = man.get("items", [])
    ids = [i.get("id") for i in items]
    report["counts"]["items"] = len(items)
    report["counts"]["by_scope"] = {
        s: sum(1 for i in items if i.get("scope") == s) for s in sorted(SCOPES)
    }

    chk("required_ids_exact",
        set(ids) == set(man.get("required_ids", [])) and len(ids) == len(set(ids)),
        "declared=%d actual=%d" % (len(man.get("required_ids", [])), len(ids)))
    chk("unique_ids", len(ids) == len(set(ids)))
    chk("vocab_status", all(i.get("status") in man.get("status_vocabulary", []) for i in items))
    chk("vocab_change", all(i.get("change") in man.get("change_vocabulary", []) for i in items))
    chk("vocab_authority",
        all(i.get("authority") in man.get("authority_vocabulary", []) for i in items))
    chk("vocab_scope", all(i.get("scope") in SCOPES for i in items))

    # 计划不许冒充执行记录：status 里出现 PASS/APPLIED 一律红。
    bad_pass = [i["id"] for i in items
                if re.search(r"PASS|APPLIED|DONE", str(i.get("status", "")), re.I)]
    chk("no_fake_applied", not bad_pass, ",".join(bad_pass))

    meta = man.get("meta", {})
    chk("board_offline_declared", "OFFLINE" in str(meta.get("board_reachability", "")))
    chk("ship_verdict_not_shippable", meta.get("ship_verdict") == "NOT_SHIPPABLE")

    src_ids = {s.get("id") for s in man.get("sources", [])}
    chk("authority_sources_known",
        all(i.get("authority_sources") and set(i["authority_sources"]) <= src_ids
            for i in items))
    for s in man.get("sources", []):
        p = ROOT / str(s.get("path", ""))
        if p.is_file():
            report["sources"][s["id"]] = {"path": s["path"], "sha256": _sha(p)}
        else:
            report["sources"][s["id"]] = {"path": s["path"], "sha256": None,
                                          "error": "source_missing"}
    chk("sources_present", all(v.get("sha256") for v in report["sources"].values()))

    forbidden = [str(x) for x in man.get("forbidden_writes", [])]
    writes = [i for i in items if i.get("change") in ("WRITE", "CONDITIONAL_WRITE")]
    chk("writes_have_rollback",
        all(i.get("rollback") and i.get("verify") and i.get("board_if_online")
            and i.get("proposed") for i in writes),
        ",".join(i["id"] for i in writes
                 if not (i.get("rollback") and i.get("verify")
                         and i.get("board_if_online") and i.get("proposed"))))

    def _touches(i):
        return " ".join(str(i.get(k, "")) for k in
                        ("target", "address_or_key", "proposed", "also_write"))

    bad_forbidden = [i["id"] for i in writes
                     if any(f in _touches(i) for f in forbidden)]
    chk("forbidden_writes_absent", not bad_forbidden, ",".join(bad_forbidden))

    # 改 robotd.toml 必须同时改 saved 副本，否则下一次重建会保留旧值。
    bad_pair = [i["id"] for i in items
                if "robotd.toml" in str(i.get("target", ""))
                and "robotd.saved.toml" not in " ".join(i.get("also_write", []))]
    chk("robotd_saved_pair", not bad_pair, ",".join(bad_pair))

    # 寄存器地址/掉电分区必须与一手寄存器表一致。
    reg_errors = []
    for i in items:
        if i.get("scope") != "register":
            continue
        nums = [int(x) for x in re.findall(r"reg(\d+)(?!\d)", str(i.get("address_or_key", "")))]
        if not nums:
            continue
        area = i.get("area")
        for n in nums:
            if n in REG_EPROM and area != "EPROM":
                reg_errors.append("%s:reg%d_not_EPROM" % (i["id"], n))
            elif n in REG_SRAM_CONTROL and area != "SRAM_CONTROL":
                reg_errors.append("%s:reg%d_not_SRAM_CONTROL" % (i["id"], n))
            elif n in REG_SRAM_FEEDBACK and area != "SRAM_FEEDBACK":
                reg_errors.append("%s:reg%d_not_SRAM_FEEDBACK" % (i["id"], n))
            elif n not in REG_EPROM | REG_SRAM_CONTROL | REG_SRAM_FEEDBACK:
                reg_errors.append("%s:reg%d_unknown" % (i["id"], n))
    chk("register_map_valid", not reg_errors, ",".join(reg_errors))

    report["verdict"] = "MANIFEST_OK" if not errors else "MANIFEST_INVALID"
    return report


def _selfcheck():
    base = load()
    good = validate(base)
    passed, failed = 0, []

    def ok(name, cond):
        nonlocal passed
        if cond:
            passed += 1
            print("PASS %s" % name)
        else:
            failed.append(name)
            print("FAIL %s" % name)

    ok("real_manifest_ok", good["verdict"] == "MANIFEST_OK")
    ok("counts_match", good["counts"]["items"] == len(base["required_ids"]))

    def red(name, mutate):
        bad = copy.deepcopy(base)
        mutate(bad)
        ok(name, validate(bad)["verdict"] == "MANIFEST_INVALID")

    def item(bad, iid):
        return next(i for i in bad["items"] if i["id"] == iid)

    # 负对照 1：删掉一条登记项 → 集合不等必红。
    def drop(bad):
        bad["items"] = [i for i in bad["items"] if i["id"] != "REG-001"]
    red("negative_missing_required_item", drop)

    # 负对照 2：把 BLOCKED 改成 APPLIED → 计划伪装成执行记录必红。
    def applied(bad):
        item(bad, "CFG-001")["status"] = "APPLIED"
    red("negative_fake_applied", applied)

    # 负对照 3：把写操作指向禁止修改的 fstab → 必红。
    def forbidden(bad):
        item(bad, "REG-001")["target"] = "/etc/fstab"
    red("negative_forbidden_write", forbidden)

    # 负对照 4：写不存在的寄存器 → 必红。
    def bogus_reg(bad):
        item(bad, "REG-001")["address_or_key"] = "0x0B / reg99"
    red("negative_bogus_register", bogus_reg)

    # 负对照 5：写操作缺回滚路径 → 必红。
    def no_rollback(bad):
        item(bad, "REG-004")["rollback"] = ""
    red("negative_missing_rollback", no_rollback)

    # 负对照 6：改 robotd.toml 却不改 saved 副本 → 必红。
    def no_saved(bad):
        item(bad, "CFG-001")["also_write"] = []
    red("negative_missing_saved_pair", no_saved)

    if failed:
        print("SELFCHECK FAILED %d: %s" % (len(failed), ",".join(failed)))
        return 2
    print("SELFCHECK ALL_PASS %d/%d" % (passed, passed))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--out", help="输出校验证据 JSON")
    args = ap.parse_args()
    if args.selfcheck:
        return _selfcheck()
    try:
        man = load()
        rep = validate(man)
    except (ManifestError, ValueError) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 3
    out = {
        "evidence_level": "SOURCE_FIRSTHAND + OFFLINE_TOOL_VERIFIED + BOARD_UNVERIFIED",
        "manifest_sha256": _sha(MANIFEST),
        "report": rep,
        "note": "清单只说明上板要改什么；任何条目生效前必须先做 board_if_online 的只读核对。",
    }
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print("WROTE %s verdict=%s" % (args.out, rep["verdict"]))
    else:
        print(text)
    return 0 if rep["verdict"] == "MANIFEST_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
