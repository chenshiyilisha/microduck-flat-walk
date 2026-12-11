#!/usr/bin/env python
"""HAT 一手工程盘点：DNP / 未连接脚 / 硬件功能缺口 / 固件默认关闭项。

只读解析官方 `pollen-robotics/elec_RPI_Robot_HAT@4478fdf` 的 KiCad 工程与
fanhao control.48 的 robotd.toml，不做任何写寄存器/刷机动作。

证据等级：
  BOARD_HARDWARE  = 官方 KiCad 工程实读（贴装/网络是设计事实，不等于用户这块板一定相同）
  FIRMWARE_SOURCE = control48 源码树实读（源码层未发现 ≠ 板上绝对没有）
  UNTIL_BOARD_CHECK = 必须上板只读 RPC 才能确认
"""
import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HAT = ROOT / ".upstream" / "hat-official-4478fdf-20261203"
FIRMWARE = (ROOT / ".upstream" / "control48-source-20261202" / "microduck-hd1910"
            / "firmware")
TOML = FIRMWARE / "deploy" / "robotd.toml"
SCH_FILES = ("main.kicad_sch", "elec_RPI_Robot_HAT.kicad_sch", "audio.kicad_sch",
             "dynamixel.kicad_sch", "sensors.kicad_sch", "power.kicad_sch",
             "pwr_supply_charge.kicad_sch")
PCB_FILE = "elec_RPI_Robot_HAT.kicad_pcb"
BOM_FILE = "ASE01187-D1_elec_RPI_Robot_HAT_BOM.csv"

# 静态守卫用拼接构造，避免注释里的字面量自匹配（本项目踩过这个坑）
EEPROM_MARK = "DNP" + "-CAT24C32HU4"


class InventoryError(RuntimeError):
    pass


def _footprints(text):
    """把 PCB 文本切成 footprint 段，返回 [(ref, value, layer, [(pad, net)])]。"""
    starts = [m.start() for m in re.finditer(r"\n\t\(footprint\s+\"", text)]
    out = []
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else len(text)
        seg = text[s:e]
        rm = re.search(r"\(property\s+\"Reference\"\s+\"([^\"]+)\"", seg)
        vm = re.search(r"\(property\s+\"Value\"\s+\"([^\"]+)\"", seg)
        lm = re.search(r"\(footprint\s+\"[^\"]+\"\s+\(layer\s+\"([^\"]+)\"", seg)
        if not rm:
            continue
        pads = []
        for p in re.split(r"(?=\n\t\t\(pad\s+)", seg):
            pm = re.match(r"\n\t\t\(pad\s+\"([^\"]+)\"", p)
            if not pm:
                continue
            nm = re.search(r"\(net\s+\d+\s+\"([^\"]*)\"", p[:900])
            pads.append((pm.group(1), nm.group(1) if nm else ""))
        out.append({"ref": rm.group(1), "value": vm.group(1) if vm else "",
                    "layer": lm.group(1) if lm else "", "pads": pads})
    return out


def parse_pcb(path):
    if not path.is_file():
        raise InventoryError("pcb_missing: %s" % path)
    text = path.read_text(encoding="utf-8", errors="ignore")
    fps = _footprints(text)
    nets = set()
    for f in fps:
        for _pad, net in f["pads"]:
            if net:
                nets.add(net)
    dnp = [f["ref"] for f in fps if f["value"].startswith("DNP-")]
    unconn = sorted({net for net in nets if net.startswith("unconnected-")})
    return {"components": len(fps), "footprints": fps, "net_names": sorted(nets),
            "dnp_refs": sorted(dnp), "unconnected_nets": unconn}


