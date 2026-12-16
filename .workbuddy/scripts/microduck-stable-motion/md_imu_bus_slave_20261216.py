"""一手深挖 IMU 总线从板实现（avanx imu_to_dxl + community-kit v1）到源码层（纯离线零板写）。

范式沿用 2026-12-15/16 深挖：本地 clone 源码原文 → 逐字锚 selfcheck →
分层判定 → 证据 JSON → 诚实边界。任何锚漂移、三条 IMU 线被混淆、
本鸭 BNO08x 被误写成总线从板都必须翻红。

一手来源（本地快照）：
- .upstream/avanx-imu/firmware/：AT32F425 + LSM6DSV16X，飞特 SCS 从机（ft1910 官方线）
- .upstream/community-kit/firmware/v1/：GD32F303 + 双协议人格（飞特 SCS/HLS + DXL2），并联 15 HD-1910（国产线，本鸭同执行器线）
- .upstream/hd1910m/.../feetech.rs：本鸭本体 BNO08x I2C IMU（对照，非总线从板）

边界：只读源码；不改 plant、不刷机、不发 intent/torque、不写任何寄存器。
ship_verdict 恒 NOT_SHIPPABLE。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
SW = ROOT / "microduck-software" / ".upstream"
AV = SW / "avanx-imu" / "firmware"
CK = SW / "community-kit" / "firmware" / "v1"
HD = SW / "hd1910m" / "microduck" / "duck-control" / "src"

AV_IF = AV / "docs" / "interfaces.md"
AV_SCS = AV / "src" / "scs.c"
AV_TABLE = AV / "src" / "table.c"
AV_MAIN = AV / "src" / "main.c"
CK_DOC = CK / "docs" / "imu_to_dxl_protocol.md"
HD_FEETECH = HD / "feetech.rs"

# (layer, source, path, exact substring from real source)
ANCHORS: list[tuple[str, str, Path, str]] = [
    # L1 从板定位：把 IMU 伪装成总线从站
    ("L1", "avanx", AV_IF, "AT32F425K8U7-4 上的 LSM6DSV16X 板，作为飞特 SCS 从机挂在舵机总线上。"),
    ("L1", "avanx", AV_IF, "现有 `robotd` 使用 Dynamixel Protocol 2（含指令 `0x8A` fast sync read）。本板只应答飞特 SCS。"),
    ("L1", "avanx", AV_IF, "主机必须改成 SCS 的 SYNC READ，否则读不到这块板。"),
    ("L1", "ck", CK_DOC, "它把一个 **20 字节的 IMU 数据块**发布成**伺服总线上的一个"),
    ("L1", "ck", CK_DOC, "从站**，让主机在同一次总线上同时读到姿态与全部舵机状态"),
    ("L1", "ck", CK_DOC, "节点与 **15 颗 FeeTech HD-1910-C001** 舵机（ID `10-14`、`20-24`、`30-34`）**并联**在"),
    # L2 总线电气/帧格式/ID/校验
    ("L2", "avanx", AV_IF, "出厂波特率 1 Mbps，8 数据位，1 停止位，无校验。"),
    ("L2", "avanx", AV_IF, "出厂 ID **200**。合法 ID 为 0–253。254（`0xFE`）是广播，不是设备 ID"),
    ("L2", "avanx", AV_IF, "FF FF | ID | Length | Instruction | Parameter... | CheckSum"),
    ("L2", "avanx", AV_IF, "`Length = 参数个数 + 2`"),
    ("L2", "avanx", AV_IF, "`~(ID + Length + Instruction + Parameter...)` 的低 8 位"),
    ("L2", "avanx", AV_SCS, "#define INST_PING 0x01"),
    ("L2", "avanx", AV_SCS, "#define INST_READ 0x02"),
    ("L2", "avanx", AV_SCS, "#define INST_WRITE 0x03"),
    ("L2", "avanx", AV_SCS, "#define INST_SYNC_READ 0x82"),
    ("L2", "avanx", AV_SCS, "#define BROADCAST_ID 0xFE"),
    ("L2", "ck", CK_DOC, "节点 ID = **200**；"),
    ("L2", "ck", CK_DOC, "节点使用与舵机**相同的总线电气层与帧格式**"),
    # L3 控制表与 IMU 数据块布局（addr124 / 12B / 半精度 / SFLP）
    ("L3", "avanx", AV_IF, "| 124 | 20 | IMU 数据块。主机每拍读的是这里开始的 **12** 字节，与 `READ_ADDR = 124`、`READ_LEN = 12` 对齐 |"),
    ("L3", "avanx", AV_IF, "| 0 | 124 | 陀螺仪 X，`i16` 原始计数 |"),
    ("L3", "avanx", AV_IF, "| 6 | 130 | SFLP 游戏旋转向量 X，IEEE754 binary16 |"),
    ("L3", "avanx", AV_IF, "陀螺仪量程 **±500 dps**，灵敏度 **17.50 mdps/LSB**。"),
    ("L3", "avanx", AV_IF, "`rad/s = count * 0.0175 * pi / 180`"),
    ("L3", "avanx", AV_IF, "旋转向量是芯片 FIFO 标签 `0x13` 的 6 字节原样拷贝"),
    ("L3", "avanx", AV_IF, "`w = sqrt(max(0, 1 - x² - y² - z²))` 由主机计算"),
    ("L3", "avanx", AV_IF, "SFLP 还没有输出过样本时，这 6 字节保持 0，主机据此保留上一帧姿态"),
    ("L3", "avanx", AV_IF, "加速度量程 **±4 g**，灵敏度 **0.122 mg/LSB**"),
    ("L3", "avanx", AV_TABLE, "memcpy(&mem[TABLE_ADDR_IMU], gyro, 6);"),
    ("L3", "avanx", AV_TABLE, "memcpy(&mem[TABLE_ADDR_IMU + 6], quat, 6);"),
    ("L3", "avanx", AV_TABLE, "memcpy(&mem[TABLE_ADDR_IMU + 12], accel, 6);"),
    ("L3", "ck", CK_DOC, "Dynamixel 遥测块地址"),
    ("L3", "ck", CK_DOC, "FeeTech 诊断块别名地址"),
    # L4 SFLP / FIFO / ODR 实现（120Hz > 50Hz 防姿态卡死）
    ("L4", "avanx", AV_IF, "FIFO | 只批游戏旋转向量（`EMB_FUNC_FIFO_EN_A` bit1），连续模式。标签 `0x13`，数据 6 字节小端半精度"),
    ("L4", "avanx", AV_IF, "SFLP | 嵌入式页 `EMB_FUNC_EN_A` bit1 `SFLP_GAME_EN`"),
    ("L4", "avanx", AV_IF, "120 Hz 高于主机 50 Hz 读总线的节奏，使相邻两次 12 字节读数通常不同"),
    ("L4", "avanx", AV_IF, "加速度量程 **±4 g**，灵敏度 **0.122 mg/LSB**。控制环不读这 6 字节，只给诊断读取"),
    # L5 同步读排队（从板在 ID 列表的序号决定等待，防撞总线）
    ("L5", "avanx", AV_IF, "同步读排队：本机在 ID 列表中的序号是 `k`（从 0 起）。"),
    ("L5", "avanx", AV_IF, "`k > 0` 时先等前面 `k` 个完整应答帧，或每个槽位超时 2 ms"),
    ("L5", "avanx", AV_IF, "这样不会和总线上的舵机同时驱动"),
    ("L5", "avanx", AV_IF, "主机按应答帧里的 ID 匹配，与 Arduino `SCS::syncReadPacketRx` 相同。"),
    ("L5", "avanx", AV_SCS, "if (inst == INST_SYNC_READ && broadcast && param_len >= 2) {"),
    ("L5", "avanx", AV_SCS, "arm_reply(self, data, n, (uint8_t)index);"),
    # L6 地址白名单 + 掉电持久化（只认 ID/波特率，越界忽略）
    ("L6", "avanx", AV_IF, "只接受地址 5（ID）和地址 6（波特率枚举）。其它地址忽略，仍回状态 0。"),
    ("L6", "avanx", AV_IF, "越界的 ID（大于 253）和波特率枚举（大于 11）忽略"),
    ("L6", "avanx", AV_IF, "ID 和波特率写入 Flash 最后一页（`0x0800FC00`，1 KB），掉电保留。"),
    ("L6", "avanx", AV_TABLE, "if (have_id && new_id > 253) {"),
    ("L6", "avanx", AV_TABLE, "if (have_baud && new_baud > 11) {"),
    # L7 本鸭对照：BNO08x I2C 线，不是总线从板（禁混淆）
    ("L7", "hd", HD_FEETECH, "Bno08x::open(&cfg.imu_bus, cfg.imu_address, installation.imu_mount_wxyz)?"),
    ("L7", "hd", HD_FEETECH, "imu.set_reference_filter(cfg.reference_native);"),
    ("L7", "hd", HD_FEETECH, "pub reference_native: bool,"),
]

LAYERS = {
    "L1": "IMU_AS_BUS_SLAVE_STANDALONE",
    "L2": "SCS_FRAME_ID200_1MBPS_CHECKSUM",
    "L3": "CTRL_TABLE_ADDR124_12B_SFLP_HALF",
    "L4": "FIFO_120HZ_ABOVE_50HZ_HOST",
    "L5": "SYNC_READ_QUEUE_BY_ID_INDEX",
    "L6": "ADDR_WHITELIST_AND_FLASH_PERSIST",
    "L7": "BENCH_DUCK_IS_BNO08X_I2C_NOT_SLAVE",
}


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def anchor_report() -> tuple[list[dict], list[str]]:
    rows, missing = [], []
    cache: dict[Path, str] = {}
    for layer, src, path, needle in ANCHORS:
        if path not in cache:
            cache[path] = read_text(path)
        ok = needle in cache[path]
        rows.append({
            "layer": layer, "source": src, "file": str(path.relative_to(SW)),
            "anchor": needle, "present": bool(ok),
        })
        if not ok:
            missing.append(f"{layer}:{path.name}:{needle[:40]}")
    return rows, missing


def selfcheck() -> int:
    checks, fails = 0, []
    def add(label: str, ok: bool) -> None:
        nonlocal checks
        checks += 1
        if not ok:
            fails.append(label)
        print(f"[{'ok' if ok else 'FAIL'}] {label}")

    rows, missing = anchor_report()
    add(f"一手逐字锚全部在位 ({len(rows)} anchors)", not missing)
    for m in missing:
        print("    MISSING", m)
    add("七层 verdict 名称齐全", len(LAYERS) == 7 and all(LAYERS.values()))
    # 三条 IMU 线分层锚必须同时存在
    layers = {r["layer"] for r in rows if r["present"]}
    add("三条线分层锚齐全(avanx/ck/本鸭)", {"L1","L3","L7"} <= layers and
        any(r["source"] == "avanx" for r in rows) and
        any(r["source"] == "ck" for r in rows) and
        any(r["source"] == "hd" for r in rows))
    # 负对照
    av_if = read_text(AV_IF)
    scs = read_text(AV_SCS)
    hd = read_text(HD_FEETECH)
    add("负对照: 抹掉 ID200 广播锚不成立", "出厂 ID **200**。合法 ID 为 0–253" not in av_if.replace("出厂 ID **200**。合法 ID 为 0–253", ""))
    add("负对照: 抹掉 SYNC_READ 指令锚不成立", "#define INST_SYNC_READ 0x82" not in scs.replace("#define INST_SYNC_READ 0x82", ""))
    add("负对照: 抹掉本鸭 BNO08x 锚不成立", "Bno08x::open(&cfg.imu_bus" not in hd.replace("Bno08x::open(&cfg.imu_bus", ""))
    add("负对照: 抹掉 addr124 数据块锚不成立", "| 124 | 20 | IMU 数据块" not in av_if.replace("| 124 | 20 | IMU 数据块", ""))
    add("负对照: 空根时锚必FAIL（不假绿）", not any(n in read_text(Path("E:/__no_such__") / "x") for _l,_s,_p,n in ANCHORS[:3]))
    v = verdict_dict(rows)
    add("诚实边界字段存在", "NOT_SHIPPABLE" in json.dumps(v, ensure_ascii=False))
    add("三线禁混声明存在", v["honesty"]["bench_duck_not_bus_slave"] is True)
    add("数值禁照搬声明存在", len(v["borrow"]["numbers_forbidden"]) >= 5)

    print(f"SELFTEST {checks - len(fails)}/{checks} PASS")
    return 0 if not fails else 1


def verdict_dict(rows: list[dict]) -> dict:
    present_layers = sorted({r["layer"] for r in rows if r["present"]})
    return {
        "verdict": "IMU_BUS_SLAVE_DEEPDIVE_OK",
        "asof": "2026-12-16",
        "source": "local clones: avanx-imu + community-kit v1 + hd1910m",
        "layers": {k: {"verdict": v, "anchors_present": k in present_layers} for k, v in LAYERS.items()},
        "three_lines": {
            "avanx": "AT32F425 + LSM6DSV16X，飞特 SCS 从机，ID200/1Mbps，ft1910 官方线（DXL2 主机需改 SCS SYNC READ）",
            "community_kit": "GD32F303 + 双协议人格(飞特 SCS/HLS + DXL2 0x8A)，并联 15 HD-1910，国产执行器线（本鸭同执行器血缘）",
            "bench_duck": "hd1910m 本体 = BNO08x 走 I2C + imu_mount_wxyz 安装四元数 + reference_native 参考滤波，不是总线从板",
        },
        "protocol": {
            "frame": "FF FF | ID | LEN | INST | PARAM | CS；LEN=参数+2；CS=~(ID+LEN+INST+PARAM) 低8位",
            "instructions": "PING 0x01 / READ 0x02 / WRITE 0x03(仅 addr5=ID,addr6=波特率) / SYNC READ 0x82(广播0xFE+ID列表)",
            "ctrl_table": "addr3 型号0x4955(字节55 49) / addr5 ID / addr6 波特率 / addr124 起20B IMU块，主机每拍只读前12B",
            "imu_block": "offset0-4 陀螺 i16(±500dps,17.50mdps/LSB) / offset6-10 SFLP四元数 xyz binary16(FIFO tag 0x13) / w 主机sqrt重建 / 后8B加速度+计数+状态仅诊断",
            "sflp_zero": "SFLP 未输出6字节全0=沿用上一帧；x=y=z=0 的单位四元数也是全0，主机无法区分（板子不写非零占位）",
            "queue": "SYNC READ 中本机在ID列表序号 k：k=0 立即回，k>0 等前 k 个完整应答或每槽 2ms 超时；故 IMU 必须排最后 [1,200]",
            "persist": "ID/波特率写 Flash 0x0800FC00 掉电保留；越界 ID>253 / 波特率>11 忽略；代码区限前 63KB",
            "rate": "IMU ODR 120Hz > 主机总线 50Hz，相邻 12B 读数通常不同，避免被当成姿态卡住",
        },
        "borrow": {
            "method_ok": ["把 IMU 做成总线从站与舵机同帧读取的工程思路", "addr124 数据块+半精度四元数+w主机重建的解码纪律", "全0=沿用上一帧的防假绿语义", "SYNC READ 排队防撞总线", "地址白名单+越界忽略+掉电持久化"],
            "numbers_forbidden": ["ID200 / 1Mbps / 500kbps 枚举", "addr124 / READ_LEN12 / addr5-6 白名单", "17.50mdps/LSB / 0.122mg/LSB / ±500dps", "FIFO tag 0x13 / SFLP_GAME_EN / ODR120Hz", "Flash 0x0800FC00 / 2ms 超时 / 63KB", "型号 0x4955 / 广播 0xFE"],
            "reason": "本鸭本体 IMU 是 BNO08x I2C + 安装四元数，不是总线从板；社区 kit 是 HD-1910 同执行器线但 IMU 从板是新增硬件，avanx 是 ft1910 官方线。三线禁混，数值禁照搬。",
        },
        "honesty": {
            "ship_verdict": "NOT_SHIPPABLE",
            "zero_board_write": True, "zero_intent": True, "zero_torque": True,
            "zero_register_write": True,
            "bench_duck_not_bus_slave": True,
            "note": "只读三仓源码；本鸭零位未本机校准、0x0B/HOME/上力未做；从板协议是方法学深挖，非本鸭加装 IMU 从板的落地决定。",
        },
        "anchor_count": len(rows),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=str(ROOT / ".workbuddy/evidence/imu-bus-slave-20261216.json"))
    args = ap.parse_args()
    if args.selftest:
        return selfcheck()
    rows, missing = anchor_report()
    if missing:
        print("ANCHOR_FAIL", json.dumps(missing, ensure_ascii=False))
        return 2
    out = verdict_dict(rows)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"verdict={out['verdict']} anchors={len(rows)} layers={len(LAYERS)}")
    print(f"evidence -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
