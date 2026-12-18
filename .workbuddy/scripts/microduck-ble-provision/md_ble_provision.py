"""本机 BLE 配网客户端 —— Noise_NNpsk0 + GATT，对齐 App 侧 BleTransport.kt。

一手来源（2026-12-18 查证）：
  - Wire.kt: BLE_SERVICE_UUID=6f5d2a10-3b47-4c8e-9a1f-2d7e8c4b6019 / RPC=...a11 / API_VERSION=40
  - NoiseBleFrameCodec.kt: 帧 JSON {"_microduck_noise":1,"type":"init|reply|data","data":b64}
  - BleChunkCodec.kt: 出站 FLOOR_MTU=20 分块、换行计帧界；入站 96KiB 重组、换行切多帧
  - BleTransport.kt: read RPC_UUID(首字节=API_VERSION)→写CCCD 2902订阅→Noise INIT→收REPLY→DATA帧
  - AndroidBleGattLink.kt: write type=DEFAULT(with response)、CCCD=0x2902
  - btd/src/route.rs: net.status/net.scan 只读, net.connect{ssid,psk?} 写走configd
  - RobotSession.kt: 握手后 hello{api_version:40} → system.authenticate{pin}(BLE必过) → net.*

安全铁律：
  1. 默认模式 = --handshake-only：只做扫描→连接→Noise握手→(可选)只读RPC，绝不写任何配置。
  2. 写 net.connect 必须显式 --connect-wifi --ssid ... --psk ...，且是物理外的配置写，需用户拍板。
  3. PSK 从配对二维码运行时解出（不落地）；WiFi psk 只从 argv 传入，绝不写日志/证据。
  4. 口令不进证据 JSON；证据只记 verdict/时间/读到的状态/IP/哈希前缀。
"""
import argparse
import asyncio
import base64
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from md_noise_nnpsk0 import NoiseNnPsk0

SERVICE_UUID = "6f5d2a10-3b47-4c8e-9a1f-2d7e8c4b6019"
RPC_UUID = "6f5d2a11-3b47-4c8e-9a1f-2d7e8c4b6019"
CCCD_UUID = "00002902-0000-1000-8000-00805f9b34fb"
BOARD_NAME = "duck-6a07"
FLOOR_MTU = 20
NOISE_FIELD = "_microduck_noise"
API_VERSION = 40

PAIR_QR = os.path.normpath(os.path.join(
    HERE, "..", "..", "evidence", "ble-pairing", "microduck_pairing_qr_duck-6a07.png"))


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def noise_encode(ftype: str, payload: bytes) -> bytes:
    line = json.dumps({NOISE_FIELD: 1, "type": ftype,
                       "data": base64.b64encode(payload).decode()},
                      separators=(",", ":")) + "\n"
    return line.encode()


def noise_decode(line: str):
    obj = json.loads(line)
    assert len(obj) == 3 and obj.get(NOISE_FIELD) == 1, "ENVELOPE_INVALID"
    t = obj["type"]
    assert t in ("init", "reply", "data"), "TYPE_INVALID"
    return t, base64.b64decode(obj["data"])


def chunk_bytes(data: bytes, size: int = FLOOR_MTU):
    return [data[i:i + size] for i in range(0, len(data), size)]


class Reassembler:
    """按 \n 切帧，96KiB 上限（对齐 for_replies）。"""
    MAX = 96 * 1024

    def __init__(self):
        self.buf = bytearray()

    def push(self, chunk: bytes):
        self.buf.extend(chunk)
        if len(self.buf) > self.MAX:
            self.buf.clear()
            raise ValueError("LINE_TOO_LONG")
        lines = []
        while True:
            idx = self.buf.find(b"\n")
            if idx < 0:
                break
            raw = bytes(self.buf[:idx])
            del self.buf[:idx + 1]
            if raw.endswith(b"\r"):
                raw = raw[:-1]
            if raw:
                lines.append(raw.decode("utf-8"))
        return lines