def parse_schematics(root):
    out = []
    for name in SCH_FILES:
        p = root / name
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        dnp_refs = []
        # 顶层 symbol 实例是 \n\t(symbol\n（库内定义缩进更深，不会命中）
        starts = [m.start() for m in re.finditer(r"\n\t\(symbol\s*\n", text)]
        for i, s in enumerate(starts):
            e = starts[i + 1] if i + 1 < len(starts) else min(len(text), s + 6000)
            seg = text[s:min(e, s + 6000)]
            if "(dnp yes)" not in seg:
                continue
            rm = re.search(r"\(property\s+\"Reference\"\s+\"([^\"]+)\"", seg)
            if rm:
                dnp_refs.append(rm.group(1))
        out.append({"file": name, "dnp_refs": sorted(set(dnp_refs)),
                    "labels": sorted(set(re.findall(r"\(label\s+\"([^\"]+)\"", text)))})
    return out


def parse_toml(path):
    if not path.is_file():
        return {"available": False, "switches": [], "reason": "toml_missing"}
    text = path.read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()
    switches = []
    for i, line in enumerate(lines):
        s = line.strip()
        m = re.match(r"^#?\s*([a-z][a-z0-9_]*)\s*=\s*(.+)$", s)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        if key not in ("enabled", "accept", "battery_empty_shutdown", "hz",
                       "statuses", "hold_ms", "threshold"):
            continue
        commented = s.startswith("#")
        context = ""
        for j in range(i, -1, -1):
            sm = re.match(r"^\[([a-z_]+)\]", lines[j].strip())
            if sm:
                context = sm.group(1)
                break
        switches.append({"section": context, "key": key, "value": val,
                         "commented_out": commented, "line": i + 1})
    return {"available": True, "switches": switches}


def scan_irq_consumer(fw_root=FIRMWARE):
    """在固件 Rust 源码里找 IMU 中断/GPIO22 消费者；别名不同会漏，故只作源码层证据。"""
    root = Path(fw_root)
    if not root.is_dir():
        return {"available": False, "hits": [], "reason": "firmware_tree_missing"}
    pat = re.compile(r"\b(IO_22|gpio_?22|GPIO22|imu_int|drdy)\b", re.I)
    hits = []
    for p in root.rglob("*.rs"):
        try:
            lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines, 1):
            if pat.search(line):
                hits.append({"file": str(p.relative_to(root)), "line": i,
                             "text": line.strip()[:160]})
    return {"available": True, "hits": hits,
            "patterns": ["IO_22", "gpio22", "GPIO22", "imu_int", "drdy"]}


def _pad_net(inv, ref, pad):
    for f in inv["pcb"]["footprints"]:
        if f["ref"] == ref:
            for p, n in f["pads"]:
                if p == pad:
                    return n
    return ""


def _net_refs(inv, net):
    refs = []
    for f in inv["pcb"]["footprints"]:
        for _p, n in f["pads"]:
            if n == net:
                refs.append(f["ref"])
                break
    return sorted(set(refs))


def _value(inv, ref):
    for f in inv["pcb"]["footprints"]:
        if f["ref"] == ref:
            return f["value"]
    return ""


