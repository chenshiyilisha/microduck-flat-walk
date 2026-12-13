#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧：在 robotd 实际读取的配置里启用 [proximity] 决策层（纯软件，不驱动物理）。

一手前提（本轮 cmdline + systemd drop-in 双证）：
  robotd --params /etc/robot/feetech-ft5/robotd.toml
取消：删掉追加的 [proximity] 段即可；原文件先备份到同目录 .bak-proximity-20261213。
阈值均为工程初值（非一手定值），须现场标定。启用后 proximity 只做决策+state 上报+sound，
head_follow/drive 能力位恒 false（固件里写死），零物理驱动。
"""
import argparse
import hashlib
import json
import shutil
import sys

PATH = "/etc/robot/feetech-ft5/robotd.toml"
BAK = PATH + ".bak-proximity-20261213"
BLOCK = [
    "",
    '["proximity"]',
    '"enabled" = true',
    '"avoid_m" = 0.20',
    '"follow_m" = 0.60',
    '"min_zones" = 2',
    '"sound_on_avoid" = true',
]


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="不传则只预检不写")
    a = ap.parse_args()
    text = open(PATH, encoding="utf-8").read()
    has = '[proximity]' in text.replace('"', '') or '"proximity"' in text
    result = {
        "path": PATH, "backup": BAK, "sha_before": sha(PATH),
        "already_has_proximity": has, "block": BLOCK,
    }
    if has:
        result["status"] = "ALREADY_ENABLED_NO_WRITE"
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return
    if not a.apply:
        result["status"] = "PRECHECK_OK_NO_WRITE"
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return
    shutil.copy2(PATH, BAK)
    # 幂等：末尾只有一个 [proximity] 段（前面已确认没有）
    new = text.rstrip("\n") + "\n" + "\n".join(BLOCK) + "\n"
    with open(PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(new)
    reread = open(PATH, encoding="utf-8").read()
    result.update({
        "sha_after": sha(PATH), "sha_backup": sha(BAK),
        "enabled_line_present": '"enabled" = true' in reread,
        "all_fields_present": all(line.strip() in reread for line in BLOCK if "=" in line),
        "status": "CONFIG_APPLIED",
    })
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
