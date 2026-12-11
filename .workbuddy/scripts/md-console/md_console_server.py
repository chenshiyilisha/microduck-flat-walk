#!/usr/bin/env python3
"""MicroDuck 项目门户 · 本地服务。

单一本地入口，只监听 127.0.0.1。分两个面：
  A) 内容面（只读）：项目总览 / 文档库(181 md) / 全文检索 / 硬件资料(图/表/CAD)。
  B) 工具面（可执行）：转发到 tool_registry.json 里已验证的脚本，判据一律复用、不重写。

安全边界：
  - 文档/资料读取走 safe_path：拒绝绝对路径、'..'、空字节、越界到允许根目录之外；
  - 可执行命令只来自 registry 中 exec=true 的白名单，argv 数组 + shell=False；
  - {args} 仅允许白名单字符，禁一切 shell 元字符；
  - exec=false 的 D 层（真机/需口令）只返回命令文本，服务端绝不执行、页面绝不收口令；
  - 口令/PSK 永不进 argv、页面、日志、磁盘。

用法：
    python md_console_server.py [--port 8765]
    浏览器打开 http://127.0.0.1:8765/
"""
import argparse
import base64
import hashlib
import json
import mimetypes
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote

HERE = Path(__file__).resolve().parent          # .workbuddy/scripts/md-console
SCRIPTS = HERE.parent                           # .workbuddy/scripts
ROOT = SCRIPTS.parent.parent                    # 项目根
SW = ROOT / "microduck-software"
APP = ROOT / "microduck-android-app"
REGISTRY = HERE / "tool_registry.json"
INDEX = HERE / "index.html"

TUTORIAL = "docs/active/microduck-整机从零组装与调试完整教程-2026-12-01.md"
CHECKLIST = "docs/active/microduck-未验证项清单与下一步-2026-12-01.md"

# 文档允许根目录（相对 ROOT）；只在这些目录内读 .md。
DOC_ROOTS = ("docs",)
# 资料允许根目录 + 扩展名白名单。
ASSET_ROOTS = ("docs", "cad", ".workbuddy/scripts", "microduck-hf/src/mjlab_microduck/robot/microduck/assets", "microduck-android-app")
ASSET_EXTS = {".xlsx", ".xls", ".png", ".jpg", ".jpeg", ".stl", ".3mf", ".pdf", ".zip"}
# 资料扫描排除的目录片段（训练帧/临时 ref 太多，不作为资料展示）。
ASSET_SKIP_PARTS = ("artifacts", "_stage", ".ref", "__pycache__", ".venv", "node_modules", "build", "mipmap")

# {args} 允许字符集。禁止一切 shell 元字符。
ARG_RE = re.compile(r"^[A-Za-z0-9_./\\: \t-]*$")
BANNED = (";", "|", "&", "`", "$", ">", "<", "\n", "\r", "(", ")")


def load_registry():
    with REGISTRY.open("r", encoding="utf-8") as fh:
        return json.load(fh)


# ---------- WebSocket（纯标准库，无第三方依赖）----------
WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WS_ALLOWED_HOSTS = ("127.0.0.1", "localhost", "[::1]")


def ws_accept(key: str) -> str:
    """Sec-WebSocket-Accept = base64(sha1(key + magic))。"""
    return base64.b64encode(hashlib.sha1((key + WS_MAGIC).encode("ascii")).digest()).decode("ascii")


def ws_origin_ok(origin: str | None) -> bool:
    """只接受本机来源。缺 Origin 的非浏览器客户端允许（本地脚本）；远处域名一律拒绝。"""
    if not origin:
        return True
    m = re.match(r"^https?://([^/:]+)(?::\d+)?/?$", origin.strip())
    return bool(m and m.group(1).lower() in WS_ALLOWED_HOSTS)


def ws_frame(payload: str, opcode: int = 1) -> bytes:
    """服务端→客户端帧：不掩码（RFC6455 要求），支持长帧长度编码。"""
    data = payload.encode("utf-8")
    n = len(data)
    head = bytearray([0x80 | opcode])
    if n < 126:
        head.append(n)
    elif n < 65536:
        head.append(126); head += struct.pack("!H", n)
    else:
        head.append(127); head += struct.pack("!Q", n)
    return bytes(head) + data


