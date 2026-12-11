#!/usr/bin/env python
"""IMU 走 I²C 轮询：一手源码审计 + 切换前置判据（纯离线，不连板）。

一手来源：kissqy/Microduck-kissqy @ 0791fcd44f71c705dc8bb0fbcde405593b52d19b
  microduck-hd1910/firmware/robotd/src/trunk_imu_i2c.rs   （reader 线程）
  microduck-hd1910/firmware/robotd/src/trunk_imu_raw_log.rs
  microduck-hd1910/firmware/duck-control/src/trunk_imu.rs  （HostImuGate）
  microduck-hd1910/firmware/duck-control/src/lsm6dsv16x.rs （BRING_UP / FIFO）
  microduck-hd1910/firmware/deploy/robotd.toml             （配置默认值）
  docs/IMU-MODULE.md / docs/trunk-imu-i2c.zh-CN.md         （fanhao 一手实施记录）
  deploy/imu-module-install.sh / packaging/calibration-config.py
  docs/lib.rs（robotd-params）                             （配置校验）

证据等级：
  SOURCE_FIRSTHAND = 一手源码字节解析（sha256 落证据），不是板上运行时事实
  BOARD_UNVERIFIED = 板上固件版本 / [trunk_imu] 实际配置未知，必须上板只读核对
  INCONCLUSIVE_LIVE = 真机 I²C 采样与 gate 行为未对拍

本工具只读：不写寄存器、不刷机、不改任何配置。--selfcheck 内含真负对照。
"""
import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FIRMWARE = (ROOT / ".upstream" / "control48-source-20261202" / "microduck-hd1910"
            / "firmware")
READER = FIRMWARE / "robotd" / "src" / "trunk_imu_i2c.rs"
RAWLOG = FIRMWARE / "robotd" / "src" / "trunk_imu_raw_log.rs"
GATE = FIRMWARE / "duck-control" / "src" / "trunk_imu.rs"
CODEC = FIRMWARE / "duck-control" / "src" / "lsm6dsv16x.rs"
TOML = FIRMWARE / "deploy" / "robotd.toml"
INSTALLER = FIRMWARE / "deploy" / "imu-module-install.sh"
CALIB = FIRMWARE / "packaging" / "calibration-config.py"
DOCS = FIRMWARE.parent.parent / "docs"
MODULE_DOC = DOCS / "IMU-MODULE.md"
IMPL_DOC = DOCS / "trunk-imu-i2c.zh-CN.md"
PARAMS = DOCS / "lib.rs"

COMMIT = "0791fcd44f71c705dc8bb0fbcde405593b52d19b"
REPO = "kissqy/Microduck-kissqy"

# 板载事实（2026-12-04 板上实测 + KiCad + fanhao 一手规则），与源码判据分开存。
# 🔴 板上 i2c-3 实测 = 0x18(codec)/0x29(VL53L5CX)/0x6A(LSM6DSV16X WHO=0x70)，无 0x6B、
# 无 BMI088(0x19/0x68)。fanhao 规则：认出 C1(BMI088) 才收 0x6A/0x6B；没认出 C1
# 就是 D1，板载 0x6A 永远不算躯干模块候选，模块必须 0x6B。本板按此判为 D1。
# "头部 IMU" 是 fanhao 对 D1 板载 LSM 的称呼，kissqy [head_imu] 是另一颗 BMI088。
BOARD_IMU_BUS = "/dev/i2c-3"
BOARD_LSM_ADDR = 0x6A
BOARD_OTHER_I2C3 = {0x18: "aic3104 codec", 0x29: "VL53L5CX ToF"}
D1_TRUNK_MODULE_ADDR = 0x6B
BOARD_HAT_VARIANT = "D1"  # 判据：i2c-3 无 BMI088(0x19/0x68) + 有 0x6A ⇒ D1
BOARD_BMI088_ADDRS = (0x19, 0x68)  # C1 HAT 的 head IMU（本板未出现）


def hat_variant_from_i2c(acked):
    """由 i2c-3 实测 ACK 集合判 HAT 版本；判据来自 fanhao IMU-MODULE.md 自动识别规则。
    认出 C1（BMI088 两个地址都在）才算 C1；否则有 0x6A 即 D1；没有则 UNKNOWN。
    """
    s = {int(str(a), 16) if isinstance(a, str) else int(a) for a in acked}
    c1 = all(a in s for a in BOARD_BMI088_ADDRS)
    if c1:
        return "C1"
    if BOARD_LSM_ADDR in s:
        return "D1"
    return "UNKNOWN"


