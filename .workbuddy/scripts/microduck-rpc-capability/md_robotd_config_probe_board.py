#!/usr/bin/env python3
"""板侧只读探针：dump robotd.toml 关键段 + 候选 policy 目录 contract 摘要。

打印一行 JSON；不写任何文件、不改服务、不碰串口。
"""
import hashlib
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

CFG = Path("/etc/robot/feetech-ft5/robotd.toml")
MODELS = Path("/opt/robot/feetech-ft5-r5/models")


def main():
    out = {"probe": "robotd_config_v1", "config_path": str(CFG)}
    if not CFG.exists():
        out["error"] = "config_missing"
        print(json.dumps(out, ensure_ascii=False))
        return
    raw = CFG.read_bytes()
    out["sha256"] = hashlib.sha256(raw).hexdigest()
    out["stat"] = {k: getattr(CFG.stat(), k) for k in ("st_size", "st_mode", "st_mtime", "st_uid", "st_gid")}
    cfg = tomllib.loads(raw.decode("utf-8"))
    out["sections"] = sorted(cfg.keys())
    out["policy"] = cfg.get("policy", {})
    out["slot_lines"] = [repr(ln) for ln in raw.decode("utf-8").splitlines()
                         if "walk" in ln or "stand" in ln][:20]
    out["safety"] = {k: v for k, v in cfg.get("safety", {}).items() if k in ("limp_fall",)}
    out["audio_bank"] = cfg.get("audio", {}).get("bank")
    # systemd ExecStart（只读）：是否存在 --no-policy 之类覆盖
    try:
        r = subprocess.run(
            ["systemctl", "show", "robotd.service", "-p", "ExecStart", "-p", "ActiveState", "-p", "SubState", "--no-pager"],
            capture_output=True, text=True, timeout=10,
        )
        out["service"] = {"rc": r.returncode, "lines": r.stdout.splitlines(), "err": r.stderr[:200]}
    except Exception as e:
        out["service"] = {"error": repr(e)}

    cands = []
    if MODELS.is_dir():
        for d in sorted(MODELS.iterdir()):
            if not d.is_dir():
                continue
            one = {"dir": str(d), "name": d.name}
            for fn in ("manifest.json", "deployment-contract.json"):
                p = d / fn
                one[fn] = p.exists()
                if p.exists():
                    try:
                        j = json.loads(p.read_text(encoding="utf-8"))
                        if fn == "manifest.json":
                            one["manifest"] = {k: j.get(k) for k in
                                               ("schema_version", "onnx_sha256", "task", "servos", "model_api", "obs_len", "action_len", "slot")}
                        else:
                            one["contract"] = {
                                "schema": j.get("schema"),
                                "slot": j.get("slot"),
                                "task": j.get("task"),
                                "control_hz": j.get("control_hz"),
                                "target_firmware": j.get("target_firmware"),
                                "hardware_adapter_required": j.get("hardware_adapter_required"),
                            }
                    except Exception as e:
                        one[fn + "_error"] = repr(e)
            one["onnx"] = (d / "policy.onnx").exists()
            cands.append(one)
    out["candidates"] = cands
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(json.dumps({"probe": "robotd_config_v1", "error": repr(e)}, ensure_ascii=False))
        sys.exit(0)
