#!/usr/bin/env python3
"""只读采集当前姿态 15 关节 raw（pos/offset/lock/torque）——不改任何寄存器、不上力、不 HOME。

设计铁律：
  - 只调用 md_rezero_0x0b.snapshot()/query()，二者均为只读查询（reg56/31/55/40）。
  - 负对照 ID99 不应答；若应答则数据标为可疑。
  - 本脚本必须在 robotd 已停、串口空闲时运行（由外层编排保证）。
  - 输出单行 JSON 到 stdout，便于外层解析落盘。

板上用法（robotd stopped）：
  python3 /tmp/md_collect_current_raw.py > /tmp/md-current-raw.json
"""
import sys
import json
import time

sys.path.insert(0, '/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, snapshot, IDS

out = {
    "collected_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "port": "/dev/ttyS2",
    "ids": list(IDS),
    "basis": "observed_readonly",
    "note": "read-only reg56/31/55/40 snapshot; no EEPROM write, no torque, no HOME",
    "snapshot": None,
    "negative_control_id99": None,
}

t = Tty('/dev/ttyS2')
try:
    out["snapshot"] = snapshot(t)
    q99 = query(t, 99, 56, 2)
    out["negative_control_id99"] = q99.hex() if q99 else None
finally:
    t.close()

print("MD_RAW_BEGIN")
print(json.dumps(out, ensure_ascii=False, sort_keys=True))
print("MD_RAW_END")