class AuditError(RuntimeError):
    pass


def _read(path):
    if not path.is_file():
        raise AuditError("source_missing: %s" % path)
    return path.read_text(encoding="utf-8", errors="ignore")


def _int_const(text, name):
    """从 `const NAME: Duration = Duration::from_millis(N)` 或 `= N` 取值。"""
    pat = re.compile(r"^\s*(?:pub\s+)?const\s+" + re.escape(name)
                     + r"\s*:[^=]*=\s*(?:Duration::from_(millis|secs)\((\d+)\)"
                       r"|(0x[0-9a-fA-F]+|\d+))\s*;", re.M)
    m = pat.search(text)
    if not m:
        raise AuditError("const_missing: %s" % name)
    unit = m.group(1) or ""
    raw = int(m.group(2) if m.group(2) is not None else m.group(3), 0)
    return raw * (1000 if unit == "secs" else 1)


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_sources(root=FIRMWARE):
    """四份一手源码全部按字节解析；任何一个缺失/常量改名即红。"""
    paths = {
        "reader": Path(root) / "robotd" / "src" / "trunk_imu_i2c.rs",
        "raw_log": Path(root) / "robotd" / "src" / "trunk_imu_raw_log.rs",
        "gate": Path(root) / "duck-control" / "src" / "trunk_imu.rs",
        "codec": Path(root) / "duck-control" / "src" / "lsm6dsv16x.rs",
        "toml": Path(root) / "deploy" / "robotd.toml",
    }
    texts = {k: _read(v) for k, v in paths.items()}
    reader, gate, codec, toml = (texts[k] for k in ("reader", "gate", "codec", "toml"))

    # reader 线程：轮询 / 积压 / 看门狗 / 失败阈值（ms）
    rt = {
        "lsm_poll_ms": _int_const(reader, "LSM6DSV16X_POLL"),
        "lsm_por_poll_ms": _int_const(reader, "LSM6DSV16X_POR_POLL"),
        "lsm_stall_ms": _int_const(reader, "LSM6DSV16X_STALL"),
        "lsm_words_per_step": _int_const(reader, "LSM6DSV16X_WORDS_PER_STEP"),
        "lsm_backlog_words": _int_const(reader, "LSM6DSV16X_BACKLOG_WORDS"),
        "io_failure_limit": _int_const(reader, "IO_FAILURE_LIMIT"),
        "bno_poll_ms": _int_const(reader, "BNO08X_POLL"),
        "bno_stall_ms": _int_const(reader, "BNO08X_STALL"),
    }
    # 控制线程只读 lock-free 槽：这是「不等待 I²C」的静态证据，不是运行时断言。
    reader_evidence = {
        "arcswap_slot": "ArcSwapOption<HostImuSample>" in reader,
        "latest_is_load": bool(re.search(
            r"fn latest\(&self\).*?shared\.sample\.load\(\)", reader, re.S)),
        "no_mutex_in_latest": not bool(re.search(
            r"fn latest\(&self\).*?\.lock\(\)", reader, re.S)),
    }
    # TIMING 是结构体字段，不是独立 const，单独解析。
    tm = re.search(r"const\s+TIMING\s*:\s*Timing\s*=\s*Timing\s*\{(.*?)\}", reader, re.S)
    if not tm:
        raise AuditError("TIMING_missing")
    for field, key in (("retry_min", "retry_min_ms"), ("retry_max", "retry_max_ms")):
        fm = re.search(field + r"\s*:\s*Duration::from_(millis|secs)\((\d+)\)", tm.group(1))
        if not fm:
            raise AuditError("TIMING_field_missing: %s" % field)
        rt[key] = int(fm.group(2)) * (1000 if fm.group(1) == "secs" else 1)

    # gate：与总线板同源的三条判据
    gt = {
        "max_age_ms": _int_const(gate, "HOST_IMU_MAX_AGE"),
        "settle_ms": _int_const(gate, "HOST_IMU_SETTLE"),
        "repeats": _int_const(gate, "HOST_IMU_REPEATS"),
    }
    if "Feetech IMU not ready or stale" not in gate:
        raise AuditError("gate_prefix_missing")
    if "fn check(&mut self, sample: Option<HostImuSample>" not in gate:
        raise AuditError("gate_api_changed")
    kinds = re.search(r"pub\s+const\s+ALL\s*:\s*\[Self;\s*3\]\s*=\s*\[(.*?)\]",
                      gate, re.S)
    if not kinds:
        raise AuditError("kinds_missing")
    gt["sources"] = re.findall(r"Self::(\w+)", kinds.group(1))

    # LSM 编解码：身份 / SFLP / FIFO 字长 / 配置不落 NVM
    cm = {
        "who_am_i_reg": _int_const(codec, "WHO_AM_I"),
        "chip_id": _int_const(codec, "ID"),
        "fifo_status1_reg": _int_const(codec, "FIFO_STATUS1"),
        "fifo_data_reg": _int_const(codec, "FIFO_DATA_OUT_TAG"),
        "sflp_odr_reg": _int_const(codec, "SFLP_ODR"),
        "word_len": _int_const(codec, "WORD_LEN") if re.search(
            r"const\s+WORD_LEN\s*:", codec) else None,
    }
    if "pub const BRING_UP" not in codec:
        raise AuditError("bring_up_missing")
    cm["sw_por_only"] = "0x04" in codec and "SW_POR" in codec

    # 配置：默认值必须是注释，module 源需显式 device/address
    cfg = {
        "source_default": "source = \"bus\"" in toml,
        "i2c_device_default": (re.search(r'#\s*i2c_device\s*=\s*"([^"]+)"', toml) or [None, None])[1],
        "i2c_address_default": (re.search(r'#\s*i2c_address\s*=\s*(0x[0-9a-fA-F]+)', toml) or [None, None])[1],
        "module_needs_feetech": bool(re.search(
            r"the\s+Feetech\s+backend\s+can\s+run\s+them", toml, re.S)),
        "lsm_addr_warning": "0x6B" in toml and "0x6A" in toml,
    }
    return {
        "provenance": {
            "repo": REPO, "commit": COMMIT,
            "files": {k: {"path": str(paths[k]), "sha256": _sha(paths[k])}
                      for k in paths},
        },
        "reader_ms": rt, "gate": gt, "codec": cm, "config": cfg,
        "reader_evidence": reader_evidence,
        "board": {"imu_bus": BOARD_IMU_BUS, "lsm_addr": BOARD_LSM_ADDR,
                  "d1_trunk_module_addr": D1_TRUNK_MODULE_ADDR,
                  "lsm_role": "UNVERIFIED_HEAD_OR_TRUNK",
                  "i2c3_neighbours": BOARD_OTHER_I2C3},
        "bootstrap": parse_bootstrap(root),
    }


