import wave, os, glob, subprocess, json
D="/mnt/e/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/kws-positive-control-20261213/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
BIN="/mnt/e/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/kws-worker-src/target/release/md-kws-worker"
KW=D+"/test_wavs/keywords.txt"
def run(wav):
    p=subprocess.run([BIN,"--model",D,"--keywords",KW,"--wav",wav,"--threads","1"],capture_output=True,text=True,timeout=60)
    hits=[]
    for l in p.stdout.splitlines():
        if "KWS_HIT" in l:
            try: hits.append(json.loads(l)["keyword"])
            except: pass
    return hits
out={"baseline":{},"per_1s_stream":{}}
for name in ["zh_3.wav","zh_5.wav"]:
    out["baseline"][name]=run(D+"/test_wavs/"+name)
    seg_hits=[]
    for f in sorted(glob.glob(D+"/test_wavs/cut1s/"+name[:-4]+"_seg*.wav")):
        h=run(f)
        if h: seg_hits.append({"seg":os.path.basename(f),"hits":h})
    out["per_1s_stream"][name]=seg_hits
print(json.dumps(out,ensure_ascii=False,indent=2))