def decode_qr_psk(path: str):
    """运行时解二维码取 PSK；只返回 (psk_bytes, sha256前缀, name)，不打印 PSK/serial。"""
    from PIL import Image
    import zxingcpp
    res = zxingcpp.read_barcode(Image.open(path))
    if res is None:
        raise ValueError("QR_DECODE_FAIL")
    m = re.match(r"^microduck://pair/v1\?serial=([^&]+)&name=([^&]+)&psk=([0-9a-fA-F]{64})$", res.text)
    if not m:
        raise ValueError("QR_FORMAT_INVALID")
    serial, name, psk_hex = m.groups()
    psk = bytes.fromhex(psk_hex)
    return psk, hashlib.sha256(psk).hexdigest()[:16], name


class BleClient:
    def __init__(self, psk: bytes, timeout: float = 12.0):
        self.psk = psk
        self.timeout = timeout
        self.noise = None
        self.dev = None
        self.client = None
        self.rx = Reassembler()
        self.next_id = 1
        self.pending = {}  # id -> dict(result/error)
        self.notifications = []
        self.api_version = None

    async def connect(self):
        from bleak import BleakClient, BleakScanner
        print(f"[{utcnow()}] 扫描 BLE 找 {BOARD_NAME} ...", flush=True)
        dev = await BleakScanner.find_device_by_name(BOARD_NAME, timeout=self.timeout)
        if dev is None:
            raise RuntimeError("BOARD_NOT_FOUND")
        self.dev = dev
        print(f"[{utcnow()}] 命中 {dev.name} @ {dev.address} (RSSI 由扫描给定)", flush=True)
        self.client = BleakClient(dev, timeout=self.timeout)
        await self.client.connect()
        # read RPC_UUID 首字节 = API_VERSION（促成配对 + 拿版本）
        v = await self.client.read_gatt_char(RPC_UUID)
        self.api_version = v[0] if v else None
        print(f"[{utcnow()}] RPC_UUID read len={len(v)} api_version={self.api_version}", flush=True)
        # 写 CCCD 订阅通知
        await self.client.start_notify(RPC_UUID, self._on_notify)
        return self.api_version

    def _on_notify(self, sender, data: bytearray):
        if getattr(self, "debug", False):
            print(f"    [NOTIFY {len(data)}B] {bytes(data)[:60].hex()}", flush=True)
        try:
            for line in self.rx.push(bytes(data)):
                self._on_line(line)
        except Exception as e:
            self.notifications.append({"error": str(e)})

    def _on_line(self, line: str):
        try:
            t, payload = noise_decode(line)
        except Exception as e:
            self.notifications.append({"bad_frame": str(e), "raw": line[:120]})
            if getattr(self, "debug", False):
                print(f"    [BAD_FRAME] {e}: {line[:120]}", flush=True)
            return
        if getattr(self, "debug", False):
            print(f"    [FRAME type={t} payload={len(payload)}B]", flush=True)
        if t == "reply":
            self.noise.finish(payload)
            self.handshake_done = True
        elif t == "data":
            pt = self.noise.decrypt(payload).decode("utf-8")
            if getattr(self, "debug", False):
                print(f"    [DATA PLAINTEXT] {pt[:200]}", flush=True)
            try:
                obj = json.loads(pt)
            except Exception:
                self.notifications.append({"bad_json": pt[:120]})
                return
            rid = obj.get("id")
            if rid is not None and rid in self.pending:
                self.pending[rid] = obj
            elif getattr(self, "debug", False):
                print(f"    [UNMATCHED id={rid} pending={list(self.pending.keys())}]", flush=True)

    async def handshake(self):
        self.noise = NoiseNnPsk0(self.psk)
        self.handshake_done = False
        first = self.noise.start()
        frame = noise_encode("init", first)
        print(f"[{utcnow()}] 写 Noise INIT ({len(first)}B payload, {len(frame)}B frame, {len(chunk_bytes(frame))} chunks)", flush=True)
        for ch in chunk_bytes(frame):
            await self.client.write_gatt_char(RPC_UUID, ch, response=True)
        # 等 REPLY
        deadline = time.monotonic() + self.timeout
        while not self.handshake_done and time.monotonic() < deadline:
            await asyncio.sleep(0.1)
        if not self.handshake_done:
            raise RuntimeError("NOISE_HANDSHAKE_TIMEOUT")
        print(f"[{utcnow()}] Noise 握手完成（READY 前，未发 authenticate/net.connect）", flush=True)

    async def rpc(self, method: str, params: dict = None, with_id: bool = True):
        obj = {"jsonrpc": "2.0", "method": method}
        rid = None
        if with_id:
            rid = self.next_id
            self.next_id += 1
            obj["id"] = rid
        if params:
            obj["params"] = params
        # Kotlin BleTransport.request(): plaintext = line.removeSuffix("\n").removeSuffix("\r")
        # —— Noise DATA 帧里的明文是单行 JSON，不带换行（换行是 BLE chunk 层的帧界，不是 Noise 明文的一部分）
        line = json.dumps(obj, separators=(",", ":"))
        frame = noise_encode("data", self.noise.encrypt(line.encode()))
        if with_id:
            self.pending[rid] = None
        for ch in chunk_bytes(frame):
            await self.client.write_gatt_char(RPC_UUID, ch, response=True)
        if not with_id:
            return None
        deadline = time.monotonic() + self.timeout
        while self.pending.get(rid) is None and time.monotonic() < deadline:
            await asyncio.sleep(0.1)
        res = self.pending.pop(rid, None)
        if res is None:
            raise RuntimeError(f"RPC_TIMEOUT:{method}")
        return res

    async def disconnect(self):
        if self.client and self.client.is_connected:
            await self.client.disconnect()


