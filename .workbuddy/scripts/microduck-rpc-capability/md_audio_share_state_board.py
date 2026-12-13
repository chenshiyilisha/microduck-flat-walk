#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import hashlib, json, os, subprocess

def sha(p):
    if not os.path.isfile(p): return None
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for b in iter(lambda:f.read(1<<20),b''): h.update(b)
    return h.hexdigest()

def main():
    cfg='/etc/robot/feetech-ft5/robotd.toml'
    text=open(cfg,encoding='utf-8').read() if os.path.exists(cfg) else ''
    out={
      'kind':'AUDIO_SHARE_STATE_BOARD',
      'robotd_sha256':sha('/opt/robot/fanhao/robotd'),
      'asound_exists':os.path.exists('/etc/asound.conf'),
      'asound_sha256':sha('/etc/asound.conf'),
      'capture_device_line':[l for l in text.splitlines() if 'capture_device' in l],
      'arecord':subprocess.run("ps -eo pid,user,cmd | grep '[a]record' | head -5",shell=True,capture_output=True,text=True).stdout.strip(),
      'health':subprocess.run("robotctl health 2>&1 | head -6",shell=True,capture_output=True,text=True).stdout.strip(),
    }
    print(json.dumps(out,ensure_ascii=False))

if __name__=='__main__': main()