def build_features(inv):
    """每条缺口都带一手证据；status 由实际解析结果判定，不是硬编码 PASS。"""
    pcb = inv["pcb"]
    sw = {(x["section"], x["key"]): x for x in inv["config"]["switches"]}
    dnp = set(pcb["dnp_refs"])
    feats = []

    def add(fid, status, evidence, grade="BOARD_HARDWARE"):
        feats.append({"id": fid, "status": status, "evidence": evidence,
                      "grade": grade})

    eep = EEPROM_MARK in _value(inv, "U4")
    eep_nets = (_pad_net(inv, "U4", "5"), _pad_net(inv, "U4", "6"))
    pull = all(("DNP" in _value(inv, r)) for r in ("R10", "R11"))
    add("HAT_ID_EEPROM", "NOT_POPULATED" if (eep and pull) else "CHANGED_CHECK",
        ["U4=%s" % _value(inv, "U4"), "U4.5=%s U4.6=%s" % eep_nets,
         "R10=%s R11=%s" % (_value(inv, "R10"), _value(inv, "R11"))])

    j6_pull = all(("DNP" in _value(inv, r)) for r in ("R16", "R17"))
    add("J6_I2C0_OPTION", "NOT_POPULATED" if j6_pull else "CHANGED_CHECK",
        ["R16=%s (ID_SC<->J6.4)" % _value(inv, "R16"),
         "R17=%s (ID_SD<->J6.3)" % _value(inv, "R17"),
         "default J6.3->IO_04 via R18, J6.4->IO_05 via R19"])

    swd = all(("DNP" in _value(inv, r)) for r in ("R36", "R37"))
    add("SWITCH_OFF_DETECT_PULLDOWN", "NOT_POPULATED" if swd else "CHANGED_CHECK",
        ["R36=%s J2.2=%s" % (_value(inv, "R36"), _pad_net(inv, "R36", "2")),
         "R37=%s J9.2=%s" % (_value(inv, "R37"), _pad_net(inv, "R37", "2")),
         "R22/R23 4k7 pull-up to +5V via R42 present"])

    int1 = _pad_net(inv, "U12", "4")
    int1_refs = _net_refs(inv, int1) if int1 else []
    routed = "IO_22" in " ".join(
        _pad_net(inv, r, p) for r in int1_refs for p in ("1", "2"))
    irq = inv["firmware_irq"]
    add("IMU_INT1", "ROUTED_TO_SBC" if routed else "NOT_ROUTED",
        ["U12.4=%s" % int1, "refs=%s" % int1_refs,
         "R25.1=%s" % _pad_net(inv, "R25", "1")])
    add("IMU_INT1_FIRMWARE_CONSUMER",
        "NO_CONSUMER_FOUND_IN_SOURCE" if irq["available"] and not irq["hits"]
        else ("SOURCE_HITS" if irq["hits"] else "UNVERIFIED"),
        ["searched %s" % irq.get("patterns", []),
         "hits=%d (source-level only; aliases may differ)" % len(irq["hits"])],
        "FIRMWARE_SOURCE")

    int2 = _pad_net(inv, "U12", "9")
    int2_refs = [r for r in _net_refs(inv, int2) if r != "U12"] if int2 else []
    add("IMU_INT2", "TESTPOINT_ONLY" if int2_refs == ["TP5"] and "J4" not in int2_refs
        else "CHANGED_CHECK", ["U12.9=%s" % int2, "other_refs=%s" % int2_refs])

    add("IMU_AUX_SENSOR_BUS", "NOT_ROUTED" if all(
        n.startswith("unconnected-") for n in (_pad_net(inv, "U12", "10"),
                                               _pad_net(inv, "U12", "11"))) else "CHANGED_CHECK",
        ["U12.10(OCS_Aux)=%s U12.11(SDO_Aux)=%s" % (_pad_net(inv, "U12", "10"),
                                                     _pad_net(inv, "U12", "11"))])

    hp = [p for p in ("19", "20", "22", "23", "28", "30")
          if _pad_net(inv, "U2", p).startswith("unconnected-")]
    add("CODEC_HEADPHONE_AND_LINE2", "NOT_ROUTED" if len(hp) == 6 else "CHANGED_CHECK",
        ["U2 unconnected pads=%s" % hp,
         "speaker pads U2.27/29 LEFT_LOP/RIGHT_LOP are routed"])

    add("IDEAL_DIODE_OFF_CONTROL", "NOT_ROUTED"
        if _pad_net(inv, "U10", "3").startswith("unconnected-") else "CHANGED_CHECK",
        ["U10.3(OFF)=%s" % _pad_net(inv, "U10", "3")])

    free_gpio = sorted({n.split("-Pin_")[1].split("-")[0]
                        for n in pcb["unconnected_nets"] if n.startswith("unconnected-(J4-")})
    add("SPARE_RPI_GPIO", "UNUSED" if free_gpio else "CHANGED_CHECK",
        ["J4 unconnected pins=%s" % free_gpio])

    for fid, sec, key in (
            ("DUCK_DETECTOR", "duck_detector", "enabled"),
            ("HEAD_IMU_STREAM", "head_imu", "enabled"),
            ("CHORALE", "chorale", "accept"),
            ("BATTERY_EMPTY_SHUTDOWN", "safety", "battery_empty_shutdown"),
            ("THEREMIN", "theremin", "statuses")):
        x = sw.get((sec, key))
        if x is None:
            add(fid, "KEY_NOT_FOUND", ["%s.%s absent" % (sec, key)], "FIRMWARE_SOURCE")
        else:
            is_off = x["commented_out"] or x["value"].strip("# ").lower() in ("false", "off")
            add(fid, "OFF_BY_DEFAULT" if is_off else "CONFIGURED",
                ["robotd.toml:%d [%s] %s%s = %s" % (
                    x["line"], sec, "#" if x["commented_out"] else "", key, x["value"])],
                "FIRMWARE_SOURCE")
    return feats


