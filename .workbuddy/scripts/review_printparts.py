#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
五维审查基线提取 + 比对
权威源：
  A) 3MF 工程 (.upstream/.../microduck-飞特版-BambuStudio2026-10-20.3mf) -> 几何/数量/STEP-vs-STL
  B) BOM  xlsx (.upstream/.../BOM/装配BOM-机械行者Robo-2026-10-23-带采购链接.xlsx) -> 材料/数量/型号备注
  C) PDF  (.upstream/.../安装说明书/microduck装配安装说明书.pdf) -> 结构(15组件)
比对对象：
  M) out/print-package/HD-1910-fanhao/manifest.json 的 parts 数组（33 件）
输出：baseline.json + 控制台摘要
"""
import os, sys, json, struct, hashlib, zipfile
import xml.etree.ElementTree as ET

ROOT = "E:/WorkBuddy/2026-10-23-08-26-15"
SRC_3MF = os.path.join(ROOT, ".upstream/microduck-replica-cad/打印/microduck-飞特版-BambuStudio2026-10-20.3mf")
SRC_BOM = os.path.join(ROOT, ".upstream/microduck-replica-cad/BOM/装配BOM-机械行者Robo-2026-10-23-带采购链接.xlsx")
SRC_PDF = os.path.join(ROOT, ".upstream/microduck-replica-cad/安装说明书/microduck装配安装说明书.pdf")
MANIFEST = os.path.join(ROOT, "out/print-package/HD-1910-fanhao/manifest.json")
OUT = os.path.join(ROOT, ".workbuddy/scripts/review_baseline.json")

NS_P = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"

def ln(tag):
    return tag.split('}')[-1] if '}' in tag else tag

def base_stem(source_file):
    n = source_file
    for ext in (".stl", ".STEP", ".stp", ".step"):
        if n.lower().endswith(ext):
            n = n[: -len(ext)]
            break
    return n

# ---------- A) 3MF ----------
def parse_3mf():
    z = zipfile.ZipFile(SRC_3MF)
    # config objects
    cfg = z.read("Metadata/model_settings.config").decode("utf-8", "replace")
    root = ET.fromstring(cfg)
    objs = []
    for el in root.iter():
        if ln(el.tag) != "object":
            continue
        attrs = {ln(k): v for k, v in el.attrib.items()}
        name = src = None
        for m in el.iter():
            if ln(m.tag) == "metadata":
                k = m.attrib.get("key"); v = m.attrib.get("value")
                if k == "name": name = v
                elif k == "source_file": src = v
        objs.append({"id": attrs.get("id"), "name": name, "source_file": src})

    data = z.read("3D/3dmodel.model").decode("utf-8", "replace")
    groot = ET.fromstring(data)
    geo_path = {}
    build_count = {}
    for el in groot.iter():
        if ln(el.tag) == "object":
            oid = el.attrib.get("id"); path = None; has_mesh = False
            for c in el.iter():
                if ln(c.tag) == "component":
                    p = c.attrib.get("{%s}path" % NS_P) or c.attrib.get("path")
                    if p: path = p.lstrip("/")
                if ln(c.tag) == "mesh": has_mesh = True
            if path is None and has_mesh: path = "3D/3dmodel.model"
            geo_path[oid] = path
    for el in groot.iter():
        if ln(el.tag) == "item":
            oid = el.attrib.get("objectid")
            build_count[oid] = build_count.get(oid, 0) + 1

    def extract_mesh(path, seen, acc):
        if path in seen: return
        seen.add(path)
        if path not in z.namelist(): return
        data = z.read(path).decode("utf-8", "replace")
        g = ET.fromstring(data)
        for mesh in g.iter():
            if ln(mesh.tag) == "mesh":
                verts=[]; tris=[]
                for v in mesh.iter():
                    if ln(v.tag)=="vertex": verts.append((float(v.attrib["x"]),float(v.attrib["y"]),float(v.attrib["z"])))
                    elif ln(v.tag)=="triangle": tris.append((int(v.attrib["v1"]),int(v.attrib["v2"]),int(v.attrib["v3"])))
                if verts:
                    acc["verts"].append(verts); acc["tris"].append(tris)
        for c in g.iter():
            if ln(c.tag)=="component":
                p=c.attrib.get("{%s}path"%NS_P) or c.attrib.get("path")
                if p: extract_mesh(p.lstrip("/"), seen, acc)

    groups = {}
    for o in objs:
        cid=o["id"]; sf=o["source_file"]; stem=base_stem(sf) if sf else (o["name"] or cid)
        path=geo_path.get(cid)
        if path is None:
            print("WARN no geo", cid, sf); continue
        seen=set(); acc={"verts":[],"tris":[]}
        extract_mesh(path, seen, acc)
        verts=[]; tris=[]
        off=0
        for vl,tl in zip(acc["verts"],acc["tris"]):
            verts.extend(vl)
            for t in tl: tris.append((t[0]+off,t[1]+off,t[2]+off))
            off+=len(vl)
        if not verts:
            print("WARN empty", cid, sf); continue
        h=hashlib.sha256()
        for v in verts[:5000]: h.update(struct.pack("<3f",*v))
        h.update(b"|")
        for t in tris[:5000]: h.update(struct.pack("<3i",*t))
        gh=h.hexdigest()[:16]
        in_build = build_count.get(cid,0)
        key=(stem,gh)
        if key not in groups:
            groups[key]={"stem":stem,"source_file":sf,"is_step":bool(sf and sf.lower().endswith((".step",".stp"))),
                         "ids":[],"in_build":0,"faces":len(tris)}
        groups[key]["ids"].append(cid)
        groups[key]["in_build"]+=in_build
    # summary per stem
    stem_summary={}
    for g in groups.values():
        s=g["stem"]
        if s not in stem_summary:
            stem_summary[s]={"qty":0,"ids":[],"is_step":g["is_step"],"faces":g["faces"],"n_objs":0}
        stem_summary[s]["qty"]+=g["in_build"]
        stem_summary[s]["ids"].extend(g["ids"])
        stem_summary[s]["n_objs"]+=1
        if g["is_step"]: stem_summary[s]["is_step"]=True
    return stem_summary, groups, build_count, len(objs)

# ---------- B) BOM ----------
def parse_bom():
    import openpyxl
    wb = openpyxl.load_workbook(SRC_BOM, data_only=True)
    info = {}
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        info[ws.title] = rows[:60]
    return info, wb.sheetnames

# ---------- C) PDF ----------
def parse_pdf():
    try:
        from pypdf import PdfReader
    except Exception:
        try:
            from PyPDF2 import PdfReader
        except Exception:
            return None
    try:
        r = PdfReader(SRC_PDF)
        txt = []
        for p in r.pages[:10]:
            txt.append(p.extract_text() or "")
        return "\n".join(txt)
    except Exception as e:
        return "PDF_ERR:"+str(e)

def main():
    stem_summary, groups, build_count, n_objs = parse_3mf()
    bom_info, bom_sheets = parse_bom()
    pdf_txt = parse_pdf()
    manifest = json.load(open(MANIFEST, encoding="utf-8"))

    baseline = {
        "src_3mf": SRC_3MF,
        "src_bom": SRC_BOM,
        "n_config_objects": n_objs,
        "n_build_items": sum(build_count.values()),
        "n_distinct_stems_3mf": len(stem_summary),
        "stems_3mf": stem_summary,
        "bom_sheets": bom_sheets,
        "bom_preview": bom_info,
        "pdf_text": pdf_txt,
        "manifest_parts": manifest["parts"],
        "manifest_groups": manifest["groups"],
    }
    with open(OUT,"w",encoding="utf-8") as f:
        json.dump(baseline, f, ensure_ascii=False, indent=2)

    print("=== 3MF 基线 ===")
    print("config objects:", n_objs, "| build items:", sum(build_count.values()), "| distinct stems:", len(stem_summary))
    print("--- 3MF stems (stem | qty | #objs | STEP?) ---")
    for s,g in sorted(stem_summary.items()):
        print(f"  {s} | qty={g['qty']} | objs={g['n_objs']} | STEP={g['is_step']} | ids={g['ids']}")

    print("\n=== BOM 工作表 ===", bom_sheets)
    for sh, rows in bom_info.items():
        print(f"\n--- sheet: {sh} (前 30 行) ---")
        for i,r in enumerate(rows[:30]):
            print(f"  r{i}: {r}")
    print("\n=== PDF 文本(前 2000 字) ===")
    if pdf_txt:
        print(pdf_txt[:2000])
    print("\nWROTE", OUT)

if __name__ == "__main__":
    main()
