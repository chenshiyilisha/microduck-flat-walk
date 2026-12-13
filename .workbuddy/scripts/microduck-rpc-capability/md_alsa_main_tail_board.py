#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json, subprocess
p=subprocess.run("tail -20 /usr/share/alsa/alsa.conf",shell=True,capture_output=True,text=True,timeout=15)
print(json.dumps({"kind":"ALSA_MAIN_TAIL_BOARD","rc":p.returncode,"stdout":p.stdout,"stderr":p.stderr},ensure_ascii=False))
