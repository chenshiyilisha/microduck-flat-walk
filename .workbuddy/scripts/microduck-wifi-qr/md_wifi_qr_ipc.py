#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""固件 IPC 客户端：media.frame 取帧 + configd 的 net.status/net.connect。

一手协议（pollen-v0.15.1@1fa8438）：
  - /run/mediad/media.sock  mode 0660 group robot,  NDJSON JSON-RPC
    hello(api_version) -> hello ; media.frame -> 一行 MediaFrameHeader JSON + 二进制 UYVY 帧
    MediaFrameHeader: width,height,format,bytes,captured_at_unix_us,rotate(0/90/180/270)
    valid_uyvy: format=="UYVY", bytes==w*h*2, w 偶数, <=16MiB  (见 duck-ipc-proto/src/lib.rs)
  - /run/configd.sock  mode 0660, --allow-user btd, NDJSON JSON-RPC
    net.status -> NetStatusResult{state,ssid,ip4,...}
    net.connect(params={ssid,psk?}) -> ConnectResult{outcome:connected|failed,...}

设计原则：
  - 只做传输与协议，不含"何时连"的策略（策略在 md_wifi_qr_state.py）；
  - 口令只在 wire 上出现，绝不进日志/异常/返回值（脱敏）；
  - fake socket 真跑验证，不靠 mock 断言假装通过。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from dataclasses import dataclass

MEDIA_SOCKET = "/run/mediad/media.sock"
CONFIG_SOCKET = "/run/configd.sock"
API_VERSION = 37  # 客户端 hello 声明值（pollen v0.15.1 lib.rs:426）。daemon 不校验 params，仅回自己的版本。
# 一手两棵树常量：pollen v0.15.1=37(lib.rs:426)、control48 kissqy=40(lib.rs:437)。
# 板上实测 mediad hello=40(revision 1fa8438-feetech-media-demand.1)。故取协商集合，不写死单一值。
SUPPORTED_API_VERSIONS = frozenset({37, 40})
MAX_FRAME_BYTES = 16 * 1024 * 1024
DEFAULT_TIMEOUT = 8.0
CONNECT_TIMEOUT = 60.0  # 一手 duckctl: net.connect 轮询 NM 最多 45s


