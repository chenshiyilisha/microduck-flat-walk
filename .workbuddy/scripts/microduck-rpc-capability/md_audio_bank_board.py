#!/usr/bin/env python3
"""板侧只读：精确读 [audio] 段（兼容带引号 key）+ 全量 voice-bank tag 统计。"""
import glob
import json
import os
import re

TOML = "/etc/robot/feetech-ft5/robotd.toml"


def main():
    text = open(TOML, encoding="utf-8", errors="replace").read()
    # 兼容 ["audio"] 与 [audio]，key 可带引号
    m = re.search(r'^\["?audio"?\]\s*$([\s\S]*?)(?=^\[|\Z)', text, re.M)
    block = m.group(1) if m else ""
    cfg = {}
    for line in block.splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" not in line:
            continue
        k, v = [x.strip() for x in line.split("=", 1)]
        k = k.strip('"').strip("'")
        v = v.strip().strip('"').strip("'")
        cfg[k] = v

    bank = cfg.get("bank")
    tags = {}
    total = 0
    if bank and os.path.isdir(bank):
        for wav in glob.glob(os.path.join(bank, "*", "*.wav")):
            tag = os.path.basename(os.path.dirname(wav))
            tags[tag] = tags.get(tag, 0) + 1
            total += 1

    print(json.dumps({
        "provenance": "BOARD_AUDIO_BANK_READONLY",
        "audio_section_found": bool(m),
        "audio_cfg": cfg,
        "bank": bank,
        "bank_exists": bool(bank and os.path.isdir(bank)),
        "wav_total": total,
        "tags": dict(sorted(tags.items())),
        "has_voice_expected": (cfg.get("enabled", "").lower() in ("true", "1", "yes")) and total > 0,
        "note": "只读；has_voice 最终以 robot.sound IntentResult 为准",
    }, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
