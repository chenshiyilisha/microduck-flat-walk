#!/usr/bin/env python3
"""板侧只读：确认 robotd 的发声前置（audio.enabled / bank wav / 播放设备）。

不改任何配置；只读 toml、find wav、查声卡。输出单行 JSON。
"""
import glob
import json
import os
import re
import subprocess

TOML = "/etc/robot/feetech-ft5/robotd.toml"


def run(cmd, timeout=10):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[:2000], "err": p.stderr.strip()[:300]}
    except Exception as e:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(e).__name__, str(e)[:160])}


def toml_audio():
    try:
        text = open(TOML, encoding="utf-8", errors="replace").read()
    except Exception as e:
        return {"readable": False, "error": str(e)[:160]}
    # 找 [audio] 段到下一个 [section]
    m = re.search(r"^\[audio\]\s*$([\s\S]*?)(?=^\[|\Z)", text, re.M)
    block = m.group(1) if m else ""
    enabled = None
    bank = None
    device = None
    for line in block.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or "=" not in line:
            continue
        k, v = [x.strip() for x in line.split("=", 1)]
        v = v.strip('"').strip("'")
        if k == "enabled":
            enabled = v.lower() in ("true", "1", "yes")
        elif k == "bank":
            bank = v
        elif k == "device":
            device = v
    return {"readable": True, "has_audio_section": bool(m), "enabled": enabled,
            "bank": bank, "device": device}


def bank_wavs(bank):
    if not bank:
        return {"bank": None, "count": 0, "tags": {}}
    try:
        files = glob.glob(os.path.join(bank, "*", "*.wav")) + glob.glob(os.path.join(bank, "*.wav"))
    except Exception as e:
        return {"bank": bank, "error": str(e)[:160]}
    tags = {}
    for f in files:
        rel = os.path.relpath(f, bank)
        tag = rel.split(os.sep)[0]
        tags[tag] = tags.get(tag, 0) + 1
    return {"bank": bank, "count": len(files), "tags": dict(sorted(tags.items()))}


def main():
    audio = toml_audio()
    bank = bank_wavs(audio.get("bank"))
    # robotd ExecStart 里的 audio 相关参数（可能被 drop-in 覆盖）
    execstart = run("systemctl show robotd.service -p ExecStart --no-pager 2>/dev/null")
    facts = {
        "provenance": "BOARD_AUDIO_PRECONDITION_READONLY",
        "toml": TOML,
        "audio": audio,
        "bank": bank,
        "robotd_execstart": execstart.get("out"),
        "aplay_devices": run("aplay -l 2>/dev/null").get("out"),
        "note": "只读；has_voice 最终以 robot.sound 的 IntentResult 为准",
    }
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
