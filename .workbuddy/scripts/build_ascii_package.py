# -*- coding: utf-8 -*-
"""Build an all-ASCII-path print package (and re-pack the CN zip with spec-compliant '/' separators).

Single source of truth: HD-1910-fanhao/manifest.json
Geometry is copied byte-for-byte (md5 asserted); only filenames / docs change.
"""
import hashlib
import json
import os
import re
import shutil
import zipfile

BASE = "E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/out/print-package"
SRC = os.path.join(BASE, "HD-1910-fanhao")
DST = os.path.join(BASE, "HD-1910-fanhao-ascii")
ZIP_ASCII = os.path.join(BASE, "HD-1910-fanhao-ascii.zip")
ZIP_CN = os.path.join(BASE, "HD-1910-fanhao.zip")

# --- color group -> ASCII dir (numbered = print batch order) ---
GROUP_MAP = {
    "白色-躯体部分": ("01-pla-white", "白", "White", "#F5F5F5", "PLA/PETG"),
    "浅灰-支撑部分": ("02-pla-lightgray", "浅灰", "Light gray", "#C8C8C8", "PLA/PETG"),
    "黑色-黑色部分": ("03-pla-black", "黑", "Black", "#1A1A1A", "PLA/PETG"),
    "橙色-橙色部分": ("04-pla-orange", "橙", "Orange", "#F5A623", "PLA/PETG"),
    "TPU": ("05-tpu-flexible", "TPU 本色/半透", "Natural/translucent", "-", "TPU 85A-95A"),
}
GROUP_ORDER = ["白色-躯体部分", "浅灰-支撑部分", "黑色-黑色部分", "橙色-橙色部分", "TPU"]

# --- stem -> (ascii slug, chinese name). Only hand-maintained table. ---
MAP = {
    "motor_support_电机支架": ("motor-support", "电机支架"),
    "neck_pitch_颈部俯仰": ("neck-pitch", "颈部俯仰"),
    "neck_颈部": ("neck", "颈部"),
    "roller_blade_滚轮叶片": ("roller-blade", "滚轮叶片"),
    "sole_left_左脚底": ("sole-left", "左脚底"),
    "power_support_电源支架": ("power-support", "电源支架"),
    "01-upper_leg_rigidity_plate_上腿加固板-FT": ("upper-leg-rigidity-plate-ft", "上腿加固板"),
    "sole_right_右脚底": ("sole-right", "右脚底"),
    "ankle_left_脚踝左": ("ankle-left", "脚踝左"),
    "leg_腿部-FT": ("leg-ft", "腿部"),
    "soft_mouth_top_软嘴顶部": ("soft-mouth-top", "软嘴顶部"),
    "right_shell_右壳": ("right-shell", "右壳"),
    "face_part_面部零件": ("face-part", "面部零件"),
    "ankle_right脚踝右": ("ankle-right", "脚踝右"),
    "99-yaw_roll_motion_偏航横滚运动-F": ("yaw-roll-motion-f", "偏航横滚运动件"),
    "noenoeil_眼睛": ("noenoeil-eye", "眼睛"),
    "yaw2roll_偏航转横滚-FT": ("yaw2roll-ft", "偏航转横滚"),
    "合体轮胎": ("tire-assembled", "合体轮胎"),
    "bearing_roll_轴承滚轮-FT": ("bearing-roll-ft", "轴承滚轮"),
    "top_head_shell_头部上壳-FT": ("top-head-shell-ft", "头部上壳"),
    "trunk_base_躯干底座": ("trunk-base", "躯干底座"),
    "left_shell_左壳-FT": ("left-shell-ft", "左壳"),
    "left_upper_leg_左上腿-FT": ("left-upper-leg-ft", "左上腿"),
    "right_upper_leg_右上腿-FT": ("right-upper-leg-ft", "右上腿"),
    "hip_l_髋部左": ("hip-left", "髋部左"),
    "bottom_head_shell_头部下壳": ("bottom-head-shell", "头部下壳"),
    "foot_right_右脚": ("foot-right", "右脚"),
    "jaw_soft_软下巴": ("jaw-soft", "软下巴"),
    "foot_left_左脚": ("foot-left", "左脚"),
    "jaw_下巴": ("jaw", "下巴（硬骨架·叼物品执行件）"),
    "banana_pcb_locker_香蕉形PCB锁扣": ("banana-pcb-locker", "香蕉形 PCB 锁扣"),
    "ankle_l_v1_脚踝左V1": ("ankle-left-v1", "脚踝左 V1（备选）"),
    "ankle_r_v1_脚踝右V1": ("ankle-right-v1", "脚踝右 V1（备选）"),
}