def parse_bootstrap(root=FIRMWARE):
    """从一手实施记录 / 安装脚本 / 参数校验器提取上机前置判据。

    这一层是上一轮漏掉的：源码能切 ≠ 板上能装，也 ≠ 0x6A 就是躯干 IMU。
    任一文件缺失或关键句漂移即抛错，不让「我记得文档说过」冒充证据。
    """
    docs = Path(root).parent.parent / "docs"
    paths = {
        "module_doc": Path(docs) / "IMU-MODULE.md",
        "impl_doc": Path(docs) / "trunk-imu-i2c.zh-CN.md",
        "installer": Path(root) / "deploy" / "imu-module-install.sh",
        "calibration": Path(root) / "packaging" / "calibration-config.py",
        "params": Path(docs) / "lib.rs",
    }
    texts = {k: _read(v) for k, v in paths.items()}
    mod, impl, ins, cal, par = (texts[k] for k in
                                ("module_doc", "impl_doc", "installer", "calibration", "params"))
    want = re.search(r'^WANT_BUILD=(\S+)', ins, re.M)
    if not want:
        raise AuditError("installer_build_pin_missing")
    configs = re.search(r'^CONFIGS=\(([^)]*)\)', ins, re.M)
    if not configs:
        raise AuditError("installer_configs_missing")

    facts = {
        "installer_want_build": want.group(1),
        "installer_configs": sorted(configs.group(1).split()),
        "installer_keeps_calibration": "not the calibration" in ins,
        "installer_char_i2c": "DeviceAllow=char-i2c rw" in ins,
        "installer_waits_streaming": "streaming" in ins and "15 s" in ins,
        "d1_head_imu_warning": "0x6A 当成 D1 板载的头部 IMU" in mod,
        "d1_module_must_be_0x6b": "D1 上的 LSM6DSV16X 模块必须用 0x6B" in mod,
        "verify_two_stage": ("15°～30°" in mod and "20 秒内" in mod
                             and "直立" in mod and "前倾" in impl),
        "verify_debug_relaxes": ("只能在调试模式下做" in mod and "一启动就卸力" in mod),
        "imu_protocol_auto": ("imu_protocol" in par
                              and "imu_protocol_defaults_to_auto" in par),
        "mount_slots_separate": ("[imu_mounts.bno08x]" in impl
                                 and "[imu_mounts.lsm6dsv16x]" in impl),
        "calibration_source_gate": ("configured_source" in cal and "imu_mounts" in cal),
        "servo_param_file": "/etc/robot/feetech-ft5/servo-test-parameters.json" in mod,
        "tofd_on_i2c4_suggested": "--bus /dev/i2c-4" in mod,
    }
    return {
        "facts": facts,
        "sources": {k: {"path": str(v), "sha256": _sha(v)} for k, v in paths.items()},
    }