class IpcError(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(code)
        self.code = code
        self.message = message


@dataclass
class Frame:
    width: int
    height: int
    rotate: int
    captured_at_us: int
    data: bytes


def _recv_line(f, limit: int = 8192) -> bytes:
    line = f.readline(limit + 1)
    if not line:
        raise IpcError("eof")
    if len(line) > limit or not line.endswith(b"\n"):
        raise IpcError("oversize_line")
    return line


def _rpc_line(f, w, req: dict, timeout: float) -> dict:
    w.write((json.dumps(req, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
    w.flush()
    resp = json.loads(_recv_line(f))
    if resp.get("jsonrpc") != "2.0" or resp.get("id") != req.get("id"):
        raise IpcError("bad_response_id")
    if "error" in resp:
        raise IpcError("rpc_error", str(resp["error"].get("message", "")))
    if "result" not in resp:
        raise IpcError("no_result")
    return resp["result"]


def _open(path: str, timeout: float):
    """板子用 AF_UNIX；本机 Windows selftest 用 tcp://127.0.0.1:PORT 降级对拍协议字节流。

    注意：TCP 通道只验证 JSON-RPC 帧/header/脱敏逻辑，不等价于 AF_UNIX 权限行为
    （group robot / allow-user btd 无法在 Windows 验证），后者标 UNVERIFIED。
    """
    try:
        if path.startswith("tcp://"):
            host, port = path[6:].rsplit(":", 1)
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            dest = (host, int(port))
        else:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            dest = path
    except (AttributeError, OSError) as e:
        raise IpcError("unsupported_transport", str(e))
    s.settimeout(timeout)
    try:
        s.connect(dest)
    except OSError as e:
        s.close()
        raise IpcError("connect_failed", str(e))
    return s


def fetch_frame(path: str = MEDIA_SOCKET, timeout: float = DEFAULT_TIMEOUT) -> Frame:
    """取一帧原始 UYVY。用 with 关闭 socket；读定长二进制帧。"""
    s = _open(path, timeout)
    try:
        f = s.makefile("rb")
        w = s.makefile("wb")
        hello = _rpc_line(f, w, {
            "jsonrpc": "2.0", "id": 1, "method": "hello",
            "params": {"api_version": API_VERSION},
        }, timeout)
        # 版本协商：以板上 hello 返回值为准（本地写死 37 会在 api=40 的板上假绿/误拒）。
        # daemon 回的版本须落在已知支持集合，否则拒绝（防未知协议下误解析帧）。
        board_api = hello.get("api_version")
        if board_api not in SUPPORTED_API_VERSIONS:
            raise IpcError("api_version_unsupported", "hello api_version=%r" % (board_api,))
        hdr = _rpc_line(f, w, {
            "jsonrpc": "2.0", "id": 2, "method": "media.frame",
        }, timeout)
        width, height, fmt = hdr.get("width"), hdr.get("height"), hdr.get("format")
        nbytes, rotate = hdr.get("bytes"), hdr.get("rotate")
        if not (isinstance(width, int) and isinstance(height, int)
                and isinstance(nbytes, int) and isinstance(rotate, int)):
            raise IpcError("bad_header")
        if width <= 0 or height <= 0 or width % 2 or fmt != "UYVY":
            raise IpcError("bad_geometry")
        if rotate not in (0, 90, 180, 270) or nbytes > MAX_FRAME_BYTES:
            raise IpcError("bad_geometry")
        if nbytes != width * height * 2:
            raise IpcError("size_mismatch")
        data = f.read(nbytes)
        if len(data) != nbytes:
            raise IpcError("short_frame")
        return Frame(width, height, rotate, int(hdr.get("captured_at_unix_us", 0)), data)
    finally:
        s.close()


def net_status(path: str = CONFIG_SOCKET, timeout: float = DEFAULT_TIMEOUT) -> dict:
    """只读状态。返回 {state, ssid, ip4, ...}；不含口令。"""
    s = _open(path, timeout)
    try:
        f, w = s.makefile("rb"), s.makefile("wb")
        return _rpc_line(f, w, {
            "jsonrpc": "2.0", "id": 1, "method": "net.status",
        }, timeout)
    finally:
        s.close()


def net_connect(ssid: str, psk: str | None, *,
                path: str = CONFIG_SOCKET,
                timeout: float = CONNECT_TIMEOUT) -> dict:
    """发起连接。返回 {outcome, ssid, ip4?, reason?, detail?}，不含口令。"""
    if not ssid:
        raise IpcError("empty_ssid")
    params = {"ssid": ssid}
    if psk is not None:
        params["psk"] = psk
    s = _open(path, timeout)
    try:
        f, w = s.makefile("rb"), s.makefile("wb")
        return _rpc_line(f, w, {
            "jsonrpc": "2.0", "id": 1, "method": "net.connect", "params": params,
        }, timeout)
    finally:
        s.close()


# ---------------------------------------------------------------- selftest (fake socket)
import threading  # noqa: E402


class _FakeServer:
    """线程化 TCP loopback 服务器，真走 socket 字节流，不是函数调用 mock。

    Windows 无 AF_UNIX，故 selftest 用 TCP 承载同样的 JSON-RPC + 二进制帧协议。
    这是传输层降级对拍：验证帧解析/脱敏/超时，不验证 unix socket 权限。
    """

    def __init__(self, handler):
        self.handler = handler
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.path = f"tcp://127.0.0.1:{self.port}"
        self.sock.listen(4)
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        try:
            f = conn.makefile("rb")
            w = conn.makefile("wb")
            self.handler(f, w)
            w.flush()
        except Exception:
            pass
        finally:
            conn.close()

    def close(self):
        self.sock.close()


def _media_handler(f, w):
    line = f.readline()
    req = json.loads(line)
    assert req["method"] == "hello"
    w.write(b'{"jsonrpc":"2.0","id":1,"result":{"api_version":37}}\n')
    w.flush()
    req = json.loads(f.readline())
    assert req["method"] == "media.frame"
    y = (b"\x10\x80\x10\x80" * 64)  # 4 bytes/2px, 16x8 px -> 256 bytes
    hdr = {"width": 16, "height": 8, "format": "UYVY", "bytes": len(y),
           "captured_at_unix_us": 123, "rotate": 90}
    w.write((json.dumps({"jsonrpc": "2.0", "id": 2, "result": hdr}) + "\n").encode())
    w.write(y)
    w.flush()


def _status_handler(f, w):
    f.readline()
    w.write(b'{"jsonrpc":"2.0","id":1,"result":{"state":"connected","ssid":"Home","ip4":"192.168.1.5"}}\n')
    w.flush()


def _connect_handler(f, w):
    req = json.loads(f.readline())
    assert req["method"] == "net.connect"
    w.write(b'{"jsonrpc":"2.0","id":1,"result":{"outcome":"connected","ssid":"Home","ip4":"192.168.1.9"}}\n')
    w.flush()


def _selftest() -> int:
    import tempfile
    checks: list[tuple[str, bool]] = []

    def ok(name: str, cond: bool) -> None:
        checks.append((name, bool(cond)))

    def bad_handler(f, w):
        f.readline()
        w.write(b'{"jsonrpc":"2.0","id":1,"result":{"api_version":37}}\n')
        w.flush()
        f.readline()
        hdr = {"width": 16, "height": 8, "format": "UYVY", "bytes": 999,
               "captured_at_unix_us": 0, "rotate": 0}
        w.write((json.dumps({"jsonrpc": "2.0", "id": 2, "result": hdr}) + "\n").encode())
        w.flush()

    def unsupported_api_handler(f, w):
        f.readline()
        w.write(b'{"jsonrpc":"2.0","id":1,"result":{"api_version":999}}\n')
        w.flush()

    def board40_handler(f, w):
        # 模拟板上实测 api_version=40（control48 树），必须被协商接受
        f.readline()
        w.write(b'{"jsonrpc":"2.0","id":1,"result":{"api_version":40}}\n')
        w.flush()
        req = json.loads(f.readline())
        assert req["method"] == "media.frame"
        y = (b"\x10\x80\x10\x80" * 64)
        hdr = {"width": 16, "height": 8, "format": "UYVY", "bytes": len(y),
               "captured_at_unix_us": 123, "rotate": 90}
        w.write((json.dumps({"jsonrpc": "2.0", "id": 2, "result": hdr}) + "\n").encode())
        w.write(y)
        w.flush()

    srv_media = _FakeServer(_media_handler)
    srv_status = _FakeServer(_status_handler)
    srv_connect = _FakeServer(_connect_handler)
    srv_bad = _FakeServer(bad_handler)
    srv_unsup = _FakeServer(unsupported_api_handler)
    srv_40 = _FakeServer(board40_handler)
    mp, cp, cp2 = srv_media.path, srv_status.path, srv_connect.path
    servers = [srv_media, srv_status, srv_connect, srv_bad, srv_unsup, srv_40]
    try:
        fr = fetch_frame(mp, timeout=3)
        ok("frame_geometry", (fr.width, fr.height, fr.rotate) == (16, 8, 90))
        ok("frame_bytes", len(fr.data) == 16 * 8 * 2)
        ok("frame_ts", fr.captured_at_us == 123)

        st = net_status(cp, timeout=3)
        ok("status_connected", st.get("state") == "connected" and st.get("ssid") == "Home")
        ok("status_no_secret", "psk" not in st and "password" not in st)

        cr = net_connect("Home", "secret", path=cp2, timeout=3)
        ok("connect_outcome", cr.get("outcome") == "connected")
        ok("connect_no_secret", "psk" not in cr and "secret" not in json.dumps(cr))

        # 负对照：错误 socket 路径必须报错而不是假成功
        missing = "tcp://127.0.0.1:1"
        for fn in (fetch_frame, net_status):
            try:
                fn(missing, timeout=1)
            except IpcError as e:
                ok(f"missing_socket_{fn.__name__}", e.code == "connect_failed")
            else:
                ok(f"missing_socket_{fn.__name__}", False)

        # 负对照：空 SSID 拒绝，不进 wire
        try:
            net_connect("", "x", path=cp2, timeout=3)
        except IpcError as e:
            ok("empty_ssid_rejected", e.code == "empty_ssid")
        else:
            ok("empty_ssid_rejected", False)

        # 负对照：坏 header（bytes 与 w*h*2 不符）必须抛 size_mismatch
        try:
            fetch_frame(srv_bad.path, timeout=3)
        except IpcError as e:
            ok("bad_header_rejected", e.code == "size_mismatch")
        else:
            ok("bad_header_rejected", False)

        # 版本协商：板上 40 必须接受（本地写死 37 会误拒）；未知 999 必须拒绝
        try:
            fr40 = fetch_frame(srv_40.path, timeout=3)
            ok("board_api40_accepted", (fr40.width, fr40.height) == (16, 8))
        except IpcError:
            ok("board_api40_accepted", False)
        try:
            fetch_frame(srv_unsup.path, timeout=3)
            ok("unsupported_api40_rejected", False)
        except IpcError as e:
            ok("unsupported_api40_rejected", e.code == "api_version_unsupported")
    finally:
        for s in servers:
            s.close()

    failed = [n for n, c in checks if not c]
    for name, cond in checks:
        print(f"{'ok  ' if cond else 'FAIL'} {name}")
    print(f"selftest: {len(checks) - len(failed)}/{len(checks)} passed")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return _selftest()
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