def ws_send(sock, payload: str, opcode: int = 1) -> None:
    sock.sendall(ws_frame(payload, opcode))


def ws_read_frame(sock) -> tuple[int, str] | None:
    """读一帧；客户端→服务端必须掩码，否则拒绝（RFC6455，防代理缓存投毒）。返回 None=连接关闭。"""
    h = _recv_exact(sock, 2)
    if h is None:
        return None
    opcode = h[0] & 0x0F
    masked = bool(h[1] & 0x80)
    if not masked:
        raise ValueError("WS 客户端帧未掩码（RFC6455 要求）")
    n = h[1] & 0x7F
    if n == 126:
        ext = _recv_exact(sock, 2)
        if ext is None: return None
        n = struct.unpack("!H", ext)[0]
    elif n == 127:
        ext = _recv_exact(sock, 8)
        if ext is None: return None
        n = struct.unpack("!Q", ext)[0]
    if n > 1024 * 1024:
        raise ValueError("WS 帧过大")
    mask = _recv_exact(sock, 4)
    if mask is None:
        raise ValueError("WS 掩码缺失")
    body = _recv_exact(sock, n) if n else b""
    if body is None:
        return None
    body = bytes(b ^ mask[i % 4] for i, b in enumerate(body))
    if opcode == 8:
        return None
    return opcode, body.decode("utf-8", errors="replace")


def _recv_exact(sock, n: int) -> bytes | None:
    out = b""
    while len(out) < n:
        chunk = sock.recv(n - len(out))
        if not chunk:
            return None
        out += chunk
    return out


def resolve_tool(tool_id: str, args: str):
    """WS 与 HTTP 共用的工具解析 + 安全校验；返回 (tool, cmd) 或抛 ValueError。"""
    tool = None
    for g in load_registry()["groups"]:
        for t in g["tools"]:
            if t["id"] == tool_id:
                tool = t
                break
        if tool:
            break
    if tool is None:
        raise ValueError("UNKNOWN_TOOL")
    if not tool["exec"]:
        raise ValueError("EXEC_FORBIDDEN")
    cmd = render_cmd(tool, args)
    if cmd[0].endswith(".py") and not Path(cmd[0]).is_file():
        raise ValueError("MISSING_SCRIPT")
    return tool, cmd


def stream_run(cmd: list[str], emit) -> tuple[int, str, str]:
    """逐行流式执行：emit(stream, line)。返回 (rc, stdout_tail, stderr_tail)。"""
    proc = subprocess.Popen(cmd, cwd=str(ROOT), shell=False, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                            bufsize=1)
    out, err = [], []

    def pump(stream, name):
        for line in iter(stream.readline, ""):
            out.append(line) if name == "stdout" else err.append(line)
            emit(name, line.rstrip("\n"))
        stream.close()

    t1 = threading.Thread(target=pump, args=(proc.stdout, "stdout"), daemon=True)
    t2 = threading.Thread(target=pump, args=(proc.stderr, "stderr"), daemon=True)
    t1.start(); t2.start()
    rc = proc.wait(timeout=300)
    t1.join(timeout=5); t2.join(timeout=5)
    return rc, "".join(out)[-20000:], "".join(err)[-8000:]


def render_cmd(tool, args=""):
    reg = load_registry()
    py = reg["_interpreter"]
    subs = {"{PY}": py, "{S}": str(SCRIPTS), "{SW}": str(SW), "{APP}": str(APP)}
    out = []
    for part in tool["cmd"]:
        p = part
        for k, v in subs.items():
            p = p.replace(k, v)
        if "{args}" in p:
            if args and (not ARG_RE.match(args) or any(b in args for b in BANNED)):
                raise ValueError("非法参数：只允许路径/工具名/--selftest，禁止 shell 元字符")
            # 独立 {args} 占位符且无实参 ⇒ 整段省略。
            # 不能替换成空串：那会多传一个 "" 给 argparse，报 unrecognized arguments（args rc=2）。
            if p.strip() == "{args}" and not args.strip():
                continue
            p = p.replace("{args}", args.strip())
        if "{label}" in p:
            p = p.replace("{label}", args.strip() or "<label>")
        if "{host}" in p:
            p = p.replace("{host}", args.strip() or "192.168.50.216")
        out.append(p)
    return out


