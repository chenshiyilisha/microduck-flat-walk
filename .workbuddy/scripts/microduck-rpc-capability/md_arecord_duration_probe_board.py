#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json, subprocess, time
DEV="dsnoop:CARD=aic3104,DEV=0"
def t(cmd,timeout):
    t0=time.time()
    try:
        p=subprocess.run(cmd,shell=True,capture_output=True,timeout=timeout)
        return {"rc":p.returncode,"bytes":len(p.stdout),"err":p.stderr.decode("utf-8","replace")[-200:],"sec":round(time.time()-t0,1)}
    except subprocess.TimeoutExpired as e:
        return {"rc":"TIMEOUT","bytes":len(e.stdout or b""),"err":(e.stderr or b"").decode("utf-8","replace")[-200:],"sec":round(time.time()-t0,1)}
out={"kind":"ARECORD_DURATION_PROBE"}
out["with_d2"]=t("arecord -D %s -f S16_LE -c 1 -r 16000 -q -d 2 2>/dev/null | cat"%DEV, 12)
out["with_timeout5"]=t("timeout 5 arecord -D %s -f S16_LE -c 1 -r 16000 -q 2>/dev/null | head -c 160000"%DEV, 12)
print(json.dumps(out,ensure_ascii=False))