# 期望值全部来自上面一手源码实读；改动源码时这里必须同步更新。
EXPECT = {
    "lsm_poll_ms": 4, "lsm_por_poll_ms": 5, "lsm_stall_ms": 1000,
    "lsm_words_per_step": 32, "lsm_backlog_words": 48, "io_failure_limit": 5,
    "bno_poll_ms": 2, "bno_stall_ms": 2000, "retry_min_ms": 500, "retry_max_ms": 10000,
    "max_age_ms": 50, "settle_ms": 1000, "repeats": 3,
    "sources": ["Bus", "Bno08x", "Lsm6dsv16x"],
    "who_am_i_reg": 0x0F, "chip_id": 0x70, "fifo_status1_reg": 0x1B,
    "fifo_data_reg": 0x78, "sflp_odr_reg": 0x5E,
}
EXPECT_INSTALLER_BUILD = "1fa8438-feetech-ft6-control.43"


def judge(report, config_override=None):
    """把源码判据 + 用户配置 → 可执行的前置结论；不宣称真机 PASS。"""
    rt, gt, cm, cfg = (report[k] for k in ("reader_ms", "gate", "codec", "config"))
    drifts = []
    for k, want in EXPECT.items():
        got = gt.get(k) if k in ("max_age_ms", "settle_ms", "repeats", "sources") else rt.get(k, cm.get(k))
        if got != want:
            drifts.append({"field": k, "want": want, "got": got})

    # 配置覆盖：--source/--device/--address 用于模拟将要写进 robotd.toml 的值。
    ov = config_override or {}
    source = ov.get("source", "bus")
    device = ov.get("i2c_device", cfg["i2c_device_default"])
    address = ov.get("i2c_address", cfg["i2c_address_default"])
    addr_int = int(str(address), 16) if isinstance(address, str) else int(address)

    boot = report.get("bootstrap", {}).get("facts", {})
    boot_ok = all((boot.get("d1_head_imu_warning"), boot.get("d1_module_must_be_0x6b"),
                   boot.get("verify_two_stage"), boot.get("verify_debug_relaxes"),
                   boot.get("mount_slots_separate"), boot.get("calibration_source_gate"),
                   boot.get("imu_protocol_auto"),                    boot.get("installer_char_i2c"),
                   boot.get("installer_keeps_calibration"),
                   boot.get("installer_want_build") == EXPECT_INSTALLER_BUILD))

    checks = {}
    checks["source_firsthand"] = ((not drifts) and boot_ok
                                  and len(report["provenance"]["files"]) == 5
                                  and len(report.get("bootstrap", {}).get("sources", {})) == 5)
    checks["gate_matches_bus"] = (gt["max_age_ms"] == 50 and gt["settle_ms"] == 1000
                                  and gt["repeats"] == 3)
    re_ = report["reader_evidence"]
    checks["control_never_waits"] = (re_["arcswap_slot"] and re_["latest_is_load"]
                                     and re_["no_mutex_in_latest"])
    checks["module_off_by_default"] = cfg["source_default"]
    checks["head_imu_ambiguity_documented"] = bool(
        boot.get("d1_head_imu_warning") and boot.get("d1_module_must_be_0x6b"))
    checks["verify_needs_two_stage"] = bool(
        boot.get("verify_two_stage") and boot.get("verify_debug_relaxes"))

    dev_i2c3 = device == BOARD_IMU_BUS
    dev_i2c4 = device == "/dev/i2c-4"
    if source == "bus":
        mode, bus_risk = "BUS_IMU_ACTIVE", "N_A"
    elif source == "lsm6dsv16x":
        if addr_int == BOARD_LSM_ADDR:
            # 0x6A 禁止作躯干源。理由（2026-12-04 实测订正）：fanhao 一手安装规则里
            # D1 HAT 的板载 0x6A 永远不算躯干模块候选——无论它在机械上装在头部还是
            # 躯干；"头部 IMU"是 fanhao 对 D1 板载那颗的称呼，而 kissqy 协议的
            # [head_imu] 是另一颗 BMI088。判据（拦 0x6A/放 0x6B）不变。
            mode, bus_risk = "BLOCKED_D1_HEAD_IMU_AMBIGUITY", "SHARED_WITH_TOF" if dev_i2c3 else "UNKNOWN"
        elif addr_int == D1_TRUNK_MODULE_ADDR and (dev_i2c3 or dev_i2c4):
            mode = "ENABLED_PENDING_BOARD"
            bus_risk = "SHARED_WITH_TOF" if dev_i2c3 else "HEADER_I2C4_NEEDS_OVERLAY"
        else:
            mode, bus_risk = "I2C_TARGET_MISMATCH", "UNKNOWN"
    elif source == "bno08x":
        if addr_int in (0x4A, 0x4B) and (dev_i2c3 or dev_i2c4):
            mode = "ENABLED_PENDING_BOARD"
            bus_risk = "SHARED_WITH_TOF" if dev_i2c3 else "HEADER_I2C4_NEEDS_OVERLAY"
        else:
            mode, bus_risk = "I2C_TARGET_MISMATCH", "UNKNOWN"
    else:
        mode, bus_risk = "UNKNOWN_SOURCE", "UNKNOWN"

    verdict = ("SOURCE_DRIFT" if drifts else
               "READER_BROKEN" if not checks["control_never_waits"] else
               "BOOTSTRAP_DRIFT" if not boot_ok else
               "NOT_ENABLED" if mode == "BUS_IMU_ACTIVE" else
               "BLOCKED_CONFIG" if mode in ("I2C_TARGET_MISMATCH", "UNKNOWN_SOURCE") else
               "BLOCKED_HEAD_IMU_AMBIGUITY" if mode == "BLOCKED_D1_HEAD_IMU_AMBIGUITY" else
               "READY_FOR_BOARD_CHECK")
    return {
        "verdict": verdict,
        "mode": mode,
        "i2c_bus_risk": bus_risk,
        "drifts": drifts,
        "checks": checks,
        "effective_config": {"source": source, "i2c_device": device,
                             "i2c_address": hex(addr_int)},
        "installer": {
            "required_build": boot.get("installer_want_build"),
            "board_build_note": ("板上是 fanhao control.48（/opt/robot/fanhao/robotd），"
                                 "不满足 installer 的 control.43 硬门槛，只能借流程不能照抄命令"),
            "configs_backed_up": boot.get("installer_configs"),
            "calibration_not_rolled_back": boot.get("installer_keeps_calibration"),
        },
        "board_note": ("I²C3 上 0x6A 是 LSM6DSV16X，但一手安装文档把 D1 的它叫头部 IMU，"
                       "躯干模块在 D1 上必须是 0x6B；默认 i2c-4 @0x4B 仍须显式覆盖。"),
        "next_gate": ("上板只读核对 source/state/epoch/samples/dropped/errors + "
                      "sequence 递增 + age<=50ms + 低头两段式 verify-imu（调试模式会卸力，"
                      "需支架）；未做之前 ship_verdict 保持 NOT_SHIPPABLE。"),
    }


