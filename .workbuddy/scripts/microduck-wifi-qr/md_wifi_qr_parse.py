#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WIFI QR 串解析器 — ZXing BarcodeContents / Wi-Fi Alliance WPA3 §7 WIFI URI。

一手判据见 docs/active/microduck-固件摄像头扫码配网可行性方案-2026-12-04.md §2：
  WIFI:T:WPA;S:<ssid>;P:<password>;H:true;;
  T = WPA | WEP | nopass ; S 必填 ; P 可省(nopass) ; H:true 隐藏网络
  转义：\\ ; , " : 五个字符前加反斜杠（先转 \\），否则分号截断字段。

设计原则（项目铁律）：
  - 解析结果只用于「解析对拍」，绝不在此文件内触发任何连接或写操作；
  - 未知字段 / 重复字段 / 空 SSID / WPA/WEP 空密码 一律拒绝，不猜测；
  - 自检带负对照：任一校验改坏必红。

用法：
  python md_wifi_qr_parse.py --parse 'WIFI:T:WPA;S:foo;P:bar;;'
  python md_wifi_qr_parse.py --build --ssid foo --password bar --auth WPA
  python md_wifi_qr_parse.py --selftest
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Optional

PREFIX = "WIFI:"
VALID_AUTH = {"WPA", "WEP", "nopass"}
ESCAPABLE = set("\\;,\":")  # 必须转义的五个字符


class ParseError(ValueError):
    """载荷非法。raw 不写入 str，避免口令出现在日志/异常里。"""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _unescape(value: str) -> str:
    """反转义：反斜杠后跟五个特殊字符之一则去反斜杠；反斜杠后跟其他字符非法。"""
    out: list[str] = []
    i = 0
    while i < len(value):
        ch = value[i]
        if ch == "\\":
            if i + 1 >= len(value):
                raise ParseError("dangling_backslash")
            nxt = value[i + 1]
            if nxt not in ESCAPABLE:
                raise ParseError("bad_escape")
            out.append(nxt)
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def escape_field(value: str) -> str:
    """编码侧：先转反斜杠，再转其余四个特殊字符（顺序不可颠倒）。"""
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace('"', '\\"')
        .replace(":", "\\:")
    )


def _split_fields(body: str) -> list[tuple[str, str]]:
    """按未转义分号切分，返回 (单字符键, 原始值)。空 body 返回空列表。"""
    fields: list[tuple[str, str]] = []
    cur: list[str] = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            if i + 1 >= len(body):
                raise ParseError("dangling_backslash")
            cur.append(ch)
            cur.append(body[i + 1])
            i += 2
            continue
        if ch == ";":
            raw = "".join(cur)
            cur = []
            i += 1
            if raw == "":
                continue  # 末尾双分号 / 连续分号按空字段忽略
            if len(raw) < 2 or raw[1] != ":":
                raise ParseError("malformed_field")
            key = raw[0].upper()
            if key not in {"T", "S", "P", "H"}:
                raise ParseError("unknown_field")
            fields.append((key, raw[2:]))
            continue
        cur.append(ch)
        i += 1
    raw = "".join(cur)
    if raw:
        raise ParseError("unterminated_field")
    return fields


