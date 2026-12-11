#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""QR 解码封装：UYVY 灰度 + zxingcpp 解码，含真实编解码对拍。

依赖：microduck-software/.venv-mjlab（zxingcpp + numpy + PIL 已验证存在）。
一手依据：`uyvy/src/lib.rs` 说明摄像头输出 UYVY 1280x720、装歪 90°、旋转角由
`media.frame` header 的 rotate 字段携带（0/90/180/270）。UYVY 每 4 字节 = 2 像素：
[Y0 U Y1 V]，灰度直接取两个 Y（i*2 与 i*2+2）。

zxingcpp 的 read_barcode(try_rotate=True) 已能覆盖旋转二维码，故不在本层重复旋转；
但仍提供 rotate_gray() 供显式旋转/对拍验证。

设计原则：解码只返回字符串载荷，不做解析/不触发连接（解析在 md_wifi_qr_parse.py）。

用法：
  python md_wifi_qr_decode.py --selftest
  python md_wifi_qr_decode.py --decode-uyvy <bin> --width 1280 --height 720
"""
from __future__ import annotations

import argparse
import sys
import warnings

import numpy as np

try:
    import zxingcpp
except ImportError as e:  # pragma: no cover - 环境依赖
    print("zxingcpp unavailable: %s" % e, file=sys.stderr)
    raise


def uyvy_to_gray(data: bytes, width: int, height: int) -> np.ndarray:
    """UYVY → 灰度 (H,W) uint8，取 Y 分量（偶字节）。

    校验 width*height*2 == len(data)，否则抛 ValueError，防止错位解出垃圾。
    """
    if width <= 0 or height <= 0 or width % 2 != 0:
        raise ValueError("bad_geometry")
    expect = width * height * 2
    if len(data) != expect:
        raise ValueError("size_mismatch")
    arr = np.frombuffer(data, dtype=np.uint8)
    y = arr.reshape(height, width // 2, 4)[:, :, 0::2]  # (H, W/2, 2) 两个 Y
    return y.reshape(height, width)


def rotate_gray(gray: np.ndarray, rotate: int) -> np.ndarray:
    """按顺时针度数旋转灰度图（np.rot90 是逆时针，故 k = -rotate/90）。"""
    if rotate not in (0, 90, 180, 270):
        raise ValueError("bad_rotate")
    return np.rot90(gray, k=(-rotate // 90) % 4)


def decode_gray(gray: np.ndarray, *, try_rotate: bool = True) -> str | None:
    """解一张灰度图里的第一个 QR，返回载荷字符串；无 QR 返回 None。"""
    if gray.ndim != 2 or gray.dtype != np.uint8:
        raise ValueError("gray must be 2D uint8")
    if min(gray.shape) < 21:  # QR version 1 = 21x21
        return None
    result = zxingcpp.read_barcode(
        gray,
        formats=zxingcpp.BarcodeFormat.QRCode,
        try_rotate=try_rotate,
        try_downscale=True,
        try_invert=True,
    )
    if result is None or result.text is None:
        return None
    return result.text


def decode_uyvy(data: bytes, width: int, height: int, rotate: int = 0,
                *, try_rotate: bool = True) -> str | None:
    """一步到位：UYVY 原始帧 → QR 载荷。"""
    gray = uyvy_to_gray(data, width, height)
    if rotate:
        gray = rotate_gray(gray, rotate)
    return decode_gray(gray, try_rotate=try_rotate)


def encode_payload_to_gray(payload: str, *, size: int = 480,
                           ec_level: int = 2) -> np.ndarray:
    """用 zxingcpp.write_barcode 生成真实 QR 灰度图（对拍用，非解码依赖）。"""
    # write_barcode 在本机 zxingcpp 版本仍可用且能精确控制像素尺寸（对拍需要）。
    # 新 API create_barcode+write_barcode_to_image 只接受 scale 倍数，尺寸不精确；故沿用并抑制弃用告警。
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        img = zxingcpp.write_barcode(
            zxingcpp.BarcodeFormat.QRCode, payload,
            width=size, height=size, quiet_zone=4, ec_level=ec_level,
        )
    arr = np.asarray(img)
    if arr.ndim == 3:
        arr = arr[:, :, 0]
    return np.ascontiguousarray(arr, dtype=np.uint8)


def gray_to_uyvy(gray: np.ndarray) -> tuple[bytes, int, int]:
    """把灰度图包成 UYVY（U=V=128），供 decode_uyvy 端到端对拍。"""
    h, w = gray.shape
    if w % 2 != 0:
        gray = gray[:, :w - 1]
        w -= 1
    out = np.empty((h, w // 2, 4), dtype=np.uint8)
    out[:, :, 0] = gray[:, 0::2]
    out[:, :, 1] = 128
    out[:, :, 2] = gray[:, 1::2]
    out[:, :, 3] = 128
    return out.tobytes(), w, h


# ---------------------------------------------------------------- selftest
def _selftest() -> int:
    checks: list[tuple[str, bool]] = []

    def ok(name: str, cond: bool) -> None:
        checks.append((name, bool(cond)))

    payload = "WIFI:T:WPA;S:Home;P:secret123;;"
    gray = encode_payload_to_gray(payload, size=480)
    ok("encode_nonblank", int(gray.min()) == 0 and int(gray.max()) == 255)
    ok("decode_gray", decode_gray(gray) == payload)
    ok("decode_gray_no_rotate", decode_gray(gray, try_rotate=False) == payload)

    # UYVY 往返：灰度 → UYVY → 灰度 → 解码。
    # write_barcode 可能给出奇数宽（如 627），UYVY 要求偶数宽，先裁到 w-1 再逐像素比。
    gw = gray.shape[1] - (gray.shape[1] % 2)
    gray_even = gray[:, :gw]
    data, w, h = gray_to_uyvy(gray)
    back = uyvy_to_gray(data, w, h)
    ok("uyvy_gray_roundtrip", bool(np.array_equal(back, gray_even)))
    ok("decode_uyvy", decode_uyvy(data, w, h) == payload)

    # 旋转对拍：图像旋转 rotate 度，再按 rotate 参数旋回，应能解出
    for deg in (0, 90, 180, 270):
        rotated = rotate_gray(gray, deg)
        restored = rotate_gray(rotated, (360 - deg) % 360)
        ok(f"rotate_{deg}_roundtrip", decode_gray(restored) == payload)

    # zxingcpp try_rotate 应能直接解旋转图（不显式旋回）
    ok("try_rotate_covers_90", decode_gray(rotate_gray(gray, 90)) == payload)
    ok("try_rotate_covers_180", decode_gray(rotate_gray(gray, 180)) == payload)

    # 长载荷 / 特殊字符（含中文 SSID）
    for p in ("WIFI:T:nopass;S:Cafe Guest;;",
              "WIFI:T:WPA;S:小王咖啡;P:p\\;ss\\:x;;",
              "WIFI:T:WPA;S:a\\,b;P:c\\\\d;;"):
        g = encode_payload_to_gray(p, size=560)
        ok(f"payload_{p[:12]}", decode_gray(g) == p)

    # 负对照：坏图/空图不得解出东西
    ok("blank_no_decode", decode_gray(np.zeros((480, 480), dtype=np.uint8)) is None)
    ok("noise_no_decode", decode_gray(np.random.default_rng(1).integers(
        0, 256, (480, 480), dtype=np.uint8)) is None)
    ok("tiny_no_decode", decode_gray(np.zeros((10, 10), dtype=np.uint8)) is None)

    # 负对照：UYVY 尺寸不符必须抛错
    for ww, hh in ((w + 1, h), (w, h + 1)):
        try:
            uyvy_to_gray(data, ww, hh)
        except ValueError:
            ok(f"size_guard_{ww}x{hh}", True)
        else:
            ok(f"size_guard_{ww}x{hh}", False)

    # 负对照：改坏字节后解码失败（防「总能解出」假绿）
    corrupted = gray.copy()
    corrupted[40:120, 40:120] = 255  # 盖掉一个定位区
    ok("corrupted_no_decode", decode_gray(corrupted) is None)

    failed = [n for n, c in checks if not c]
    for name, cond in checks:
        print(f"{'ok  ' if cond else 'FAIL'} {name}")
    print(f"selftest: {len(checks) - len(failed)}/{len(checks)} passed")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--decode-uyvy")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--rotate", type=int, default=0)
    args = ap.parse_args()
    if args.selftest:
        return _selftest()
    if args.decode_uyvy:
        with open(args.decode_uyvy, "rb") as f:
            data = f.read()
        result = decode_uyvy(data, args.width, args.height, args.rotate)
        print(result if result is not None else "NO_QR")
        return 0 if result is not None else 1
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