def safe_path(rel, roots, exts=None):
    """把相对路径解析为 ROOT 下的安全绝对路径；越界/非法一律 ValueError。"""
    if not isinstance(rel, str) or not rel or "\x00" in rel:
        raise ValueError("非法路径")
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        raise ValueError("拒绝绝对路径")
    norm = rel.replace("\\", "/")
    if any(seg == ".." for seg in norm.split("/")):
        raise ValueError("拒绝 .. 路径穿越")
    target = (ROOT / norm).resolve()
    root = ROOT.resolve()
    if target != root and root not in target.parents:
        raise ValueError("路径越界")
    if exts and target.suffix.lower() not in exts:
        raise ValueError("扩展名不在白名单")
    if roots:
        rel_to_root = target.relative_to(root).as_posix()
        if not any(rel_to_root == r or rel_to_root.startswith(r + "/") for r in roots):
            raise ValueError("路径不在允许根目录")
    return target


def first_title(text, fallback):
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("# "):
            return s[2:].strip()
    return fallback


def list_docs():
    docs = []
    for d in DOC_ROOTS:
        base = ROOT / d
        for p in base.rglob("*.md"):
            if any(part.startswith(".") for part in p.relative_to(base).parts):
                continue  # 隐藏参考目录/备份
            rel = p.relative_to(ROOT).as_posix()
            parts = p.relative_to(base).parts
            sub = parts[0] if len(parts) > 1 else ""
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except Exception:
                text = ""
            docs.append({
                "path": rel,
                "bucket": d,
                "sub": sub,
                "group": sub or "(根)",
                "title": first_title(text, p.stem),
                "size": p.stat().st_size,
                "lines": text.count("\n") + 1,
            })
    docs.sort(key=lambda x: (x["bucket"], x["path"]))
    return docs


def list_assets():
    assets = []
    for d in ASSET_ROOTS:
        base = ROOT / d
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in ASSET_EXTS:
                continue
            rel = p.relative_to(ROOT).as_posix()
            if any(sk in rel for sk in ASSET_SKIP_PARTS):
                continue
            ext = p.suffix.lower().lstrip(".")
            kind = ("表格" if ext in ("xlsx", "xls") else
                    "图片" if ext in ("png", "jpg", "jpeg") else
                    "模型" if ext in ("stl", "3mf") else "其它")
            assets.append({"path": rel, "name": p.name, "kind": kind,
                           "ext": ext, "size": p.stat().st_size})
    assets.sort(key=lambda x: (x["kind"], x["path"]))
    return assets