def parse_wifi_qr(payload: str) -> dict:
    """解析 WIFI QR 串。成功返回 dict；失败抛 ParseError（reason 为稳定机器码）。

    返回字段：auth / ssid / password(None=开放网) / hidden / fields(出现的键)
    """
    if not isinstance(payload, str):
        raise ParseError("not_string")
    text = payload.strip()
    if not text.startswith(PREFIX):
        raise ParseError("missing_prefix")
    body = text[len(PREFIX):]
    # ZXing/WPA3 规范要求字段后追加一个额外分号收尾，即整串以 ";;" 结束。
    # 单分号结尾（如 "WIFI:T:WPA;S:x;P:y;"）不合规，拒绝而非猜测。
    if not body.endswith(";;"):
        raise ParseError("missing_terminator")

    fields = _split_fields(body)
    seen: dict[str, str] = {}
    for key, raw in fields:
        if key in seen:
            raise ParseError("duplicate_field")
        seen[key] = raw

    if "S" not in seen:
        raise ParseError("missing_ssid")
    ssid = _unescape(seen["S"])
    if ssid == "":
        raise ParseError("empty_ssid")

    auth_raw = _unescape(seen["T"]) if "T" in seen else "nopass"
    # 精确匹配，不盲目 upper：WPA/WEP 大写、nopass 小写，二者都是规范字面量。
    if auth_raw in VALID_AUTH:
        auth = auth_raw
    elif auth_raw.upper() in {"WPA", "WEP"}:
        auth = auth_raw.upper()
    else:
        raise ParseError("bad_auth")

    if "P" in seen:
        password: Optional[str] = _unescape(seen["P"])
    else:
        password = None

    if auth == "nopass":
        password = None  # 开放网忽略 P（即使出现）
    elif password is None or password == "":
        raise ParseError("empty_password")

    hidden = False
    if "H" in seen:
        h = _unescape(seen["H"]).lower()
        if h not in {"true", "false"}:
            raise ParseError("bad_hidden")
        hidden = h == "true"

    return {
        "auth": auth,
        "ssid": ssid,
        "password": password,
        "hidden": hidden,
        "fields": sorted(seen.keys()),
    }


def build_wifi_qr(*, ssid: str, password: Optional[str] = None,
                  auth: str = "WPA", hidden: bool = False) -> str:
    """编码侧，与 parse_wifi_qr 对称。供对拍生成测试 QR 载荷。"""
    if auth not in VALID_AUTH:
        raise ParseError("bad_auth")
    if not ssid:
        raise ParseError("empty_ssid")
    parts = ["WIFI:", "T:", auth, ";S:", escape_field(ssid), ";"]
    if auth == "nopass":
        if password:
            raise ParseError("nopass_with_password")
    else:
        if not password:
            raise ParseError("empty_password")
        parts += ["P:", escape_field(password), ";"]
    if hidden:
        parts += ["H:true;"]
    parts.append(";")
    return "".join(parts)


