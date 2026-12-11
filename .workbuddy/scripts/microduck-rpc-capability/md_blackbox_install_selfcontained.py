#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""黑匣子落板安装（用户 2026-12-06 明确授权）。

装的是纯日志服务：duck-rec（只读订阅 robot.subscribe）、duck-journal（只读抄 journalctl），
零 intent / 零扭矩 / 不碰 0x0B/HOME/寄存器 / 不改 robotd 服务本体与配置。

幂等 + 可回滚：
  - 已安装且服务 active ⇒ 不重复写文件、不重启，返回 ALREADY_ACTIVE
  - 安装前记录 before 状态；生成 /home/radxa/rollback-blackbox.sh（disable --now + 删 unit + daemon-reload）
  - 源文件内容从 _blackbox_payload.py 逐字 base64 解出，仅 unit 做 User=duck→radxa /
    /home/duck→/home/radxa 适配；py 脚本内容一字不改

unit 适配只改这三个串；若适配后仍有用户/路径维度的 duck 残留（User=duck / /home/duck
等）则拒绝安装（防半适配）；Description 的 Microduck 产品名与 duck_*.py 脚本名合法保留。
"""
from __future__ import annotations

PAYLOAD = {
    'duck_rec.py': 'IiIi5ZCO5Y+w5b2VIHJvYm90ZCA1MCBIeiDnirbmgIHvvIjlhbPoioLjgIHnm67moIfjgIHpgJ/luqbmjIfku6TjgIFJTVXjgIHlronlhajjgIHnrZbnlaXnirbmgIHvvInvvIzlj6ror7vorqLpmIXvvIzkuI3lj5Hku7vkvZXmjqfliLbjgIIK5q+P56eSIGZzeW5jIOS4gOasoe+8muaLlOeUteacgOWkmuS4ouacgOWQjiAxIOenkuOAgnJvYm90ZCDmlq3lvIDml7borrDkuIDooYwgcmVjX2Vycm9yIOW5tumHjei/nuOAgui/veWKoOWGme+8jOS4jeimhuebluaXp+aWh+S7tuOAggrnlKjms5XvvJpweXRob24zIGR1Y2tfcmVjLnB5IOenkuaVsCDovpPlh7rmlofku7YiIiIKaW1wb3J0IGpzb24sIG9zLCBzb2NrZXQsIHN5cywgdGltZQpzZWNzID0gZmxvYXQoc3lzLmFyZ3ZbMV0pOyBvdXQgPSBzeXMuYXJndlsyXQprZWVwID0gKCd0JywgJ3BvbGljeScsICdtb3ZlJywgJ2pvaW50cycsICd0YXJnZXRzJywgJ3ZlbG9jaXRpZXMnLCAnaW11JywgJ3NhZmV0eScsICdsb29wJykKdDAgPSB0aW1lLm1vbm90b25pYygpCndpdGggb3BlbihvdXQsICdhJykgYXMgZjoKICAgIGRlZiBzeW5jKCk6CiAgICAgICAgZi5mbHVzaCgpOyBvcy5mc3luYyhmLmZpbGVubygpKQogICAgd2hpbGUgdGltZS5tb25vdG9uaWMoKSAtIHQwIDwgc2VjczoKICAgICAgICB0cnk6CiAgICAgICAgICAgIHMgPSBzb2NrZXQuc29ja2V0KHNvY2tldC5BRl9VTklYKTsgcy5zZXR0aW1lb3V0KDUpOyBzLmNvbm5lY3QoJy9ydW4vcm9ib3RkLnNvY2snKQogICAgICAgICAgICBzLnNlbmRhbGwoYid7Impzb25ycGMiOiIyLjAiLCJpZCI6MSwibWV0aG9kIjoicm9ib3Quc3Vic2NyaWJlIiwicGFyYW1zIjp7fX1cbicpCiAgICAgICAgICAgIHIgPSBzLm1ha2VmaWxlKCdyYicpOyBsYXN0ID0gdGltZS5tb25vdG9uaWMoKQogICAgICAgICAgICB3aGlsZSB0aW1lLm1vbm90b25pYygpIC0gdDAgPCBzZWNzOgogICAgICAgICAgICAgICAgbGluZSA9IHIucmVhZGxpbmUoKQogICAgICAgICAgICAgICAgaWYgbm90IGxpbmU6CiAgICAgICAgICAgICAgICAgICAgcmFpc2UgT1NFcnJvcigncm9ib3RkIGNsb3NlZCB0aGUgc3Vic2NyaXB0aW9uJykKICAgICAgICAgICAgICAgIHRyeToKICAgICAgICAgICAgICAgICAgICBtID0ganNvbi5sb2FkcyhsaW5lKTsgcCA9IG0uZ2V0KCdwYXJhbXMnLCBtLmdldCgncmVzdWx0JykpCiAgICAgICAgICAgICAgICBleGNlcHQgVmFsdWVFcnJvcjoKICAgICAgICAgICAgICAgICAgICBjb250aW51ZQogICAgICAgICAgICAgICAgaWYgbm90IGlzaW5zdGFuY2UocCwgZGljdCkgb3IgJ2pvaW50cycgbm90IGluIHA6CiAgICAgICAgICAgICAgICAgICAgY29udGludWUKICAgICAgICAgICAgICAgIHAgPSB7azogcFtrXSBmb3IgayBpbiBrZWVwIGlmIGsgaW4gcH07IHBbJ3dhbGwnXSA9IHRpbWUudGltZSgpCiAgICAgICAgICAgICAgICBmLndyaXRlKGpzb24uZHVtcHMocCwgc2VwYXJhdG9ycz0oJywnLCAnOicpKSArICdcbicpCiAgICAgICAgICAgICAgICBpZiB0aW1lLm1vbm90b25pYygpIC0gbGFzdCA+PSAxOgogICAgICAgICAgICAgICAgICAgIHN5bmMoKTsgbGFzdCA9IHRpbWUubW9ub3RvbmljKCkKICAgICAgICBleGNlcHQgKE9TRXJyb3IsIHNvY2tldC50aW1lb3V0KSBhcyBlOgogICAgICAgICAgICBmLndyaXRlKGpzb24uZHVtcHMoeyd3YWxsJzogdGltZS50aW1lKCksICdyZWNfZXJyb3InOiBmJ3t0eXBlKGUpLl9fbmFtZV9ffToge2V9J30pICsgJ1xuJyk7IHN5bmMoKQogICAgICAgICAgICB0aW1lLnNsZWVwKDEpCg==',
    'duck_journal.py': 'IiIi5oqK5pys5qyh5byA5py655qE57O757uf5pel5b+X5a6e5pe25oqE5LiA5Lu95Yiw5Y2h5LiK77yM5q+P56eSIGZzeW5j77yIQXJtYmlhbiDnmoQgL3Zhci9sb2cg5Zyo5YaF5a2Y6YeM77yM5ouU55S15bCx5Lii77yJ44CCCui3s+i/hyByb2JvdGQg5ZCv5Yqo5pe25q+PIDIwIG1zIOS4gOadoeeahCBJTVUgc2V0dGxpbmcg5Yi35bGP44CC55So5rOV77yacHl0aG9uMyBkdWNrX2pvdXJuYWwucHkg6L6T5Ye65paH5Lu2IiIiCmltcG9ydCBvcywgc3VicHJvY2Vzcywgc3lzLCB0aHJlYWRpbmcsIHRpbWUKb3V0ID0gc3lzLmFyZ3ZbMV0KcCA9IHN1YnByb2Nlc3MuUG9wZW4oWydqb3VybmFsY3RsJywgJy1iJywgJy1mJywgJy1uJywgJ2FsbCcsICctbycsICdzaG9ydC1wcmVjaXNlJywgJy0tbm8tcGFnZXInXSwKICAgICAgICAgICAgICAgICAgICAgc3Rkb3V0PXN1YnByb2Nlc3MuUElQRSwgdGV4dD1UcnVlLCBlcnJvcnM9J3JlcGxhY2UnKQpmID0gb3BlbihvdXQsICdhJyk7IGxvY2sgPSB0aHJlYWRpbmcuTG9jaygpCmRlZiBzeW5jZXIoKToKICAgIHdoaWxlIFRydWU6CiAgICAgICAgdGltZS5zbGVlcCgxKQogICAgICAgIHdpdGggbG9jazoKICAgICAgICAgICAgZi5mbHVzaCgpOyBvcy5mc3luYyhmLmZpbGVubygpKQp0aHJlYWRpbmcuVGhyZWFkKHRhcmdldD1zeW5jZXIsIGRhZW1vbj1UcnVlKS5zdGFydCgpCmZvciBsaW5lIGluIHAuc3Rkb3V0OgogICAgaWYgJ3NldHRsaW5nJyBpbiBsaW5lOgogICAgICAgIGNvbnRpbnVlCiAgICB3aXRoIGxvY2s6CiAgICAgICAgZi53cml0ZShsaW5lKQo=',
    'duck_health_log.py': 'IiIi5q+PIDAuNSBzIOiusOS4gOasoe+8muiIteacuuS+m+eUteeUteWOi+OAgeacgOeDreiIteacuuOAgUNQVSDmuKnluqblkozpopHnjofvvIhyb2JvdGN0bCBoZWFsdGggLS1qc29u77yJ77yMCuWKoCBXaUZp77yId2xhbjAg54q25oCB44CB5L+h5Y+377yJ5ZKM5bey6L+e5o6l55qE6JOd54mZ6K6+5aSH5pWw44CCQ1NW77yM6L+95Yqg5YaZ77yM5q+P6KGMIGZzeW5j44CC5Y+q6K+744CCIiIiCmltcG9ydCBqc29uLCBvcywgc3VicHJvY2Vzcywgc3lzLCB0aW1lCnNlY3MgPSBmbG9hdChzeXMuYXJndlsxXSk7IG91dCA9IHN5cy5hcmd2WzJdOyB0MCA9IHRpbWUudGltZSgpCmRlZiB3aWZpKCk6CiAgICB0cnk6CiAgICAgICAgc3QgPSBvcGVuKCcvc3lzL2NsYXNzL25ldC93bGFuMC9vcGVyc3RhdGUnKS5yZWFkKCkuc3RyaXAoKQogICAgZXhjZXB0IE9TRXJyb3I6CiAgICAgICAgcmV0dXJuICdub25lJywgJycKICAgIGx2bCA9ICcnCiAgICBmb3IgbCBpbiBvcGVuKCcvcHJvYy9uZXQvd2lyZWxlc3MnKS5yZWFkKCkuc3BsaXRsaW5lcygpWzI6XToKICAgICAgICBpZiBsLnN0cmlwKCkuc3RhcnRzd2l0aCgnd2xhbjA6Jyk6CiAgICAgICAgICAgIGx2bCA9IGwuc3BsaXQoKVszXS5yc3RyaXAoJy4nKQogICAgcmV0dXJuIHN0LCBsdmwKZGVmIGJ0KCk6CiAgICB0cnk6CiAgICAgICAgciA9IHN1YnByb2Nlc3MucnVuKFsnYmx1ZXRvb3RoY3RsJywgJ2RldmljZXMnLCAnQ29ubmVjdGVkJ10sIGNhcHR1cmVfb3V0cHV0PVRydWUsIHRleHQ9VHJ1ZSwgdGltZW91dD0yKQogICAgICAgIHJldHVybiBzdHIoc3VtKDEgZm9yIGwgaW4gci5zdGRvdXQuc3BsaXRsaW5lcygpIGlmIGwuc3RhcnRzd2l0aCgnRGV2aWNlICcpKSkKICAgIGV4Y2VwdCBFeGNlcHRpb24gYXMgZToKICAgICAgICByZXR1cm4gJ2VycicKbmV3ID0gbm90IG9zLnBhdGguZXhpc3RzKG91dCkKd2l0aCBvcGVuKG91dCwgJ2EnKSBhcyBmOgogICAgaWYgbmV3OgogICAgICAgIGYud3JpdGUoJ3dhbGwsdm9sdHMsbW90b3JfbWF4X2MsbW90b3JfaG90dGVzdCxtb3Rvcl9tZWFuX2MsY3B1X2MsY3B1X21oeix3bGFuLHdsYW5fZGJtLGJ0X2Nvbm5cbicpCiAgICB3aGlsZSB0aW1lLnRpbWUoKSAtIHQwIDwgc2VjczoKICAgICAgICBhID0gdGltZS50aW1lKCk7IHcgPSB3aWZpKCk7IGIgPSBidCgpCiAgICAgICAgdHJ5OgogICAgICAgICAgICBoID0ganNvbi5sb2FkcyhzdWJwcm9jZXNzLnJ1bihbJ3JvYm90Y3RsJywgJ2hlYWx0aCcsICctLWpzb24nXSwgY2FwdHVyZV9vdXRwdXQ9VHJ1ZSwgdGV4dD1UcnVlLCB0aW1lb3V0PTMpLnN0ZG91dClbJ3JvYm90J10KICAgICAgICAgICAgbSA9IGguZ2V0KCdtb3RvcnMnLCB7fSk7IHRociA9IGguZ2V0KCdjcHVfdGhyb3R0bGUnLCB7fSkKICAgICAgICAgICAgZi53cml0ZShmInthOi4yZn0se2hbJ2JhdHRlcnknXVsndm9sdHMnXTouM2Z9LHttLmdldCgnbWF4X2MnKX0se20uZ2V0KCdob3R0ZXN0Jyl9LHttLmdldCgnbWVhbl9jJywgMCk6LjFmfSx7aC5nZXQoJ2NwdV90ZW1wX2MnKX0se3Roci5nZXQoJ2toeicsIDApLy8xMDAwfSx7d1swXX0se3dbMV19LHtifVxuIikKICAgICAgICBleGNlcHQgRXhjZXB0aW9uIGFzIGU6CiAgICAgICAgICAgIGYud3JpdGUoZiJ7YTouMmZ9LCwsLCwsZXJyOnt0eXBlKGUpLl9fbmFtZV9ffSx7d1swXX0se3dbMV19LHtifVxuIikKICAgICAgICBmLmZsdXNoKCk7IG9zLmZzeW5jKGYuZmlsZW5vKCkpCiAgICAgICAgdGltZS5zbGVlcChtYXgoMCwgMC41IC0gKHRpbWUudGltZSgpIC0gYSkpKQo=',
    'duck-rec.service': 'W1VuaXRdCkRlc2NyaXB0aW9uPU1pY3JvZHVjayDkuIrmnLrmtYvor5XorrDlvZXvvIg1MCBIeiDnirbmgIEgKyDmr48gMC41IHMg55S15Y6L44CB5rip5bqm44CBV2lGaeOAgeiTneeJme+8m+WPquivu++8jOavj+enkuWGmeebmO+8iQpBZnRlcj1yb2JvdGQuc2VydmljZQpXYW50cz1yb2JvdGQuc2VydmljZQpbU2VydmljZV0KVHlwZT1zaW1wbGUKVXNlcj1kdWNrCkV4ZWNTdGFydFByZT0vYmluL3NsZWVwIDUKRXhlY1N0YXJ0PS9iaW4vYmFzaCAtYyAiVD0kKGRhdGUgKyUlWSUlbSUlZC0lJUglJU0lJVMpLWIkKGN1dCAtYzEtNiAvcHJvYy9zeXMva2VybmVsL3JhbmRvbS9ib290X2lkKTsgcHl0aG9uMyAvaG9tZS9kdWNrL3Rvb2xzL2R1Y2tfaGVhbHRoX2xvZy5weSA3MjAwIC9ob21lL2R1Y2svcjE3L3JlYy9oZWFsdGgtJFQuY3N2ICYgZXhlYyBweXRob24zIC9ob21lL2R1Y2svdG9vbHMvZHVja19yZWMucHkgNzIwMCAvaG9tZS9kdWNrL3IxNy9yZWMvcnVuLSRULmpzb25sIgpSZXN0YXJ0PWFsd2F5cwpSZXN0YXJ0U2VjPTUKW0luc3RhbGxdCldhbnRlZEJ5PW11bHRpLXVzZXIudGFyZ2V0Cg==',
    'duck-journal.service': 'W1VuaXRdCkRlc2NyaXB0aW9uPU1pY3JvZHVjayDns7vnu5/ml6Xlv5flrp7ml7bmioTlhpnliLDljaHkuIrvvIjmr4/np5Llhpnnm5jvvIzmi5TnlLXkuI3kuKLvvIkKQWZ0ZXI9c3lzdGVtZC1qb3VybmFsZC5zZXJ2aWNlCltTZXJ2aWNlXQpUeXBlPXNpbXBsZQpVc2VyPWR1Y2sKRXhlY1N0YXJ0PS9iaW4vYmFzaCAtYyAiZXhlYyBweXRob24zIC9ob21lL2R1Y2svdG9vbHMvZHVja19qb3VybmFsLnB5IC9ob21lL2R1Y2svcjE3L3JlYy9qb3VybmFsLSQoZGF0ZSArJSVZJSVtJSVkLSUlSCUlTSUlUyktYiQoY3V0IC1jMS02IC9wcm9jL3N5cy9rZXJuZWwvcmFuZG9tL2Jvb3RfaWQpLmxvZyIKUmVzdGFydD1hbHdheXMKUmVzdGFydFNlYz0zCltJbnN0YWxsXQpXYW50ZWRCeT1tdWx0aS11c2VyLnRhcmdldAo=',
}

import base64
import json
import pathlib
import subprocess
import time



TOOLS = pathlib.Path("/home/radxa/tools")
REC = pathlib.Path("/home/radxa/r17/rec")
SYSTEMD = pathlib.Path("/etc/systemd/system")
UNITS = ("duck-rec.service", "duck-journal.service")
PYS = ("duck_rec.py", "duck_journal.py", "duck_health_log.py")
ROLLBACK = pathlib.Path("/home/radxa/rollback-blackbox.sh")


def run(argv, timeout=30):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[:2000], "err": p.stderr.strip()[:800]}
    except Exception as exc:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(exc).__name__, exc)}


def active(name):
    return run(["systemctl", "is-active", name], 10).get("out")


def main():
    result = {"provenance": "BLACKBOX_INSTALL_BOARD", "captured_at_epoch": time.time(),
              "note": "user-authorized; read-only subscribe+journal services only; zero intent/torque"}
    result["before"] = {u: active(u) for u in UNITS}

    # 幂等：两服务都 active 则跳过写入
    if all(result["before"][u] == "active" for u in UNITS):
        result["result"] = "ALREADY_ACTIVE"
        result["after"] = result["before"]
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0

    # 1) 目录
    for d in (TOOLS, REC):
        run(["install", "-d", "-o", "radxa", "-g", "radxa", "-m", "0755", str(d)])

    # 2) py 脚本（内容一字不改）
    for name in PYS:
        p = TOOLS / name
        p.write_bytes(base64.b64decode(PAYLOAD[name]))
        run(["chown", "radxa:radxa", str(p)])
        run(["chmod", "0644", str(p)])

    # 3) unit 适配（只改三个串；核对残留）
    adapted = {}
    for name in UNITS:
        text = base64.b64decode(PAYLOAD[name]).decode("utf-8")
        text = text.replace("User=duck", "User=radxa")
        text = text.replace("/home/duck", "/home/radxa")
        # 只查「用户/路径维度」残留：Description 的 Microduck 产品名、脚本文件名
        # duck_*.py 都合法保留（必须与已安装的 py 同名）。
        bad = [tok for tok in ("User=duck", "/home/duck", "duck@", "--user=duck")
               if tok in text]
        if bad or "/home/radxa" not in text:
            result["result"] = "REFUSE_UNEXPECTED_DUCK_REF"
            result["unit"] = name
            result["bad_tokens"] = bad
            print(json.dumps(result, ensure_ascii=False, sort_keys=True))
            return 2
        p = SYSTEMD / name
        p.write_text(text, encoding="utf-8")
        run(["chown", "root:root", str(p)])
        run(["chmod", "0644", str(p)])
        adapted[name] = text

    # 4) 回滚脚本（先写，失败也能回）
    rb = "\n".join([
        "#!/bin/bash",
        "# 黑匣子回滚：停用并删除两个日志服务与 unit；保留录制数据（不删 /home/radxa/r17/rec）",
        "set -e",
        *["systemctl disable --now %s 2>/dev/null || true" % u for u in UNITS],
        *["rm -f %s" % (SYSTEMD / u) for u in UNITS],
        "systemctl daemon-reload",
        "echo BLACKBOX_ROLLED_BACK",
    ])
    ROLLBACK.write_text(rb + "\n", encoding="utf-8")
    run(["chown", "radxa:radxa", str(ROLLBACK)])
    run(["chmod", "0755", str(ROLLBACK)])
    result["rollback_script"] = str(ROLLBACK)

    # 5) daemon-reload + enable --now
    result["daemon_reload"] = run(["systemctl", "daemon-reload"], 30)
    enable_rc = {}
    for u in UNITS:
        enable_rc[u] = run(["systemctl", "enable", "--now", u], 45)
    result["enable_rc"] = enable_rc

    # 6) 立即验证（最多等 ~8s）
    after = {}
    for u in UNITS:
        for _ in range(16):
            after[u] = active(u)
            if after[u] == "active":
                break
            time.sleep(0.5)
    result["after"] = after
    result["unit_adapted"] = sorted(adapted)
    ok = all(v == 0 for v in (enable_rc[u]["rc"] for u in UNITS)) and all(
        after.get(u) == "active" for u in UNITS)
    result["result"] = "BLACKBOX_ENABLED" if ok else "BLACKBOX_NEEDS_REVIEW"
    if not ok:
        result["next"] = ["inspect enable_rc/after; rollback: bash %s" % ROLLBACK]
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    main()