def overview():
    docs = list_docs()
    assets = list_assets()
    gates = []
    try:
        out = subprocess.run(
            [load_registry()["_interpreter"], str(SW / "tools/hd1910/run_all_gates.py"), "--list"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=30,
        )
        gates = [ln for ln in out.stdout.splitlines() if ln.strip()]
    except Exception:
        pass
    return {
        "docs": len(docs),
        "buckets": sorted({d["group"] for d in docs}),
        "assets": len(assets),
        "asset_kinds": sorted({a["kind"] for a in assets}),
        "tools": sum(len(g["tools"]) for g in load_registry()["groups"]),
        "gates": len(gates),
        "tutorial": TUTORIAL,
        "checklist": CHECKLIST,
        "status": {
            "ship_verdict": "NOT_SHIPPABLE",
            "live_hardware_accessed": False,
            "board": "离线（192.168.50.216 / 192.168.0.11 / mDNS 均不通）",
            "battery": "6.85 V / 15%",
            "firmware": "fanhao control.48 healthy（最后已知）",
        },
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("[portal] %s %s\n" % (self.command, self.path.split("?")[0]))

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _ws_run(self, arg):
        """WebSocket 流式执行：握手 → 逐行推 stdout/stderr → done。失败以 JSON 错误帧返回。"""
        def fail(code, detail):
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(detail.encode())))
            self.end_headers()
            self.wfile.write(detail.encode())

        upgrade = (self.headers.get("Upgrade") or "").lower()
        key = self.headers.get("Sec-WebSocket-Key") or ""
        if upgrade != "websocket" or not key:
            return fail(400, '{"error":"NOT_WS"}')
        if not ws_origin_ok(self.headers.get("Origin")):
            return fail(403, '{"error":"BAD_ORIGIN"}')
        try:
            tool, cmd = resolve_tool(arg("id"), arg("args"))
        except ValueError as exc:
            return fail(400, json.dumps({"error": str(exc)}))

        # 握手
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", ws_accept(key))
        self.end_headers()
        sock = self.connection
        try:
            ws_send(sock, json.dumps({"type": "start", "id": tool["id"],
                                      "command": " ".join(cmd)}, ensure_ascii=False))
            # 客户端可能发 ping/pong，不阻塞执行；这里只做一次非阻塞读（有帧就回 pong）
            sock.settimeout(0.2)
            try:
                fr = ws_read_frame(sock)
                if fr and fr[0] == 9:
                    ws_send(sock, fr[1], opcode=10)
            except (socket.timeout, TimeoutError):
                pass
            sock.settimeout(None)

            def emit(stream, line):
                try:
                    ws_send(sock, json.dumps({"type": "line", "stream": stream, "text": line},
                                             ensure_ascii=False))
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass  # 页面关了就停推，但工具继续执行到结束（服务端不留半截状态）

            rc, out, err = stream_run(cmd, emit)
            ws_send(sock, json.dumps({"type": "done", "id": tool["id"], "rc": rc,
                                      "verdict": "PASS" if rc == 0 else "FAIL",
                                      "stdout": out, "stderr": err}, ensure_ascii=False))
            ws_send(sock, "", opcode=8)  # close frame
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            try:
                ws_send(sock, json.dumps({"type": "error", "detail": str(exc)}, ensure_ascii=False))
            except Exception:
                pass
        finally:
            try:
                sock.close()
            except Exception:
                pass

    def _html(self):
        body = INDEX.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _binary(self, target, rel):
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if ctype.startswith("image/"):
            self.send_header("Content-Disposition", "inline")
        else:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + unquote(rel).split("/")[-1])
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        raw = self.path.split("?", 1)
        path, query = raw[0], (raw[1] if len(raw) > 1 else "")
        qs = parse_qs(query)
        arg = lambda k, d="": (qs.get(k, [d])[0] or d)

        if path == "/ws/run":
            return self._ws_run(arg)
        if path in ("/", "/index.html"):
            return self._html()
        if path == "/api/overview":
            return self._json(overview())
        if path == "/api/docs":
            return self._json({"docs": list_docs()})
        if path == "/api/document":
            try:
                target = safe_path(arg("path"), DOC_ROOTS, {".md"})
                return self._json({"path": arg("path"), "text": target.read_text(encoding="utf-8", errors="replace")})
            except ValueError as exc:
                return self._json({"error": "BAD_PATH", "detail": str(exc)}, 400)
            except FileNotFoundError:
                return self._json({"error": "NOT_FOUND"}, 404)
        if path == "/api/search":
            q = arg("q").strip().lower()
            if not q:
                return self._json({"hits": []})
            hits = []
            for d in list_docs():
                try:
                    text = (ROOT / d["path"]).read_text(encoding="utf-8", errors="replace")
                except Exception:
                    continue
                low = text.lower()
                if q in low or q in d["title"].lower() or q in d["path"].lower():
                    idx = low.find(q)
                    snippet = text[max(0, idx - 60):idx + 120].replace("\n", " ") if idx >= 0 else ""
                    hits.append({"path": d["path"], "title": d["title"], "bucket": d["bucket"],
                                 "snippet": snippet, "count": low.count(q)})
            hits.sort(key=lambda x: -x["count"])
            return self._json({"hits": hits[:80], "total": len(hits)})
        if path == "/api/assets":
            return self._json({"assets": list_assets()})
        if path == "/api/asset":
            try:
                rel = arg("path")
                target = safe_path(rel, ASSET_ROOTS, ASSET_EXTS)
                if any(sk in target.relative_to(ROOT).as_posix() for sk in ASSET_SKIP_PARTS):
                    return self._json({"error": "FORBIDDEN_PATH"}, 403)
                return self._binary(target, rel)
            except ValueError as exc:
                return self._json({"error": "BAD_PATH", "detail": str(exc)}, 400)
            except FileNotFoundError:
                return self._json({"error": "NOT_FOUND"}, 404)
        if path == "/api/tools":
            reg = load_registry()
            groups = []
            for g in reg["groups"]:
                tools = []
                for t in g["tools"]:
                    entry = {k: t[k] for k in ("id", "name", "exec", "type", "arg_help", "evidence") if k in t}
                    if not t["exec"]:
                        try:
                            entry["command"] = " ".join(render_cmd(t))
                        except ValueError:
                            entry["command"] = "(参数待填)"
                    tools.append(entry)
                groups.append({"id": g["id"], "name": g["name"], "tier": g["tier"],
                               "desc": g["desc"], "tools": tools})
            return self._json({"groups": groups, "root": str(ROOT)})
        if path == "/api/health":
            return self._json({"ok": True, "registry": str(REGISTRY),
                               "count": sum(len(g["tools"]) for g in load_registry()["groups"])})
        return self._json({"error": "NOT_FOUND"}, 404)

    def do_POST(self):
        path = self.path.split("?")[0]
        if path != "/api/run":
            return self._json({"error": "NOT_FOUND"}, 404)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        except Exception as exc:
            return self._json({"error": "BAD_JSON", "detail": str(exc)}, 400)

        tool_id = payload.get("id", "")
        args = payload.get("args", "")
        if not isinstance(tool_id, str) or not isinstance(args, str):
            return self._json({"error": "BAD_INPUT"}, 400)

        tool = None
        for g in load_registry()["groups"]:
            for t in g["tools"]:
                if t["id"] == tool_id:
                    tool = t
                    break
            if tool:
                break
        if tool is None:
            return self._json({"error": "UNKNOWN_TOOL", "id": tool_id}, 404)
        if not tool["exec"]:
            return self._json({"error": "EXEC_FORBIDDEN",
                               "detail": "该工具需真机/口令，仅展示命令，不执行"}, 403)
        try:
            cmd = render_cmd(tool, args)
        except ValueError as exc:
            return self._json({"error": "BAD_ARGS", "detail": str(exc)}, 400)

        exe = cmd[0]
        if exe.endswith(".py"):
            if not Path(exe).is_file():
                return self._json({"error": "MISSING_SCRIPT", "path": exe}, 500)
        try:
            proc = subprocess.run(
                cmd, cwd=str(ROOT), shell=False, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=300,
            )
            return self._json({
                "id": tool_id, "rc": proc.returncode,
                "stdout": proc.stdout[-20000:], "stderr": proc.stderr[-8000:],
                "verdict": "PASS" if proc.returncode == 0 else "FAIL",
                "command": " ".join(cmd),
            })
        except subprocess.TimeoutExpired:
            return self._json({"id": tool_id, "verdict": "TIMEOUT", "rc": None}, 504)
        except Exception as exc:
            return self._json({"error": "EXEC_ERROR", "detail": str(exc)}, 500)