def _selfcheck():
    passed = 0
    failed = []

    def ok(name, cond):
        nonlocal passed
        if cond:
            passed += 1
            print("PASS %s" % name)
        else:
            failed.append(name)
            print("FAIL %s" % name)

    rep = parse_sources()
    ok("firsthand_files_present", len(rep["provenance"]["files"]) == 5)
    ok("bootstrap_files_present", len(rep["bootstrap"]["sources"]) == 5)
    ok("reader_4ms_poll", rep["reader_ms"]["lsm_poll_ms"] == 4)
    ok("backlog_48_words", rep["reader_ms"]["lsm_backlog_words"] == 48)
    ok("gate_50ms", rep["gate"]["max_age_ms"] == 50)
    ok("gate_settle_1s", rep["gate"]["settle_ms"] == 1000)
    ok("gate_repeats_3", rep["gate"]["repeats"] == 3)
    ok("chip_id_0x70", rep["codec"]["chip_id"] == 0x70)
    ok("default_source_bus", rep["config"]["source_default"])
    ok("lockfree_slot_real", judge(rep)["checks"]["control_never_waits"])
    ok("d1_head_imu_ambiguity_documented",
       judge(rep)["checks"]["head_imu_ambiguity_documented"])
    ok("verify_two_stage_documented", judge(rep)["checks"]["verify_needs_two_stage"])
    ok("installer_build_pin_recorded",
       rep["bootstrap"]["facts"]["installer_want_build"] == EXPECT_INSTALLER_BUILD)
    # C1/D1 版本判别（2026-12-04 板上 i2c-3 实测 0x18/0x29/0x6A，无 BMI088）。
    board_acked = [0x18, 0x29, BOARD_LSM_ADDR]
    ok("board_i2c_judged_d1", hat_variant_from_i2c(board_acked) == "D1")
    ok("negative_c1_bmi088_wins",
       hat_variant_from_i2c(board_acked + list(BOARD_BMI088_ADDRS)) == "C1")
    ok("negative_empty_unknown", hat_variant_from_i2c([0x18, 0x29]) == "UNKNOWN")

    j = judge(rep)
    ok("default_not_enabled", j["verdict"] == "NOT_ENABLED")
    ok("no_drift_on_real_sources", not j["drifts"])

    # 0x6A 不再判「可切」：上游把它标成 D1 头部 IMU，物理角色未定必须先拦。
    j2 = judge(rep, {"source": "lsm6dsv16x", "i2c_device": BOARD_IMU_BUS,
                     "i2c_address": "0x6A"})
    ok("d1_0x6a_blocked_as_head_imu",
       j2["verdict"] == "BLOCKED_HEAD_IMU_AMBIGUITY")
    # D1 上真正的躯干模块应为 0x6B；J5(i2c3) 与 ToF 共总线。
    j2b = judge(rep, {"source": "lsm6dsv16x", "i2c_device": BOARD_IMU_BUS,
                      "i2c_address": "0x6B"})
    ok("d1_0x6b_ready_for_board", j2b["verdict"] == "READY_FOR_BOARD_CHECK")
    ok("shared_bus_flagged", j2b["i2c_bus_risk"] == "SHARED_WITH_TOF")
    j2c = judge(rep, {"source": "bno08x", "i2c_device": "/dev/i2c-4",
                      "i2c_address": "0x4B"})
    ok("header_bno_ready_for_board", j2c["verdict"] == "READY_FOR_BOARD_CHECK")
    ok("header_overlay_flagged", j2c["i2c_bus_risk"] == "HEADER_I2C4_NEEDS_OVERLAY")

    # 负对照 1：只写 source，不改默认 device/address → 必须红。
    j3 = judge(rep, {"source": "lsm6dsv16x"})
    ok("negative_default_address_rejected", j3["verdict"] == "BLOCKED_CONFIG")
    # 负对照 2：device 对但地址还是 BNO 的 0x4B → 必须红。
    j4 = judge(rep, {"source": "lsm6dsv16x", "i2c_device": BOARD_IMU_BUS,
                     "i2c_address": "0x4B"})
    ok("negative_wrong_chip_address", j4["verdict"] == "BLOCKED_CONFIG")
    # 负对照 3：BNO 源配 LSM 地址 → 芯片不符。
    j5 = judge(rep, {"source": "bno08x", "i2c_device": BOARD_IMU_BUS,
                     "i2c_address": "0x6A"})
    ok("negative_bno_on_lsm_address", j5["verdict"] == "BLOCKED_CONFIG")

    # 负对照 4：真改源码常量 / 文档 / 安装脚本 pin（临时副本）→ 必须红。
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        root = tmp / "microduck-hd1910" / "firmware"
        docs = tmp / "docs"
        (root / "robotd" / "src").mkdir(parents=True)
        (root / "duck-control" / "src").mkdir(parents=True)
        (root / "deploy").mkdir(parents=True)
        (root / "packaging").mkdir(parents=True)
        docs.mkdir(parents=True)
        for rel in ("robotd/src/trunk_imu_i2c.rs", "robotd/src/trunk_imu_raw_log.rs",
                    "duck-control/src/trunk_imu.rs", "duck-control/src/lsm6dsv16x.rs",
                    "deploy/robotd.toml", "deploy/imu-module-install.sh",
                    "packaging/calibration-config.py"):
            shutil.copy2(FIRMWARE / rel, root / rel)
        for name in ("IMU-MODULE.md", "trunk-imu-i2c.zh-CN.md", "lib.rs"):
            shutil.copy2(DOCS / name, docs / name)

        bad = root / "duck-control" / "src" / "trunk_imu.rs"
        bad.write_text(bad.read_text(encoding="utf-8").replace(
            "Duration::from_millis(50)", "Duration::from_millis(500)", 1), encoding="utf-8")
        rep_bad = parse_sources(root)
        ok("negative_source_drift_detected", judge(rep_bad)["verdict"] == "SOURCE_DRIFT")

        # 先恢复 gate，避免上一条漂移抢先判红。
        shutil.copy2(FIRMWARE / "duck-control" / "src" / "trunk_imu.rs",
                     root / "duck-control" / "src" / "trunk_imu.rs")
        bad2 = root / "robotd" / "src" / "trunk_imu_i2c.rs"
        bad2.write_text(bad2.read_text(encoding="utf-8").replace(
            "ArcSwapOption<HostImuSample>", "Mutex<HostImuSample>", 1), encoding="utf-8")
        rep_lock = parse_sources(root)
        ok("negative_blocking_latest_detected",
           judge(rep_lock)["verdict"] == "READER_BROKEN")
        shutil.copy2(FIRMWARE / "robotd" / "src" / "trunk_imu_i2c.rs",
                     root / "robotd" / "src" / "trunk_imu_i2c.rs")

        # 文档漂移：抹掉「D1 的 0x6A 是头部 IMU」这句，判据必须变红。
        doc_bad = docs / "IMU-MODULE.md"
        doc_bad.write_text(doc_bad.read_text(encoding="utf-8").replace(
            "0x6A 当成 D1 板载的头部 IMU", "0x6A 当成普通模块", 1), encoding="utf-8")
        ok("negative_head_imu_doc_drift_detected",
           judge(parse_sources(root))["verdict"] == "BOOTSTRAP_DRIFT")
        shutil.copy2(DOCS / "IMU-MODULE.md", doc_bad)

        # 安装脚本版本门槛被改成 control.48 → 必须红（板上 control.48 不等于门槛可改）。
        ins_bad = root / "deploy" / "imu-module-install.sh"
        ins_bad.write_text(ins_bad.read_text(encoding="utf-8").replace(
            EXPECT_INSTALLER_BUILD, "replica-imu-verify-control.48", 1), encoding="utf-8")
        ok("negative_installer_pin_drift_detected",
           judge(parse_sources(root))["verdict"] == "BOOTSTRAP_DRIFT")
        shutil.copy2(FIRMWARE / "deploy" / "imu-module-install.sh", ins_bad)

        # 负对照 5：删掉一份源码 → source_missing 必须抛错，不能静默 PASS。
        (root / "duck-control" / "src" / "lsm6dsv16x.rs").unlink()
        try:
            parse_sources(root)
            ok("negative_missing_file_rejected", False)
        except AuditError:
            ok("negative_missing_file_rejected", True)

    if failed:
        print("SELFCHECK FAILED %d: %s" % (len(failed), ",".join(failed)))
        return 2
    print("SELFCHECK ALL_PASS %d/%d" % (passed, passed))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--out", help="输出 JSON 证据文件（不指定则只打印摘要）")
    ap.add_argument("--source", choices=["bus", "lsm6dsv16x", "bno08x"],
                    help="模拟将写入 [trunk_imu] source 的值")
    ap.add_argument("--i2c-device")
    ap.add_argument("--i2c-address")
    args = ap.parse_args()
    if args.selfcheck:
        return _selfcheck()
    try:
        rep = parse_sources()
        ov = {}
        if args.source:
            ov["source"] = args.source
        if args.i2c_device:
            ov["i2c_device"] = args.i2c_device
        if args.i2c_address:
            ov["i2c_address"] = args.i2c_address
        out = {"evidence_level": "SOURCE_FIRSTHAND + BOARD_UNVERIFIED",
               "analysis": rep, "verdict": judge(rep, ov)}
    except AuditError as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 3
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print("WROTE %s verdict=%s" % (args.out, out["verdict"]["verdict"]))
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
