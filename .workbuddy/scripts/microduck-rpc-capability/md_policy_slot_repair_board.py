#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧 policy 槽修复：只改 walk/stand 两个值，带前置条件+备份+原子替换。

用法（经通用 runner）：
  ... md_board_runner.py <本脚本> --args '--selftest'   # 离线负对照
  ... md_board_runner.py <本脚本> --args '--dry-run'
  ... md_board_runner.py <本脚本> --args '--apply'

不启 policy、不碰寄存器、不改其他键。输出一行 JSON。
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tomllib
from pathlib import Path

CFG = Path("/etc/robot/feetech-ft5/robotd.toml")
EXPECTED_SHA = "339f4cad94215565fb8cda0fbf2ad11ce6e979d15214ba3a5ea9df3ffc57eb55"
OLD_WALK = "/opt/robot/policies/releases/seed-v5/alpha_stand.onnx"
OLD_STAND = "/opt/robot/policies/releases/seed-v5/alpha_stand.onnx"
NEW_WALK = ("/opt/robot/feetech-ft5-r5/models/"
            "1cbf8730eadd75a5704332c9f3c10f60/policy.onnx")
NEW_STAND = "none"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def replace_slot_value(text, key, new_value):
    """只替换唯一一个 key 的引号值，保留缩进/注释/其余字节。"""
    pat = re.compile(r'(?m)^(?P<pre>\s*"?%s"?\s*=\s*)(?P<val>"[^"\n]*"|\'[^\'\n]*\')(?P<post>[^\n]*)$'
                     % re.escape(key))
    hits = list(pat.finditer(text))
    if len(hits) != 1:
        raise RuntimeError("slot_line_count_%s=%d" % (key, len(hits)))
    h = hits[0]
    quoted = json.dumps(new_value, ensure_ascii=False)
    return text[:h.start("val")] + quoted + text[h.end("val"):]


def verify_text(old_text, new_text):
    """反向替换必须逐字回到原文，否则说明改到了别的字节。"""
    back = replace_slot_value(new_text, "walk", OLD_WALK)
    back = replace_slot_value(back, "stand", OLD_STAND)
    if back != old_text:
        raise RuntimeError("unexpected_extra_diff")
    return True


def preflight(raw):
    """纯函数：返回 (parsed, new_text)，不满足前置条件就抛错。"""
    if sha(raw) != EXPECTED_SHA:
        raise RuntimeError("config_sha_mismatch")
    text = raw.decode("utf-8")
    cfg = tomllib.loads(text)
    p = cfg.get("policy", {})
    if p.get("walk") != OLD_WALK or p.get("stand") != OLD_STAND:
        raise RuntimeError("old_slot_values_mismatch")
    if p.get("custom_only") is not True or p.get("enabled") is not True:
        raise RuntimeError("custom_only_or_enabled_mismatch")
    if cfg.get("control", {}).get("hz") != 50 or cfg.get("bus", {}).get("port") != "/dev/ttyS2":
        raise RuntimeError("hz_or_port_mismatch")
    model = Path(NEW_WALK).parent
    manifest_p, contract_p = model / "manifest.json", model / "deployment-contract.json"
    if not Path(NEW_WALK).is_file() or not manifest_p.is_file() or not contract_p.is_file():
        raise RuntimeError("target_export_incomplete")
    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    contract = json.loads(contract_p.read_text(encoding="utf-8"))
    if manifest.get("onnx_sha256") != sha(Path(NEW_WALK).read_bytes()):
        raise RuntimeError("target_onnx_sha_mismatch")
    if manifest.get("task") != contract.get("task") or contract.get("slot") != "walk":
        raise RuntimeError("target_task_or_slot_mismatch")
    if contract.get("control_hz") != 50:
        raise RuntimeError("target_hz_mismatch")
    new_text = replace_slot_value(text, "walk", NEW_WALK)
    new_text = replace_slot_value(new_text, "stand", NEW_STAND)
    verify_text(text, new_text)
    parsed = tomllib.loads(new_text)["policy"]
    if parsed.get("walk") != NEW_WALK or parsed.get("stand") != NEW_STAND:
        raise RuntimeError("new_parse_mismatch")
    return cfg, new_text, {"target_task": contract.get("task"),
                           "target_firmware_p": contract.get("hardware_command", {}).get("firmware_kp_raw")}


def selftest():
    try:
        sample = '[policy]\n"walk" = "/old/a.onnx" # c\n"stand" = "/old/b.onnx"\n'
        a = replace_slot_value(sample, "walk", "/new/x.onnx")
        a = replace_slot_value(a, "stand", "none")
        assert a.count("/new/x.onnx") == 1 and '"stand" = "none"' in a and "# c" in a
        b = replace_slot_value(a, "walk", "/old/a.onnx")
        b = replace_slot_value(b, "stand", "/old/b.onnx")
        assert b == sample, "roundtrip"
        # 负对照 1：key 不存在必须红
        try:
            replace_slot_value(sample, "no_such_key", "x")
            return {"selftest": False, "fail": "missing_key_not_rejected"}
        except RuntimeError:
            pass
        # 负对照 2：多余改动必须红
        try:
            verify_text(sample, a.replace("# c", "# changed"))
            return {"selftest": False, "fail": "extra_diff_not_rejected"}
        except RuntimeError:
            pass
        # 负对照 3：错误 sha 必须红
        try:
            preflight(b"not the baseline")
            return {"selftest": False, "fail": "bad_sha_not_rejected"}
        except RuntimeError:
            pass
        return {"selftest": True, "checks": 3, "negative_controls": 3}
    except Exception as e:
        return {"selftest": False, "error": repr(e)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        print(json.dumps(selftest(), ensure_ascii=False))
        return
    out = {"action": "dry-run" if a.dry_run else ("apply" if a.apply else "none")}
    raw = CFG.read_bytes()
    out["config_sha_before"] = sha(raw)
    _, new_text, extra = preflight(raw)
    new_raw = new_text.encode("utf-8")
    out.update(extra)
    out["config_sha_after"] = sha(new_raw)
    out["changed_lines"] = [ln for ln in new_text.splitlines()
                            if re.match(r'\s*"(?:walk|stand)"\s*=', ln)]
    backup = CFG.with_name(CFG.name + ".bak-20261205-policy-slot")
    out["backup_path"] = str(backup)
    if a.dry_run:
        out["result"] = "DRY_RUN_OK"
    elif a.apply:
        if backup.exists():
            raise RuntimeError("backup_already_exists")
        st = CFG.stat()
        with open(backup, "xb") as f:
            f.write(raw)
        os.chmod(backup, st.st_mode & 0o777)
        tmp = CFG.with_name(CFG.name + ".tmp-repair")
        with open(tmp, "wb") as f:
            f.write(new_raw)
        os.chmod(tmp, st.st_mode & 0o777)
        os.replace(tmp, CFG)
        after = CFG.read_bytes()
        parsed = tomllib.loads(after.decode("utf-8"))["policy"]
        if sha(after) != out["config_sha_after"] or parsed.get("walk") != NEW_WALK or parsed.get("stand") != NEW_STAND:
            raise RuntimeError("post_apply_verify_failed")
        out["result"] = "APPLY_OK"
        out["config_sha_verified"] = sha(after)
    else:
        out["result"] = "NO_ACTION"
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(json.dumps({"action": "error", "error": repr(e)}, ensure_ascii=False))
        sys.exit(3)
