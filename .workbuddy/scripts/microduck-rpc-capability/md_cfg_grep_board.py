#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：查 [audio] pet_detect 真实配置来源与 capture device，判断改动面。零副作用。"""
import json
import subprocess


def sh(c, t=15):
    try:
        p = subprocess.run(c, shell=True, capture_output=True, text=True, timeout=t)
        return p.stdout.strip()[:2500]
    except Exception as e:
        return "ERR:" + str(e)[:120]


def main():
    paths = ["/etc/robot/feetech-ft5/robotd.toml", "/etc/robot/robotd.toml"]
    out = {"kind": "AUDIO_CONFIG_SOURCE_BOARD"}
    for p in paths:
        out[p] = {
            "pet_detect_lines": sh("grep -n -i 'pet_detect\\|pet_model' %s 2>/dev/null" % p),
            "device_lines": sh("grep -n -iE '^[[:space:]]*device[[:space:]]*=' %s 2>/dev/null | head -10" % p),
            "audio_section": sh("awk 'BEGIN{f=0} /^\\[audio\\]/{f=1} f{print NR\": \"$0} f&&/^\\[/&&$0!~/^\\[audio\\]/{c++; if(c>0)exit}' %s 2>/dev/null | head -40" % p),
        }
    # 当前生效值：robotctl configure --list 若有
    out["configure_list_audio"] = sh("robotctl configure --list 2>/dev/null | grep -iE 'pet|audio|capture' | head -20")
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