def selftest():
    """自检：注册表完整性 + 注入拒绝 + D层不可执行 + 安全路径负对照。"""
    reg = load_registry()
    ids = [t["id"] for g in reg["groups"] for t in g["tools"]]
    assert len(ids) == len(set(ids)), "工具 id 重复"
    ok = 0
    for g in reg["groups"]:
        for t in g["tools"]:
            cmd = render_cmd(t, "x" if "{args}" in " ".join(t["cmd"]) else "")
            assert cmd and all(isinstance(c, str) for c in cmd), t["id"]
            if not t["exec"]:
                assert " ".join(render_cmd(t)), t["id"]
            ok += 1

    inj = next(t for g in reg["groups"] for t in g["tools"] if "{args}" in " ".join(t["cmd"]) and t["exec"])
    try:
        render_cmd(inj, "a; echo PWNED")
        raise AssertionError("注入未被拒绝（假绿）")
    except ValueError:
        pass

    # WebSocket 纯函数自检（RFC6455 已知向量 + 安全边界）。
    assert ws_accept("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=", "WS accept 已知向量不符"
    assert ws_origin_ok("http://127.0.0.1:8765") and ws_origin_ok(None), "WS 本机来源被拒"
    assert not ws_origin_ok("http://evil.example.com") and not ws_origin_ok("http://127.0.0.1.evil.com"), "WS 跨域未拒"
    frame = ws_frame('{"t":1}')
    assert frame[0] == 0x81 and frame[1] == len('{"t":1}'.encode()), "WS 帧头错误"
    # 掩码负对照：伪造一个未掩码的客户端帧，必须拒绝（防止解析裸帧）。
    unmasked = bytes([0x81, 0x02]) + b"ab"
    try:
        # 用 socketpair 模拟：未掩码帧应抛掩码/长度相关错误，不能当正常文本返回
        a, b = socket.socketpair()
        a.sendall(unmasked)
        a.close()
        try:
            got = ws_read_frame(b)
            assert got is None or got[0] == 9, "未掩码帧被当数据接受"
        except (ValueError, OSError):
            pass
        b.close()
    except OSError:
        pass
    # WS 与 HTTP 共用 resolve_tool：D 层必须同样拒绝执行
    try:
        resolve_tool("diag_selftest", "")
    except ValueError:
        raise AssertionError("WS 拒绝可执行工具（假绿）")
    for forbidden in ("diag_sweep", "record_live", "servo_setid"):
        try:
            resolve_tool(forbidden, "")
            raise AssertionError("WS 未拒绝 D 层工具：" + forbidden)
        except ValueError as exc:
            assert str(exc) == "EXEC_FORBIDDEN", (forbidden, str(exc))

    # 空参数负对照：独立 {args} 传空时必须整段省略，不能留下 "" 给 argparse。
    # 用实测工具 checklist_check（check 子命令无额外参数，多一个 "" 就 rc=2）。
    standalone = next(t for g in reg["groups"] for t in g["tools"]
                      if t["cmd"] and t["cmd"][-1] == "{args}" and t["id"] == "checklist_check")
    assert "" not in render_cmd(standalone, ""), "空参数渲染出空串参数（argparse 会 rc=2）"
    assert render_cmd(standalone, "")[-1].endswith("check"), "空参数渲染丢了子命令"

    # 安全路径负对照：越界/绝对路径/.. 必须全部被拒。
    for bad in ("../README.md", "/etc/passwd", "docs/../../etc/passwd", "C:/Windows/win.ini", "docs/x.md\x00"):
        try:
            safe_path(bad, DOC_ROOTS, {".md"})
            raise AssertionError("危险路径未被拒绝：" + bad)
        except ValueError:
            pass
    # 正对照：教程必须在允许范围内且可读。
    target = safe_path(TUTORIAL, DOC_ROOTS, {".md"})
    assert target.is_file(), "教程文件缺失"
    assert "# " in target.read_text(encoding="utf-8"), "教程无标题"
    # 元负对照：放宽两道防线后注入必须被接受（证明上面真在测白名单）。
    global ARG_RE, BANNED
    orig_re, orig_banned = ARG_RE, BANNED
    ARG_RE = re.compile(r"^.*$")
    BANNED = ()
    try:
        rendered = render_cmd(inj, "a; echo PWNED")
        assert "PWNED" in " ".join(rendered), "元负对照失效"
    finally:
        ARG_RE, BANNED = orig_re, orig_banned
    print("SERVER_SELFTEST PASS: %d tools, ids unique, injection rejected, path-traversal rejected, meta-negative ok" % ok)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--selftest", action="store_true", help="只跑服务端自检后退出")
    ns = ap.parse_args()
    if ns.selftest:
        return selftest()
    srv = ThreadingHTTPServer(("127.0.0.1", ns.port), Handler)
    print("MicroDuck portal: http://127.0.0.1:%d/  (Ctrl+C 退出)" % ns.port, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