def selftest():
    checks = []

    def add(n, c):
        checks.append((n, bool(c)))

    # 帧编解码 roundtrip
    payload = bytes(range(48))
    enc = noise_encode("data", payload)
    t, dec = noise_decode(enc.decode().rstrip("\n"))
    add("frame_roundtrip", t == "data" and dec == payload)
    # 帧字段数错必拒
    try:
        noise_decode('{"_microduck_noise":1,"type":"data"}')
        add("frame_bad_envelope_reject", False)
    except Exception:
        add("frame_bad_envelope_reject", True)
    # 类型非法必拒
    try:
        noise_decode('{"_microduck_noise":1,"type":"bogus","data":""}')
        add("frame_bad_type_reject", False)
    except Exception:
        add("frame_bad_type_reject", True)
    # 分块 ≤20B 且无丢失
    data = ("x" * 55).encode()
    chs = chunk_bytes(data)
    add("chunk_size_le_20", max(len(c) for c in chs) <= 20)
    add("chunk_no_loss", b"".join(chs) == data)
    # 重组器按 \n 切多帧 + CRLF 容忍
    r = Reassembler()
    got = []
    got += r.push(b"line1\nline2\r\npart")
    got += r.push(b"ial\n")
    add("reassembler_multiframe", got == ["line1", "line2", "partial"])
    # 超长必拒（负对照）
    r2 = Reassembler()
    try:
        r2.push(b"a" * (Reassembler.MAX + 1) + b"\n")
        add("reassembler_overflow_reject", False)
    except Exception:
        add("reassembler_overflow_reject", True)
    # 二维码结构（只读，不打印 PSK）
    try:
        psk, fp, name = decode_qr_psk(PAIR_QR)
        add("qr_psk_32B", len(psk) == 32)
        add("qr_name_matches", name == BOARD_NAME)
    except Exception as e:
        print("  QR check error:", e)
        add("qr_psk_32B", False)
        add("qr_name_matches", False)

    passed = sum(1 for _, ok in checks if ok)
    for n, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {n}")
    print(f"SELFTEST {passed}/{len(checks)} {'PASS' if passed == len(checks) else 'FAIL'}")
    return 0 if passed == len(checks) else 1