BANNER = (
    "> ⚠️ 本包为 **ASCII 文件名版**（为兼容切片软件/打印机固件）。"
    "下文出现的中文零件文件名，请按 `filename-map.md` 对照到本包实际的 ASCII 文件名；"
    "几何、数量、分组与中文版完全一致（逐字节复制）。\n\n"
)

SRC_DOCS = {
    "配色与打印方案.md": "color-scheme.md",
    "螺丝与轴承装配位置清单.md": "assembly-screws.md",
    "装配完整性核查.md": "assembly-check.md",
    "打印部件五维审查报告.md": "parts-audit.md",
}
SRC_IMGS = {
    "打印床预览.png": "print-bed-preview.png",
    "装配完整性.png": "assembly-completeness.png",
}


def md5(p):
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def is_ascii(s):
    return all(ord(c) < 128 for c in s)


def variant_of(stem):
    if stem.endswith("-FT"):
        return "FT 飞特版变体"
    if stem.endswith("-F"):
        return "F 飞特版变体"
    if "V1" in stem:
        return "V1 备选（主线不用）"
    return "原版"


def main():
    with open(os.path.join(SRC, "manifest.json"), encoding="utf-8") as f:
        m = json.load(f)
    parts = m["parts"]

    # --- hard assertions: one authoritative source, complete + unique + ASCII ---
    stems = {p["stem"] for p in parts}
    assert set(MAP) == stems, ("MAP/stem mismatch", stems - set(MAP), set(MAP) - stems)
    assert len(parts) == 33, len(parts)
    slugs = [v[0] for v in MAP.values()]
    assert len(set(slugs)) == 33, "duplicate ascii slug"
    assert all(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", s) for s in slugs), "bad slug"
    # negative control: the slug rule must REJECT the things we are avoiding
    assert not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", "颈部")
    assert not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", "Neck")
    assert not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", "neck part")
    assert set(p["group"] for p in parts) == set(GROUP_MAP), "unmapped group"

    # --- fresh build ---
    if os.path.isdir(DST):
        shutil.rmtree(DST)
    os.makedirs(DST)
    for d, *_ in GROUP_MAP.values():
        os.makedirs(os.path.join(DST, d))

    out_parts = []
    md5_pairs = []
    for p in parts:
        slug, cn = MAP[p["stem"]]
        d, color_cn, color_en, hexv, matname = GROUP_MAP[p["group"]]
        mat = "tpu" if p["group"] == "TPU" else "pla"
        fn = "%s_q%d_%s.stl" % (slug, p["quantity"], mat)
        assert is_ascii(fn) and is_ascii(d), (d, fn)
        rel = d + "/" + fn
        s = os.path.join(SRC, p["file"].replace("/", os.sep))
        t = os.path.join(DST, d, fn)
        shutil.copy2(s, t)
        md5_pairs.append((s, t, md5(s) == md5(t)))
        out_parts.append({
            "stem_cn": p["stem"], "name_cn": cn, "slug": slug,
            "file_cn": p["file"], "file_ascii": rel,
            "dir_ascii": d, "group_cn": p["group"],
            "color_cn": color_cn, "color_en": color_en, "color_hex": hexv,
            "material": mat, "material_label": matname,
            "quantity": p["quantity"], "bbox_mm": p["bbox_mm"],
            "faces": p["faces"], "variant": variant_of(p["stem"]),
            "suggested_metal": p["suggested_metal"],
            "md5": md5(t),
        })
    assert all(ok for _, _, ok in md5_pairs), "geometry changed!"
    assert len({p["file_ascii"] for p in out_parts}) == 33, "ascii filename collision"

    # --- machine-readable bilingual manifest ---
    with open(os.path.join(DST, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({
            "package": "HD-1910-fanhao-ascii",
            "geometry_source": m["source"],
            "note": "All paths ASCII. Geometry byte-identical to HD-1910-fanhao (md5 per part).",
            "license": "CC BY-NC-SA 4.0 (Pollen Robotics / fanhao375 microduck-replica)",
            "groups": {GROUP_MAP[g][0]: {
                "color_cn": GROUP_MAP[g][1], "color_en": GROUP_MAP[g][2],
                "color_hex": GROUP_MAP[g][3], "material": GROUP_MAP[g][4],
                "files": [p["file_ascii"] for p in out_parts if p["group_cn"] == g],
            } for g in GROUP_ORDER},
            "parts": out_parts,
        }, f, ensure_ascii=False, indent=2)

    # --- docs ---
    def w(name, text):
        with open(os.path.join(DST, name), "w", encoding="utf-8") as f:
            f.write(text)

    # README
    w("README.md", """# MicroDuck HD-1910 打印包（ASCII 文件名版）

> 适用：飞特 **HD-1910-C001** 舵机版 MicroDuck ｜ 几何源：`fanhao375/microduck-replica` 飞特版 Bambu Studio 3MF
> 本包 **33 个 STL / 43 件实例**，全部按色组+材料分好目录，解压即可丢进切片软件。

## 为什么文件名和目录全是英文（有资料支持）

中文/非 ASCII 路径在 3D 打印链路里有**多个一手来源记录的兼容性问题**。按证据强度分级列出（2026-11-13 逐条 WebFetch 实访一手页核实）：

| 强度 | 来源 | 原文事实 |
|------|------|----------|
| 🟢 **直接相关** | **PrusaSlicer GitHub Issue #4695** `github.com/prusa3d/PrusaSlicer/issues/4695` | 原文「the (current) firmware is not able to handle non-ASCII characters in the filenames, resulting in a crash」；并提议导出时自动折叠成 7-bit ASCII。直接指向**导出文件名**的非 ASCII 风险。 |
| 🟡 **间接（安装路径）** | **Bambu Lab 厂商安装排障页** `wiki.bambulab.com/zh/bambu-studio/troubleshoot/install-issue` | 原文「此故障是由于 Bambu Studio 安装路径存在有中文字符导致，可将 Bambu Studio 重新安装至全英文路径中解决」。讲的是**软件安装路径**，不是模型文件路径。 |
| 🟡 **间接（STEP 零件名）** | **BambuStudio GitHub Issue #4399** `github.com/bambulab/BambuStudio/issues/4399` | 中文 STEP 零件名弹「非 UTF8 格式的字符」；维护者明确回「这只是一个提示，不会影响文件的导入流程」，仅说明 CAD 侧 GBK/UTF-8 编码探测边界。讲的是 **STEP 内零件名**，不是 STL 文件名。 |
| 🟢 **行业惯例（5 个独立来源）** | `modelist.app`、`toxigon.com`、`clt3dprinting.com`、`getsortio.com`、RH3D E3NG `rh3d.xyz/E3NG_v1_2/standard/files` | 一致要求文件名小写、连字符、无空格/特殊字符；STL 不带元数据，部件/版本/材料须编码进文件名。RH3D E3NG 用 `filename_[M_2].stl` 在 ASCII 名里编码颜色与数量。 |

> ⚠️ **诚实标注（避免把推断写成厂商硬规）**：**没有任何一份厂商文档明令「STL 文件名必须 ASCII」**。本方案是「1 条直接相关 + 2 条间接一手证据 + 5 个独立行业惯例」共同支撑的**保守推断**，用于规避已知的固件/编码边界风险，属于工程选择、不是强制要求。若你的切片软件与打印机固件确定支持 UTF-8 路径，中文名版 `HD-1910-fanhao.zip` 同样可用。
> 📌 依据文档的「✅ 一手核验」只表示**该页存在且引文属实**，不表示「该页直接证明了 STL 命名必须 ASCII」——证据强度见上表。

**本包规则**：`<部件>_q<数量>_<材料>.stl`（如 `neck_q2_pla.stl`、`sole-left_q1_tpu.stl`），
仅用 `[a-z0-9-]` 与下划线；目录名带 `01`–`05` 前缀＝推荐打印批次顺序。
**中文含义不丢**：`filename-map.md` 给出 33 件中文原名 ↔ ASCII 名全量对照，`manifest.json` 双语标注。

## 目录结构

| 目录 | 颜色 / 材料 | 文件数 | 件数 |
|------|-------------|--------|------|
| `01-pla-white/` | 白 · PLA/PETG | 9 | 11 |
| `02-pla-lightgray/` | 浅灰 · PLA/PETG | 6 | 9 |
| `03-pla-black/` | 黑 · PLA/PETG | 6 | 6 |
| `04-pla-orange/` | 橙 · PLA/PETG | 8 | 13 |
| `05-tpu-flexible/` | TPU 85A–95A | 4 | 4 |

| 文档 | 用途 |
|------|------|
| `print-checklist.md` | **直接上手**：5 批次逐件料单（材料/颜色/数量/★可选金属） |
| `filename-map.md` | 中文原名 ↔ ASCII 文件名对照（含尺寸/变体/面数） |
| `print-settings.md` | 切片参数建议（厂商一手资料 + 来源链接） |
| `color-scheme.md` | 配色方案与逐件清单（中文版原文） |
| `assembly-screws.md` | 螺丝/轴承装配位置清单 |
| `assembly-check.md` | 装配完整性核查 |
| `parts-audit.md` | 33 件五维审查报告（缺件/颜色/材料/型号/大小） |
| `manifest.json` | 机器可读双语清单（含每件 md5） |
| `print-bed-preview.png` / `assembly-completeness.png` | 摆盘预览 / 装配核对图 |

## 上手三步
1. 解压到**纯英文路径**（连解压目录也不要带中文，见上方 Bambu Lab 排障条目）。
2. 按 `print-checklist.md` 的 01→05 顺序，把整个色组文件夹拖进切片软件。
3. TPU 组换 TPU 料、按 `print-settings.md` 参数；其余 PLA/PETG。镜像件（`hip-left` / `neck` / `roller-blade`）数量标 `q2`，打 2 件、其中 1 件镜像。

## 关键提示
- 🦆 **下巴是「硬骨架 + 软包边」**：`jaw_q1_pla.stl` 是刚性骨架、叼物品靠它（必须打硬料）；`jaw-soft` / `soft-mouth-top` 只是 TPU 柔性包边，不参与夹取。
- 🔩 **★建议铝合金 5 件（实例）**：`neck`×2、`leg-ft`×2、`trunk-base`×1 —— 默认仍按 PLA 打印；升级金属以 fanhao 原 STEP 为准，属可选升级。
- 2 件 `ankle-*-v1` 是 **V1 备选**，装配主线用 `ankle-left` / `ankle-right`，不合时再打。
- 防滑垫是**外购橡胶片，不是打印件**。

## 许可与状态
- 几何许可 **CC BY-NC-SA 4.0**（Pollen Robotics → `fanhao375/microduck-replica` 适配）。个人打印允许，**禁止商业售卖**，再发布须署名并沿用同许可。
- 几何与上游 3MF **逐字节一致、零修改**（每件 md5 见 `manifest.json`）；本包只改文件名与目录组织。
- 采购 SSOT 零改动；`ship_verdict=NOT_SHIPPABLE`；打印件**未经实物上板验证**，标 `UNVERIFIED_print` / `UNVERIFIED_hardware`。
- 中文原名版另见 `HD-1910-fanhao.zip`（若你的切片软件确定支持中文路径）。
""")

    # filename-map.md
    lines = ["# 文件名对照表（中文原名 ↔ ASCII 文件名）\n",
             "> 33 件全量对照。几何逐字节一致，仅文件名不同。`q<N>` = 打印件数，`pla`/`tpu` = 材料。\n",
             "> ★ = 建议铝合金（可选升级，默认仍 PLA 打印）。\n"]
    for g in GROUP_ORDER:
        d, color_cn, color_en, hexv, matname = GROUP_MAP[g]
        sub = [p for p in out_parts if p["group_cn"] == g]
        lines.append("\n## `%s/` — %s / %s（%s，%d 文件 / %d 件）\n" %
                     (d, color_cn, color_en, matname, len(sub), sum(p["quantity"] for p in sub)))
        lines.append("| 中文名 | 原中文文件名 | ASCII 文件名 | 数量 | 尺寸 mm (x,y,z) | 型号版本 | ★ |\n")
        lines.append("|--------|--------------|--------------|------|-----------------|----------|---|\n")
        for p in sorted(sub, key=lambda x: x["file_ascii"]):
            old = os.path.basename(p["file_cn"])
            bb = "×".join("%g" % v for v in p["bbox_mm"])
            lines.append("| %s | `%s` | `%s` | %d | %s | %s | %s |\n" %
                         (p["name_cn"], old, os.path.basename(p["file_ascii"]),
                          p["quantity"], bb, p["variant"], "★" if p["suggested_metal"] else ""))
    w("filename-map.md", "".join(lines))

    # print-checklist.md
    lines = ["# 打印料单 · 直接上手\n",
             "> 按 `01`→`05` 顺序打印，每个文件夹整夹拖进切片软件。共 33 文件 / 43 件实例。\n",
             "> ★=可选铝合金升级（5 件实例）；`V1` 为备选件，主线不用；硬下巴 `jaw` 必须打硬料。\n"]
    for g in GROUP_ORDER:
        d, color_cn, color_en, hexv, matname = GROUP_MAP[g]
        sub = [p for p in out_parts if p["group_cn"] == g]
        lines.append("\n## 批次 %s — `%s/`（%s，%s，%d 文件 / %d 件）\n" %
                     (d.split("-")[0], d, color_cn, matname, len(sub), sum(p["quantity"] for p in sub)))
        lines.append("| ASCII 文件名 | 中文名 | 数量 | 备注 |\n|---|---|---|---|\n")
        for p in sorted(sub, key=lambda x: x["file_ascii"]):
            note = []
            if p["suggested_metal"]:
                note.append("★建议铝合金")
            if "V1" in p["variant"]:
                note.append("V1 备选·主线不用")
            if p["slug"] == "jaw":
                note.append("硬骨架·叼物品执行件·勿用软料")
            if p["quantity"] > 1 and not p["suggested_metal"]:
                note.append("含镜像件，1 件需镜像")
            lines.append("| `%s` | %s | %d | %s |\n" %
                         (os.path.basename(p["file_ascii"]), p["name_cn"], p["quantity"],
                          "；".join(note) if note else "—"))
    lines.append("\n## 打印顺序建议\n1. **01 白 + 02 浅灰**：壳体与内构，先验证装配骨架。\n"
                 "2. **03 黑**：功能结构件。\n3. **04 橙**：外观件压轴，避免划伤。\n"
                 "4. **05 TPU**：单独换料打印（脚底/软下巴/软嘴顶）。\n\n"
                 "参数见 `print-settings.md`；完整中文名对照见 `filename-map.md`。\n")
    w("print-checklist.md", "".join(lines))

    # print-settings.md (vendor-sourced, records the correction)
    w("print-settings.md", """# 切片参数建议（附一手资料来源）

> 通用**起点**，非本项目实测（无整机期，标 `UNVERIFIED_print`）。换品牌/喷嘴/板材后，以耗材标称 + 温度塔/流量校准为准。
> 优先用切片软件自带的厂商预设（PrusaSlicer 200+ 随附调优 profile / Bambu Studio 随附耗材预设），下表用于核对与微调。

## A. 结构件 / 外观件（01–04 组，PLA 或 PETG）

| 参数 | 推荐值 | 依据 |
|------|--------|------|
| 喷嘴温度 | **PLA 210–220℃**（首层 215℃）；PETG 230–250℃ | Prusa 知识库 PLA 页 / Prusa 材料表 |
| 热床 | **PLA 50–60℃**；PETG 70–90℃ | Prusa 材料表 |
| 层高 | 0.2 mm（细节件 0.16；范围 0.16–0.24） | 通用 + 第三方预设汇总 |
| 壁厚/外壁 | ≥ 2.4 mm（3 层） | 壳体强度 |
| 填充 | ≥ 20%；受力件（电机支架/髋/脚踝）30% | 功能性件 |
| 支撑 | 树状支撑（tree / organic） | 减少表面痕迹 |
| 附着 | 大平面件加 Brim；光滑/缎面 PEI | Prusa PLA 页建议 |

> 大壳体（bottom-head-shell / right-shell / hip-left / jaw）建议单独摆盘、适当降速，避免翘边。

## B. TPU 柔性件（05 组：脚底 / 软下巴 / 软嘴顶）

| 参数 | 推荐值 | 依据 |
|------|--------|------|
| 硬度 | TPU **85A–95A** | 厂商 TDS / 社区口径 |
| 喷嘴温度 | **220–240℃** | Bambu TPU 95A TDS、95A HF 官网；Prusa TPU 220–240℃ |
| 热床 | **30–45℃**（Prusa 口径 50–60℃） | Bambu：光滑/纹理 PEI 30–45℃（TDS 30–35℃） |
| 层高 | 0.2 mm（0.2–0.24 可） | 通用 |
| 填充 | 15%–20% | 柔性件低填充 |
| 打印速度 | 普通 TPU **30–50 mm/s**；Bambu 95A / 95A HF 可 **≤80 mm/s** | Bambu Lab TDS「<80 mm/s」；第三方 30–50 |
| 冷却风扇 | **50–100%**（Bambu Lab TDS 为 100%） | Bambu TDS / HF 官网 |
| 回抽 | 0.8–1.4 mm @ 20–40 mm/s，尽量少 | Bambu TDS；过多易堵柔性料 |
| 烘干 | **70℃ / 8h**，密封 + 干燥剂 | TPU 高吸湿，Bambu Lab 强烈建议 |
| 附着 | 加 **Brim**；床面备 PVP 胶 | Bambu Lab 产品页建议，减少翘曲 |
| 进料 | 直驱；普通 95A **勿走 AMS** | 第三方预设汇总 |
| 支撑 | 尽量免支撑 | TPU 支撑难剥离 |
| 几何上限 | 最大悬垂 ~70°、桥接 20 mm | Bambu TDS |

### ⚠️ 2026-11-13 修正记录（旧值 vs 厂商一手数据）
- 旧文档写「**禁用冷却风扇全开**」——与 Bambu Lab TPU 95A 数据手册 的 **Cooling Fan 100%** 及 95A HF 页的 **50–100%** **直接冲突**，已改。
- 旧文档写「**≤30 mm/s**」——30 是第三方给普通 TPU 的保守值，Bambu Lab TDS 上限是 **<80 mm/s**；已改为分档（普通 30–50 / Bambu 95A·HF ≤80），不再把保守值当唯一上限。
- 旧文档 PLA「200–210℃」→ 按 Prusa 知识库修正为 **210–220℃**；热床补 50–60℃ 区间。

### 一手资料来源（2026-11-13 查证）
1. **Bambu Lab《TPU 95A Technical Data Sheet V2.0》**（Bambu Lab 厂商数据手册 PDF）：喷嘴 220–240℃、床 30–35℃、风扇 100%、速度 <80 mm/s、烘干 70℃/8h、回抽 0.8–1.4 mm@20–40 mm/s、悬垂 ~70°、桥接 20 mm。
2. **Bambu Lab TPU 95A HF 产品页** `bambulab.cn/zh-cn/filament/tpu-95a-hf`：喷嘴 220–240℃、床 30–45℃（光滑/纹理 PEI）、风扇 50–100%、速度 ≤80 mm/s、加 Brim、烘干 70℃/8h。
3. **Prusa 知识库 Filament Material Guide** `help.prusa3d.com/filament-material-guide`：PLA 185–235℃/床 50–60℃、Flex(TPU) 220–260℃/床 40–85℃。
4. **Prusa 知识库 PLA 页** `help.prusa3d.com/article/petg_2062`：首层 215℃、其余 210℃、床 60℃。
5. Prusa 产品材料表：PLA 210–220℃/50–60℃、PETG 230–250℃/70–90℃、TPU 220–240℃/50–60℃。
6. 第三方交叉：X3DPrints / BambuReviews 的 Bambu 预设汇总（TPU 30–50 mm/s 外壁、PLA 0.16–0.24 mm 层高、AMS 限制）。
""")

    # license notice
    w("LICENSE-NOTICE.md", """# 许可与署名声明

本包内 33 个 STL 几何源自 **Pollen Robotics / Reachy Mini 相关开源设计**经
`fanhao375/microduck-replica`（HD-1910 飞特舵机适配）整理，**许可为 CC BY-NC-SA 4.0**：

- ✅ 允许：个人使用、个人打印、修改、再发布（须署名 + 同许可 + 非商业）
- ❌ 禁止：商业售卖、商业用途
- 📌 再发布须保留本声明并注明上游来源与许可

完整条款：`https://creativecommons.org/licenses/by-nc-sa/4.0/`

本项目仅做**按色/材料分组、文件名 ASCII 化、文档整理**，未修改任何几何
（每件 md5 见 `manifest.json`，与上游 3MF 抽取结果逐字节一致）。
采购清单以项目 `docs/hardware/` SSOT 为准，本包未改动采购域。
""")

    # copy CN docs (with banner) and images
    for srcname, dstname in SRC_DOCS.items():
        with open(os.path.join(SRC, srcname), encoding="utf-8") as f:
            txt = f.read()
        w(dstname, BANNER + txt)
    for srcname, dstname in SRC_IMGS.items():
        shutil.copy2(os.path.join(SRC, srcname), os.path.join(DST, dstname))

    # --- zip helper: ZIP spec requires '/' as path separator ---
    def make_zip(src_dir, zip_path):
        entries = []
        for root, dirs, files in os.walk(src_dir):
            dirs[:] = [d for d in dirs if d != ".git"]
            for fn in files:
                if fn.startswith("_gen_") or fn == ".DS_Store":
                    continue
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, src_dir).replace(os.sep, "/")
                entries.append((full, rel))
        entries.sort(key=lambda x: x[1])
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for full, rel in entries:
                z.write(full, rel)
        return [r for _, r in entries]

    ascii_entries = make_zip(DST, ZIP_ASCII)
    cn_entries = make_zip(SRC, ZIP_CN)  # re-pack: fixes '\\' separators in the earlier CN zip

    # --- verification ---
    def verify(zip_path, expect_stl, label):
        with zipfile.ZipFile(zip_path) as z:
            assert z.testzip() is None, label + ": corrupt member"
            names = z.namelist()
            assert not any("\\" in n for n in names), label + ": backslash path (ZIP spec violation)"
            stl = [n for n in names if n.endswith(".stl")]
            assert len(stl) == expect_stl, (label, len(stl))
            return names, stl

    an, astl = verify(ZIP_ASCII, 33, "ASCII zip")
    cn, cstl = verify(ZIP_CN, 33, "CN zip")
    assert all(is_ascii(n) for n in an), "ASCII zip has non-ASCII path"
    assert all(is_ascii(n) for n in astl), "ASCII zip has non-ASCII STL path"
    per_group = {GROUP_MAP[g][0]: len([n for n in astl if n.startswith(GROUP_MAP[g][0] + "/")])
                 for g in GROUP_ORDER}
    assert per_group == {"01-pla-white": 9, "02-pla-lightgray": 6, "03-pla-black": 6,
                         "04-pla-orange": 8, "05-tpu-flexible": 4}, per_group
    assert sum(p["quantity"] for p in out_parts) == 43, "instance total"

    print("=== BUILD OK ===")
    print("geometry md5 identical : %d/%d" % (sum(ok for _, _, ok in md5_pairs), len(md5_pairs)))
    print("STL / instances        : %d / %d" % (len(out_parts), sum(p["quantity"] for p in out_parts)))
    print("per-group STL          :", per_group)
    print("ASCII zip entries      :", len(an))
    print("CN   zip entries       :", len(cn))
    print("ASCII zip size (bytes) :", os.path.getsize(ZIP_ASCII))
    print("CN    zip size (bytes) :", os.path.getsize(ZIP_CN))
    print("all ASCII paths        : True")
    print("zip path separators    : '/' (spec-compliant, both zips)")
    print("\n--- ASCII zip members ---")
    for n in an:
        print(" ", n)


if __name__ == "__main__":
    main()
