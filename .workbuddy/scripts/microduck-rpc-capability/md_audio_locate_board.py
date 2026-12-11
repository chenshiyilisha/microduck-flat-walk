#!/usr/bin/env python3
"""板侧只读：定位 audio 配置来源与 sound bank 实际目录。

查：① toml 全文 audio 关键字 ② 常见 bank 路径下 wav ③ quack 工具是否存在及其调用。
不改任何东西。输出单行 JSON。
"""
import glob
import json
import os
import subprocess

TOML = "/etc/robot/feetech-ft5/robotd.toml"
BANK_CANDIDATES = [
    "/opt/robot/feetech-ft5/sounds",
    "/opt/robot/feetech-ft5-r5/sounds",
    "/opt/robot/sounds",
    "/opt/robot/voices",
    "/usr/share/robot/sounds",
    "/opt/robot/fanhao/sounds",
]


def run(cmd, timeout=10):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[:1500], "err": p.stderr.strip()[:300]}
    except Exception as e:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(e).__name__, str(e)[:160])}


def main():
    try:
        text = open(TOML, encoding="utf-8", errors="replace").read()
    except Exception as e:
        text = ""
    audio_lines = [ln.strip() for ln in text.splitlines()
                   if "audio" in ln.lower() or "sound" in ln.lower() or "bank" in ln.lower()]

    banks = []
    for b in BANK_CANDIDATES:
        if os.path.isdir(b):
            wavs = glob.glob(os.path.join(b, "*", "*.wav")) + glob.glob(os.path.join(b, "*.wav"))
            tags = {}
            for f in wavs:
                t = os.path.basename(os.path.dirname(f))
                tags[t] = tags.get(t, 0) + 1
            banks.append({"path": b, "wav_count": len(wavs), "tags": dict(sorted(tags.items()))})
        else:
            banks.append({"path": b, "exists": False})

    # 找全盘 wav（限制深度，避免慢）：常见 robotd 声音目录
    found = run("find /opt/robot -maxdepth 5 -name '*.wav' 2>/dev/null | head -40").get("out")

    facts = {
        "provenance": "BOARD_AUDIO_LOCATE_READONLY",
        "toml": TOML,
        "toml_audio_lines": audio_lines,
        "toml_has_[audio]": "[audio]" in text,
        "bank_candidates": banks,
        "wav_files_found": found,
        "quack_help": run("robotctl quack --help 2>&1 | head -20").get("out"),
        "note": "只读定位；不改配置/文件",
    }
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