async def run(args):
    psk, psk_fp, qr_name = decode_qr_psk(PAIR_QR)
    if qr_name != BOARD_NAME:
        raise RuntimeError(f"PAIR_NAME_MISMATCH:{qr_name}")
    print(f"[{utcnow()}] PSK 载入(sha256前缀={psk_fp})，name={qr_name}（PSK 值不打印/不落盘）", flush=True)

    client = BleClient(psk, timeout=args.timeout)
    client.debug = args.debug
    result = {
        "verdict": "UNKNOWN",
        "started_at_utc": utcnow(),
        "psk_sha256_prefix": psk_fp,
        "board_name": BOARD_NAME,
        "mode": "handshake-only" if not args.connect_wifi else "connect-wifi",
        "zero_board_physical": True,
        "ship_verdict": "NOT_SHIPPABLE",
    }
    try:
        api = await client.connect()
        result["api_version"] = api
        await client.handshake()
        result["noise_handshake"] = "OK"
        result["handshake_ready_no_auth"] = True

        # ★ 一手: btd link.rs:47 "first write is always system.authenticate";
        #   session.rs:42 "Nothing but hello and system.authenticate is served until the client proves the PIN."
        #   ⇒ 握手后第一帧必须先 authenticate（PIN 证明），之后 hello/net.* 才会被应答。
        authenticated = False
        if args.pin:
            au = await client.rpc("system.authenticate", {"pin": args.pin})
            result["auth_raw"] = au.get("result") if "result" in au else au.get("error")
            if au.get("error") or not (au.get("result") or {}).get("authenticated"):
                result["verdict"] = "AUTH_FAILED"
                result["attempts_remaining"] = (au.get("result") or {}).get("attempts_remaining")
            else:
                authenticated = True

        if authenticated and args.probe_rpc:
            h = await client.rpc("hello", {"api_version": API_VERSION})
            result["hello"] = h.get("result") if "result" in h else h.get("error")
            if args.status:
                st = await client.rpc("net.status", {})
                result["net_status"] = st.get("result") if "result" in st else st.get("error")
            if args.scan:
                sc = await client.rpc("net.scan", {})
                result["net_scan"] = sc.get("result") if "result" in sc else sc.get("error")

        if authenticated and args.connect_wifi:
            # ★ 写配置：需显式 ssid（+可选 psk），用户已拍板
            if not args.ssid:
                raise RuntimeError("CONNECT_WIFI_NEEDS_SSID")
            params = {"ssid": args.ssid}
            if args.wifi_psk:
                params["psk"] = args.wifi_psk
            conn = await client.rpc("net.connect", params)
            result["connect_result"] = conn.get("result") or conn.get("error")
            outcome = (result["connect_result"] or {}).get("outcome")
            result["verdict"] = "WIFI_CONNECT_OK" if outcome == "connected" else "WIFI_CONNECT_FAILED"
        elif not args.connect_wifi and not args.probe_rpc:
            result["verdict"] = "HANDSHAKE_OK_NOT_AUTH_NOT_CONFIGURED"
        elif args.pin and not authenticated:
            pass  # verdict 已设为 AUTH_FAILED
        elif not args.pin:
            result["verdict"] = "HANDSHAKE_OK_PIN_REQUIRED"

        if client.notifications:
            result["notices"] = client.notifications[:5]
    except Exception as e:
        result["verdict"] = "ERROR"
        result["error"] = str(e)
    finally:
        await client.disconnect()
        result["finished_at_utc"] = utcnow()

    print("\n=== RESULT ===")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
            f.write("\n")
    return 0 if result["verdict"] in ("HANDSHAKE_OK_NOT_AUTH_NOT_CONFIGURED", "WIFI_CONNECT_OK") else 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--handshake-only", action="store_true", help="默认：只握手，不认证不写配置")
    ap.add_argument("--probe-rpc", action="store_true", help="握手后发只读 hello (+ --status/--scan)")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--connect-wifi", action="store_true", help="★写配置，需同时给 --pin/--ssid")
    ap.add_argument("--pin", default=None, help="BLE 配对 PIN（不落盘）")
    ap.add_argument("--ssid", default=None)
    ap.add_argument("--wifi-psk", default=None, help="WiFi 密码（不落盘，不进证据）")
    ap.add_argument("--timeout", type=float, default=12.0)
    ap.add_argument("--debug", action="store_true", help="打印BLE通知/帧/明文(仅诊断；可能含读到的数据，不落证据)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    if args.selftest:
        raise SystemExit(selftest())
    raise SystemExit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
