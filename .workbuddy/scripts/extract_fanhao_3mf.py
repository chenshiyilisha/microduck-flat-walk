#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Extract reliable STL parts + metal manifest from the fanhao HD-1910 Bambu Studio
3MF project (.upstream/microduck-replica-cad/打印/microduck-飞特版-BambuStudio2026-10-20.3mf).

Outputs:
  out/print-package/HD-1910-fanhao/
    <color-group>/<base_name>.stl      (33 printable parts, deduped by geometry)
    manifest.json                       (full provenance + face counts + quantities)

AUTHORITATIVE SOURCE FOR MATERIAL: BOM/装配BOM-机械行者Robo-2026-10-23（同上游,
晚于 3MF 工程）。BOM 将 33 个打印件全部标 PLA,其中 4 件"建议铝合金"(颈部 / 躯干底座 /
上腿加固板 / 轴承滚轮)——这 4 件保留 suggested_metal 标记,其余一律 PLA 可打印。
3MF 工程里 20 个件以 STEP 形式存在(作者尚未导出 STL),但几何已三角化嵌入,本脚本一律
抽为可打印 STL,不再按"STEP=金属·不打印"误标(那是上一版的错)。

Color grouping follows the user-approved 5-group philosophy (white / orange /
black / light-gray / TPU) from the BoBo package, applied to fanhao's canonical
HD-1910 part set.
"""
import os, sys, json, struct, hashlib, zipfile
import xml.etree.ElementTree as ET

ROOT = "E:/WorkBuddy/2026-10-23-08-26-15"
SRC_3MF = os.path.join(ROOT, ".upstream/microduck-replica-cad/打印/microduck-飞特版-BambuStudio2026-10-20.3mf")
OUTDIR = os.path.join(ROOT, "out/print-package/HD-1910-fanhao")

NS_P = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"

def ln(tag):
    return tag.split('}')[-1] if '}' in tag else tag

# ---- color group assignment (base_name stem -> group) ----
# base_name stems come from model_settings.config source_file (strip extension)
COLOR_MAP = {
    # WHITE — exterior shell / body (user-approved main color)
    "bottom_head_shell_头部下壳": "白色-躯体部分",
    "right_shell_右壳": "白色-躯体部分",
    "hip_l_髋部左": "白色-躯体部分",
    "trunk_base_躯干底座": "白色-躯体部分",
    # ORANGE — exterior accents (feet / eyes / mouth / wheels)
    "noenoeil_眼睛": "橙色-橙色部分",
    "jaw_下巴": "橙色-橙色部分",  # 硬下巴骨架（刚性·叼物品执行件·PLA/PETG）
    "foot_left_左脚": "橙色-橙色部分",
    "foot_right_右脚": "橙色-橙色部分",
    "roller_blade_滚轮叶片": "橙色-橙色部分",
    # BLACK — functional hardware mounts + ankle joints
    "banana_pcb_locker_香蕉形PCB锁扣": "黑色-黑色部分",
    "motor_support_电机支架": "黑色-黑色部分",
    "ankle_l_v1_脚踝左V1": "黑色-黑色部分",
    "ankle_r_v1_脚踝右V1": "黑色-黑色部分",
    # LIGHT GRAY — hidden internal, non-decorative (neck mechanism + power support)
    "neck_pitch_颈部俯仰": "浅灰-支撑部分",
    "neck_颈部": "浅灰-支撑部分",
    "power_support_电源支架": "浅灰-支撑部分",
    # TPU — flexible contact parts (soles + soft chin + soft mouth top)
    "sole_left_左脚底": "TPU",
    "sole_right_右脚底": "TPU",
    "jaw_soft_软下巴": "TPU",
    "soft_mouth_top_软嘴顶部": "TPU",  # 软上嘴（柔性包边·TPU）
    # ---- formerly mislabeled "metal" in 3MF(STEP) but BOM=PLA: assign color groups ----
    # WHITE — body structure / head + leg shells
    "top_head_shell_头部上壳-FT": "白色-躯体部分",
    "left_shell_左壳-FT": "白色-躯体部分",
    "leg_腿部-FT": "白色-躯体部分",
    "left_upper_leg_左上腿-FT": "白色-躯体部分",
    "right_upper_leg_右上腿-FT": "白色-躯体部分",
    # ORANGE — face + wheels/rollers (matches roller_blade / feet accents)
    "face_part_面部零件": "橙色-橙色部分",
    "合体轮胎": "橙色-橙色部分",
    "bearing_roll_轴承滚轮-FT": "橙色-橙色部分",
    # BLACK — joint hardware (final ankles mirror the V1 black ankles)
    "ankle_left_脚踝左": "黑色-黑色部分",
    "ankle_right脚踝右": "黑色-黑色部分",
    # LIGHT GRAY — hidden internal mechanism / reinforcement
    "99-yaw_roll_motion_偏航横滚运动-F": "浅灰-支撑部分",
    "yaw2roll_偏航转横滚-FT": "浅灰-支撑部分",
    "01-upper_leg_rigidity_plate_上腿加固板-FT": "浅灰-支撑部分",
}

# 建议铝合金（可选金属升级）——按用户硬件判断定为 5 件实例：
#   颈部 ×2（左右）+ 腿部 ×2（左右）+ 腹部地下(=trunk_base 躯干底座) ×1
# （BOM 文本另标 上腿加固板/轴承滚轮 为建议铝合金，但与本判断不一致，以用户为准不纳入）
SUGGESTED_METAL = {
    "neck_颈部",            # 颈部 ×2（左右）
    "leg_腿部-FT",          # 腿部 ×2（左右）
    "trunk_base_躯干底座",   # 腹部地下 ×1
}

GROUP_HEX = {
    "白色-躯体部分": "#F5F5F5",
    "橙色-橙色部分": "#F5A623",
    "黑色-黑色部分": "#1A1A1A",
    "浅灰-支撑部分": "#C8C8C8",
    "TPU": None,  # flexible, TPU 本色/半透
}

def base_stem(source_file):
    n = source_file
    for ext in (".stl", ".STEP", ".stp", ".step"):
        if n.lower().endswith(ext):
            n = n[: -len(ext)]
            break
    return n

def parse_config(z):
    data = z.read("Metadata/model_settings.config").decode("utf-8", "replace")
    root = ET.fromstring(data)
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
    return objs

def parse_model(z):
    data = z.read("3D/3dmodel.model").decode("utf-8", "replace")
    root = ET.fromstring(data)
    # map config object id -> geometry path (component p:path)
    geo_path = {}
    build_count = {}
    for el in root.iter():
        if ln(el.tag) == "object":
            oid = el.attrib.get("id")
            path = None
            has_mesh = False
            for c in el.iter():
                if ln(c.tag) == "component":
                    p = c.attrib.get("{%s}path" % NS_P) or c.attrib.get("path")
                    if p:
                        path = p.lstrip("/")
                if ln(c.tag) == "mesh":
                    has_mesh = True
            if path is None and has_mesh:
                path = "3D/3dmodel.model"  # mesh inline
            geo_path[oid] = path
    for el in root.iter():
        if ln(el.tag) == "item":
            oid = el.attrib.get("objectid")
            build_count[oid] = build_count.get(oid, 0) + 1
    return geo_path, build_count

def extract_mesh(z, path, seen, acc):
    if path in seen:
        return
    seen.add(path)
    if path not in z.namelist():
        return
    data = z.read(path).decode("utf-8", "replace")
    g = ET.fromstring(data)
    for mesh in g.iter():
        if ln(mesh.tag) == "mesh":
            verts = []
            tris = []
            for v in mesh.iter():
                if ln(v.tag) == "vertex":
                    verts.append((float(v.attrib["x"]), float(v.attrib["y"]), float(v.attrib["z"])))
                elif ln(v.tag) == "triangle":
                    tris.append((int(v.attrib["v1"]), int(v.attrib["v2"]), int(v.attrib["v3"])))
            if verts:
                acc["verts"].append(verts)
                acc["tris"].append(tris)
    for c in g.iter():
        if ln(c.tag) == "component":
            p = c.attrib.get("{%s}path" % NS_P) or c.attrib.get("path")
            if p:
                extract_mesh(z, p.lstrip("/"), seen, acc)

def merge_mesh(acc):
    verts = []
    tris = []
    offset = 0
    for vlist, tlist in zip(acc["verts"], acc["tris"]):
        verts.extend(vlist)
        for t in tlist:
            tris.append((t[0] + offset, t[1] + offset, t[2] + offset))
        offset += len(vlist)
    return verts, tris

def geom_hash(verts, tris):
    h = hashlib.sha256()
    for v in verts[:min(len(verts), 5000)]:
        h.update(struct.pack("<3f", *v))
    h.update(b"|")
    for t in tris[:min(len(tris), 5000)]:
        h.update(struct.pack("<3i", *t))
    return h.hexdigest()[:16]

def bbox(verts):
    xs = [v[0] for v in verts]; ys = [v[1] for v in verts]; zs = [v[2] for v in verts]
    return [max(xs)-min(xs), max(ys)-min(ys), max(zs)-min(zs)]

def write_binary_stl(path, verts, tris):
    with open(path, "wb") as f:
        f.write(b"\0" * 80)
        f.write(struct.pack("<I", len(tris)))
        for (a, b, c) in tris:
            va = verts[a]; vb = verts[b]; vc = verts[c]
            # face normal (not required by most slicers, compute)
            nx = ny = nz = 0.0
            f.write(struct.pack("<3f", nx, ny, nz))
            f.write(struct.pack("<3f", *va))
            f.write(struct.pack("<3f", *vb))
            f.write(struct.pack("<3f", *vc))
            f.write(struct.pack("<H", 0))

def main():
    z = zipfile.ZipFile(SRC_3MF)
    config_objs = parse_config(z)
    geo_path, build_count = parse_model(z)

    # group config objects by (stem, geom_hash)
    groups = {}  # key -> dict(stem, group, is_metal, faces, bbox, qty, ids)
    for o in config_objs:
        cid = o["id"]; sf = o["source_file"]; name = o["name"]
        stem = base_stem(sf)
        is_metal = False  # BOM: all 33 printable PLA; metal is only optional upgrade
        path = geo_path.get(cid)
        if path is None:
            print("WARN no geo path for id", cid, sf)
            continue
        seen = set(); acc = {"verts": [], "tris": []}
        extract_mesh(z, path, seen, acc)
        verts, tris = merge_mesh(acc)
        if not verts:
            print("WARN empty mesh for id", cid, sf)
            continue
        gh = geom_hash(verts, tris)
        bb = bbox(verts)
        key = (stem, gh)
        if key not in groups:
            groups[key] = {
                "stem": stem, "is_metal": is_metal, "faces": len(tris),
                "bbox": [round(x, 3) for x in bb], "ids": [], "verts": verts, "tris": tris,
            }
        groups[key]["ids"].append(cid)
        groups[key]["qty"] = groups[key].get("qty", 0) + build_count.get(cid, 1)

    # determine color group for each; validate all parts mapped
    unmapped = [g["stem"] for g in groups.values() if g["stem"] not in COLOR_MAP]
    if unmapped:
        print("ERROR unmapped STL stems:", unmapped)
        sys.exit(1)

    os.makedirs(OUTDIR, exist_ok=True)
    # remove legacy "金属件-不打印" dir (no longer used)
    legacy = os.path.join(OUTDIR, "金属件-不打印")
    if os.path.isdir(legacy):
        import shutil
        shutil.rmtree(legacy)
        print("removed legacy 金属件-不打印/")
    manifest = {"source": os.path.relpath(SRC_3MF, ROOT), "parts": [], "groups": {}}

    for g in groups.values():
        stem = g["stem"]
        grp = COLOR_MAP[stem]
        suggested_metal = stem in SUGGESTED_METAL
        d = os.path.join(OUTDIR, grp)
        os.makedirs(d, exist_ok=True)
        fname = stem + ".stl"
        # dedupe filename collisions (same stem, diff geom)
        fpath = os.path.join(d, fname)
        suffix = 2
        while os.path.exists(fpath):
            fpath = os.path.join(d, "%s_%d.stl" % (stem, suffix))
            suffix += 1
        write_binary_stl(fpath, g["verts"], g["tris"])
        rel = os.path.relpath(fpath, OUTDIR).replace("\\", "/")
        entry = {
            "stem": stem, "file": rel, "is_metal": False,
            "suggested_metal": suggested_metal,
            "group": grp, "faces": g["faces"], "bbox_mm": g["bbox"],
            "quantity": g["qty"], "config_ids": g["ids"],
        }
        manifest["parts"].append(entry)
        manifest["groups"].setdefault(grp, []).append(rel)

    # summary
    n_stl = len(manifest["parts"])
    n_sug_stems = sum(1 for p in manifest["parts"] if p["suggested_metal"])
    n_sug_inst = sum(p["quantity"] for p in manifest["parts"] if p["suggested_metal"])
    print("Extracted %d printable STL groups (all PLA; %d stems / %d instances 建议铝合金)" % (n_stl, n_sug_stems, n_sug_inst))
    for grp, files in manifest["groups"].items():
        print("  %s: %d files" % (grp, len(files)))
    with open(os.path.join(OUTDIR, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print("Wrote manifest.json")

if __name__ == "__main__":
    main()
