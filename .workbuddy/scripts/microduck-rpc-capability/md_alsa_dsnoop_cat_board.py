#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json, subprocess
p = subprocess.run("cat -n /usr/share/alsa/pcm/dsnoop.conf", shell=True, capture_output=True, text=True, timeout=15)
print(json.dumps({"kind":"ALSA_DSNOOP_CAT_BOARD","rc":p.returncode,"stdout":p.stdout,"stderr":p.stderr}, ensure_ascii=False))