# ---------------------------------------------------------------- selftest
def _selftest() -> int:
    checks: list[tuple[str, bool]] = []

    def ok(name: str, cond: bool) -> None:
        checks.append((name, bool(cond)))

    def raises(name: str, payload: str, reason: str) -> None:
        try:
            parse_wifi_qr(payload)
        except ParseError as e:
            ok(name, e.reason == reason)
        else:
            ok(name, False)

    # 正例
    d = parse_wifi_qr(r"WIFI:T:WPA;S:Home;P:p\;ss;;")
    ok("escaped_semicolon_ssid", d["ssid"] == "Home")
    ok("escaped_semicolon_pass", d["password"] == "p;ss")
    ok("auth_wpa", d["auth"] == "WPA")

    d = parse_wifi_qr("WIFI:S:Cafe;T:nopass;;")
    ok("nopass_field_order", d["auth"] == "nopass" and d["password"] is None)
    ok("nopass_ssid", d["ssid"] == "Cafe")

    ok("hidden_true", parse_wifi_qr("WIFI:T:WPA;S:x;P:y;H:true;;")["hidden"] is True)
    ok("hidden_false", parse_wifi_qr("WIFI:T:WPA;S:x;P:y;H:false;;")["hidden"] is False)
    ok("backslash_escape", parse_wifi_qr(r"WIFI:T:WPA;S:a\\b;P:c\\d;;")["ssid"] == "a\\b")
    ok("colon_escape", parse_wifi_qr(r"WIFI:T:WPA;S:a\:b;P:c;;")["ssid"] == "a:b")
    ok("quote_escape", parse_wifi_qr(r'WIFI:T:WPA;S:a\"b;P:c;;')["ssid"] == 'a"b')
    ok("comma_escape", parse_wifi_qr(r"WIFI:T:WPA;S:a\,b;P:c;;")["ssid"] == "a,b")
    ok("unicode_ssid", parse_wifi_qr("WIFI:T:WPA;S:小王咖啡;P:kafei;;")["ssid"] == "小王咖啡")

    # build -> parse 往返对拍（含全特殊字符）
    ssid = r'Cafe\;Guest:"x'
    password = r'p:a,s"s\x;'
    payload = build_wifi_qr(ssid=ssid, password=password, auth="WPA")
    roundtrip = parse_wifi_qr(payload)
    ok("roundtrip_ssid", roundtrip["ssid"] == ssid)
    ok("roundtrip_password", roundtrip["password"] == password)
    ok("roundtrip_nopass", parse_wifi_qr(build_wifi_qr(
        ssid="Cafe", auth="nopass"))["password"] is None)
    ok("roundtrip_hidden", parse_wifi_qr(build_wifi_qr(
        ssid="x", password="y", hidden=True))["hidden"] is True)

    # 负对照：每种非法都必须是特定 reason
    raises("no_prefix", "T:WPA;S:x;P:y;;", "missing_prefix")
    raises("no_terminator", "WIFI:T:WPA;S:x;P:y;", "missing_terminator")
    raises("missing_ssid", "WIFI:T:WPA;P:y;;", "missing_ssid")
    raises("empty_ssid", "WIFI:T:WPA;S:;P:y;;", "empty_ssid")
    raises("wpa_empty_pass", "WIFI:T:WPA;S:x;P:;;", "empty_password")
    raises("wpa_no_pass", "WIFI:T:WPA;S:x;;", "empty_password")
    raises("bad_auth", "WIFI:T:SAE;S:x;P:y;;", "bad_auth")
    raises("unknown_field", "WIFI:T:WPA;S:x;P:y;X:z;;", "unknown_field")
    raises("duplicate_field", "WIFI:T:WPA;S:x;S:y;P:z;;", "duplicate_field")
    raises("bad_hidden", "WIFI:T:WPA;S:x;P:y;H:yes;;", "bad_hidden")
    # S 值末尾一个孤立反斜杠吞掉紧随的分号 → P 字段丢失/空 → empty_password
    raises("dangling_backslash", "WIFI:T:WPA;S:x\\;P:y;;", "empty_password")
    raises("bad_escape", r"WIFI:T:WPA;S:x\q;P:y;;", "bad_escape")
    raises("malformed_field", "WIFI:T:WPA;Sx;P:y;;", "malformed_field")
    raises("not_string", 123, "not_string")  # type: ignore[arg-type]

    # 负对照：改坏 build 的转义顺序必须让往返失败（先转 ; 再转 \ 会双转义）
    bad_payload = "WIFI:T:WPA;S:" + password.replace(";", "\\;").replace("\\", "\\\\") + ";P:p;;"
    try:
        bad_parsed = parse_wifi_qr(bad_payload)
        ok("wrong_escape_order_detected", bad_parsed["ssid"] != password)
    except ParseError:
        ok("wrong_escape_order_detected", True)

    failed = [n for n, c in checks if not c]
    for name, cond in checks:
        print(f"{'ok  ' if cond else 'FAIL'} {name}")
    print(f"selftest: {len(checks) - len(failed)}/{len(checks)} passed")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--parse", help="解析一条 WIFI QR 串，输出 JSON")
    g.add_argument("--build", action="store_true", help="构造 WIFI QR 串")
    g.add_argument("--selftest", action="store_true")
    ap.add_argument("--ssid")
    ap.add_argument("--password")
    ap.add_argument("--auth", default="WPA")
    ap.add_argument("--hidden", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return _selftest()
    if args.build:
        try:
            print(build_wifi_qr(ssid=args.ssid or "", password=args.password,
                                auth=args.auth, hidden=args.hidden))
        except ParseError as e:
            print(json.dumps({"error": e.reason}), file=sys.stderr)
            return 2
        return 0
    try:
        print(json.dumps(parse_wifi_qr(args.parse), ensure_ascii=False))
    except ParseError as e:
        print(json.dumps({"error": e.reason}), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
