#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json, subprocess
def sh(c,t=10):
    try:
        p=subprocess.run(c,shell=True,capture_output=True,text=True,timeout=t)
        return {"rc":p.returncode,"out":p.stdout.strip()[:800],"err":p.stderr.strip()[:300]}
    except Exception as e:
        return {"rc":"EXC","out":"","err":repr(e)[:150]}
out={"kind":"ALSA_STATE_QUICK"}
out["arecord_procs"]=sh("ps -eo pid,user,stat,etime,cmd | grep '[a]record'")
out["kws_procs"]=sh("ps -eo pid,user,stat,etime,cmd | grep '[m]d-kws-worker'")
out["pet_procs"]=sh("ps -eo pid,user,stat,etime,cmd | grep '[p]et-detect\|[p]etting'")
out["health"]=sh("robotctl health 2>&1 | head -8")
print(json.dumps(out,ensure_ascii=False))
