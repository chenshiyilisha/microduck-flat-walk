#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json, subprocess
p=subprocess.run("grep -n 'asound.conf\\|\\.asoundrc' /usr/share/alsa/alsa.conf /usr/share/alsa/alsa.conf.d/* 2>/dev/null | head -30",shell=True,capture_output=True,text=True,timeout=15)
print(json.dumps({"kind":"ALSA_ETC_INCLUDE_BOARD","rc":p.returncode,"stdout":p.stdout,"stderr":p.stderr},ensure_ascii=False))
