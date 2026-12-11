#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读列出 /etc/robot 下 robotd*.toml 的路径、sha、policy 槽。"""
import hashlib
import json
import tomllib
from pathlib import Path

ROOTS = [Path("/etc/robot"), Path("/etc/robot/feetech-ft5")]


def main():
    out = {"files": []}
    seen = set()
    for root in ROOTS:
        if not root.is_dir():
            continue
        for p in sorted(root.glob("*.toml")) + sorted(root.glob("*.saved.toml")):
            if p in seen:
                continue
            seen.add(p)
            one = {"path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            try:
                cfg = tomllib.loads(p.read_text(encoding="utf-8"))
                po = cfg.get("policy", {})
                one["policy"] = {k: po.get(k) for k in ("walk", "stand", "custom_only", "enabled", "action_scale")}
            except Exception as e:
                one["parse_error"] = repr(e)
            out["files"].append(one)
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