def inventory(hat_root=HAT, toml_path=TOML):
    pcb = parse_pcb(Path(hat_root) / PCB_FILE)
    schemas = parse_schematics(Path(hat_root))
    cfg = parse_toml(Path(toml_path))
    inv = {"provenance": {
        "hat_source": "pollen-robotics/elec_RPI_Robot_HAT@4478fdf",
        "hat_local": str(hat_root),
        "firmware_source": "fanhao control.48 local upstream tree",
        "firmware_toml": str(toml_path),
        "note": "KiCad design facts, NOT a claim about the user's physical board; "
                "firmware source findings are not board behaviour.",
    }, "pcb": pcb, "schematics": schemas, "config": cfg}
    inv["firmware_irq"] = scan_irq_consumer()
    inv["features"] = build_features(inv)
    return inv


def _selftest():
    checks = []

    def ok(name, cond):
        checks.append((name, bool(cond)))

    inv = inventory()
    pcb = inv["pcb"]
    ok("pcb_components_ge_120", pcb["components"] >= 120)
    ok("pcb_dnp_count", len(pcb["dnp_refs"]) >= 9)
    ok("all_schemas_present", len(inv["schematics"]) == len(SCH_FILES))
    ok("u4_eeprom_dnp", any("DNP" in _value(inv, "U4") for _ in [0]))
    ok("u4_on_id_bus", _pad_net(inv, "U4", "5").endswith("ID_SD")
       and _pad_net(inv, "U4", "6").endswith("ID_SC"))
    ok("j6_option_dnp", "DNP" in _value(inv, "R16") and "DNP" in _value(inv, "R17"))
    ok("switch_pulldown_dnp", "DNP" in _value(inv, "R36") and "DNP" in _value(inv, "R37"))
    ok("imu_int1_to_io22", _pad_net(inv, "R25", "1").endswith("IO_22"))
    ok("imu_int2_testpoint", [r for r in _net_refs(
        inv, _pad_net(inv, "U12", "9")) if r != "U12"] == ["TP5"])
    ok("codec_headphone_unrouted", sum(
        1 for p in ("19", "20", "22", "23", "28", "30")
        if _pad_net(inv, "U2", p).startswith("unconnected-")) == 6)
    ok("spare_gpio_count", len({n.split("-Pin_")[1].split("-")[0]
        for n in pcb["unconnected_nets"] if n.startswith("unconnected-(J4-")}) >= 10)
    fmap = {f["id"]: f["status"] for f in inv["features"]}
    ok("feature_eeprom_gap", fmap["HAT_ID_EEPROM"] == "NOT_POPULATED")
    ok("feature_int2_gap", fmap["IMU_INT2"] == "TESTPOINT_ONLY")
    ok("feature_headphone_gap", fmap["CODEC_HEADPHONE_AND_LINE2"] == "NOT_ROUTED")
    ok("feature_duck_off", fmap["DUCK_DETECTOR"] == "OFF_BY_DEFAULT")
    ok("feature_headimu_off", fmap["HEAD_IMU_STREAM"] == "OFF_BY_DEFAULT")
    ok("feature_battery_off", fmap["BATTERY_EMPTY_SHUTDOWN"] == "OFF_BY_DEFAULT")
    ok("irq_source_no_consumer", fmap["IMU_INT1_FIRMWARE_CONSUMER"]
       == "NO_CONSUMER_FOUND_IN_SOURCE")

    # 负对照 4：往临时固件树注入一个假的 GPIO22 消费者，扫描必须报命中
    tmp4 = Path(tempfile.mkdtemp(prefix="mdhatinv4-"))
    try:
        (tmp4 / "fake.rs").write_text(
            'fn irq() { let gpio22 = 1; }\n', encoding="utf-8")
        scan = scan_irq_consumer(tmp4)
        ok("negative_irq_scan_detects", len(scan["hits"]) >= 1)
    finally:
        shutil.rmtree(tmp4, ignore_errors=True)

    # 负对照 1：把 EEPROM 的 DNP 标记去掉，硬缺口判定必须改变
    tmp = Path(tempfile.mkdtemp(prefix="mdhatinv-"))
    try:
        shutil.copytree(HAT, tmp / "hat")
        shutil.copy(TOML, tmp / "robotd.toml")
        p = tmp / "hat" / PCB_FILE
        t = p.read_text(encoding="utf-8", errors="ignore")
        t2 = t.replace('(property "Value" "%s"' % EEPROM_MARK,
                       '(property "Value" "CAT24C32HU4"', 1)
        ok("mutator_eep_applied", t2 != t)
        p.write_text(t2, encoding="utf-8")
        bad = inventory(tmp / "hat", tmp / "robotd.toml")
        badmap = {f["id"]: f["status"] for f in bad["features"]}
        ok("negative_eeprom_not_blind_pass", badmap["HAT_ID_EEPROM"] != "NOT_POPULATED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 负对照 2：删一张子图，必须被检出（不是静默少算）
    tmp2 = Path(tempfile.mkdtemp(prefix="mdhatinv2-"))
    try:
        shutil.copytree(HAT, tmp2 / "hat")
        shutil.copy(TOML, tmp2 / "robotd.toml")
        (tmp2 / "hat" / "audio.kicad_sch").unlink()
        bad2 = inventory(tmp2 / "hat", tmp2 / "robotd.toml")
        ok("negative_missing_schema", len(bad2["schematics"]) == len(SCH_FILES) - 1)
    finally:
        shutil.rmtree(tmp2, ignore_errors=True)

    # 负对照 3：把注释掉的开关改成启用，判定必须翻转
    tmp3 = Path(tempfile.mkdtemp(prefix="mdhatinv3-"))
    try:
        shutil.copytree(HAT, tmp3 / "hat")
        raw = TOML.read_text(encoding="utf-8", errors="ignore")
        raw2 = raw.replace("# battery_empty_shutdown = true",
                           "battery_empty_shutdown = true", 1)
        ok("mutator_toml_applied", raw2 != raw)
        (tmp3 / "robotd.toml").write_text(raw2, encoding="utf-8")
        bad3 = inventory(tmp3 / "hat", tmp3 / "robotd.toml")
        m3 = {f["id"]: f["status"] for f in bad3["features"]}
        ok("negative_toml_switch", m3["BATTERY_EMPTY_SHUTDOWN"] != "OFF_BY_DEFAULT")
    finally:
        shutil.rmtree(tmp3, ignore_errors=True)

    for name, passed in checks:
        print(("PASS " if passed else "FAIL ") + name)
    total = len(checks)
    good = sum(1 for _n, p in checks if p)
    print("HAT_INVENTORY_SELFTEST %d/%d" % (good, total))
    return 0 if good == total else 2


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", dest="out")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return _selftest()
    inv = inventory()
    payload = json.dumps(inv, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(payload + "\n", encoding="utf-8")
        print("WROTE %s" % args.out)
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
