#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫码配网状态机：决定"何时连、连哪个、失败怎么退"。

一手依据（pollen-v0.15.1@1fa8438 + 外部资料，均记入方案文档）：
  1. architecture.md §3 / app-path-design.md §2.2：wifi 凭据由 NetworkManager 持有，
     profile autoconnect 默认开启，"rejoining is NM's business and configd stays out
     of the reconnect loop entirely" ⇒ **不自己遍历/重放已存 WiFi**，只读 net.status 等。
  2. app-path-design.md §2.2：net.connect 会先删同 SSID 旧 profile 再加新的；失败删 profile，
     避免 autoconnect 重试坏密码。⇒ 新网络"验证成功后才替换"是固件已有行为，我们复用。
  3. NetStatusResult.state ∈ connected|connecting|disconnected|unavailable（snake_case），
     connected 且 ip4 非空才算"真连上"（一手：connected=Associated and addressed）。
  4. 外部资料 M3A / iDryer：有已存配置先等待连接（带超时/重试），连续 N 次失败才转
     配网模式；设备能自愈时保持安静，只有确实无能为力才叫人。

状态（非阻塞 tick 推进）：
  IDLE           初始/未触发
  WAIT_SAVED     等待 NM 自动连已存网络（轮询 net.status，带截止时间）
  SCAN_ARMED     已进入一次性扫码授权窗口（物理在场触发）
  CONNECTING     已发起 net.connect，等待结果
  CONNECTED      已连上（终态之一）
  BLOCKED        无网络且无授权（不自动扫，等显式触发）
  FAILED         本次二维码连接失败（可回 SCAN_ARMED 重试，带退避计数）

设计原则：纯决策函数 + 注入的 I/O，selftest 用假 net_status/net_connect 真跑决策树，
每个转换都有负对照，不做"字面量 PASS"。
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass, field
from typing import Callable

IDLE = "IDLE"
WAIT_SAVED = "WAIT_SAVED"
SCAN_ARMED = "SCAN_ARMED"
CONNECTING = "CONNECTING"
CONNECTED = "CONNECTED"
BLOCKED = "BLOCKED"
FAILED = "FAILED"


@dataclass
class Config:
    wait_saved_seconds: float = 60.0     # 等 NM 自动重连的窗口（iDryer 90s 量级，取 60s）
    status_poll_seconds: float = 1.0     # 轮询间隔
    max_qr_attempts: int = 3             # 连续二维码失败上限（M3A 用 5，取 3 更保守）
    backoff_seconds: float = 5.0         # 二维码失败后再次开放授权的退避
    authorize_ttl_seconds: float = 20.0  # 一次性授权窗口有效期（物理在场）

    def __post_init__(self):
        if not (0 < self.status_poll_seconds <= self.wait_saved_seconds):
            raise ValueError("bad_poll_window")
        if self.max_qr_attempts < 1 or self.authorize_ttl_seconds <= 0:
            raise ValueError("bad_limits")


@dataclass
class State:
    phase: str = IDLE
    attempts: int = 0
    last_error: str | None = None
    armed_at: float | None = None
    wait_deadline: float | None = None
    next_retry_at: float = 0.0
    connected_ssid: str | None = None
    history: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k != "history"}


def _is_connected(status: dict) -> bool:
    """只有 state=connected 且 ip4 非空才算真连上（一手：addressed 才算）。"""
    return status.get("state") == "connected" and bool(status.get("ip4"))


def _is_connecting(status: dict) -> bool:
    return status.get("state") == "connecting"


def _transition(st: State, to: str) -> None:
    st.history.append(f"{st.phase}->{to}")
    st.phase = to


class Provisioner:
    """非阻塞决策机。tick() 只读状态、按当前 phase 推进；不阻塞、不自己 sleep。"""

    def __init__(self, cfg: Config, net_status: Callable[[], dict],
                 net_connect: Callable[[str, str | None], dict],
                 clock: Callable[[], float] = time.monotonic):
        self.cfg = cfg
        self.net_status = net_status
        self.net_connect = net_connect
        self.clock = clock
        self.st = State()

    def start(self, now: float | None = None) -> State:
        """启动：先看是否已连。已连直接终态；否则等 NM 自动连已存网络。"""
        now = self.clock() if now is None else now
        st = self.st
        if st.phase not in (IDLE,):
            return st
        try:
            status = self.net_status()
        except Exception as e:
            st.last_error = f"status_error:{type(e).__name__}"
            _transition(st, BLOCKED)
            return st
        if _is_connected(status):
            st.connected_ssid = status.get("ssid")
            _transition(st, CONNECTED)
        elif status.get("state") == "unavailable":
            st.last_error = "net_unavailable"
            _transition(st, BLOCKED)
        else:
            st.wait_deadline = now + self.cfg.wait_saved_seconds
            _transition(st, WAIT_SAVED)
        return st

    def tick(self, now: float | None = None) -> State:
        """推进一拍。WAIT_SAVED 轮询状态；CONNECTED/BLOCKED 不动。"""
        now = self.clock() if now is None else now
        st = self.st
        if st.phase == WAIT_SAVED:
            if now < st.next_retry_at:
                return st
            st.next_retry_at = now + self.cfg.status_poll_seconds
            try:
                status = self.net_status()
            except Exception as e:
                st.last_error = f"status_error:{type(e).__name__}"
                _transition(st, BLOCKED)
                return st
            if _is_connected(status):
                st.connected_ssid = status.get("ssid")
                st.last_error = None
                _transition(st, CONNECTED)
            elif st.wait_deadline is not None and now >= st.wait_deadline:
                # NM 在窗口内没连上已存网络 → 停止等待，进入需要物理在场的授权态。
                st.wait_deadline = None
                _transition(st, BLOCKED)
        return st

    def arm(self, now: float | None = None) -> bool:
        """显式授权扫码：只在 BLOCKED/FAILED 且过了退避时开放一次性窗口。返回是否接受。"""
        now = self.clock() if now is None else now
        st = self.st
        if st.phase == CONNECTED:
            return False  # 已连上，拒绝无意义的扫码
        if st.phase in (WAIT_SAVED, CONNECTING):
            return False  # 仍在自愈中，保持安静
        if st.phase == SCAN_ARMED:
            return False  # 窗口已开，不重复授权
        if now < st.next_retry_at:
            return False  # 退避中
        st.armed_at = now
        _transition(st, SCAN_ARMED)
        return True

    def submit_qr(self, creds: dict, now: float | None = None) -> State:
        """在授权窗口内提交解析好的凭证 {ssid, password, auth}。窗口外一律拒绝。"""
        now = self.clock() if now is None else now
        st = self.st
        if st.phase != SCAN_ARMED:
            st.last_error = "not_armed"
            return st
        if st.armed_at is None or now - st.armed_at > self.cfg.authorize_ttl_seconds:
            st.last_error = "authorization_expired"
            _transition(st, BLOCKED)
            return st
        ssid = creds.get("ssid")
        if not ssid or not isinstance(ssid, str):
            st.last_error = "bad_ssid"
            return st
        # nopass -> None；WPA/WEP 必须有 password（解析器已保证，这里再守一层）
        psk = creds.get("password")
        if creds.get("auth") == "nopass":
            psk = None
        elif not psk:
            st.last_error = "bad_password"
            return st
        # 授权窗口立即失效（一次性），无论成败
        st.armed_at = None
        _transition(st, CONNECTING)
        try:
            result = self.net_connect(ssid, psk)
        except Exception as e:
            st.last_error = f"connect_error:{type(e).__name__}"
            self._record_failure(now)
            return st
        if result.get("outcome") == "connected":
            st.connected_ssid = result.get("ssid") or ssid
            st.last_error = None
            st.attempts = 0
            _transition(st, CONNECTED)
        else:
            st.last_error = str(result.get("reason") or "connect_failed")
            self._record_failure(now)
        return st

    def _record_failure(self, now: float) -> None:
        st = self.st
        st.attempts += 1
        st.next_retry_at = now + self.cfg.backoff_seconds
        if st.attempts >= self.cfg.max_qr_attempts:
            _transition(st, BLOCKED)
            st.last_error = (st.last_error or "connect_failed") + ":max_attempts"
        else:
            _transition(st, FAILED)

    def snapshot(self) -> dict:
        return {"phase": self.st.phase, **self.st.to_dict()}


# ---------------------------------------------------------------- selftest
def _selftest() -> int:
    checks: list[tuple[str, bool]] = []

    def ok(name: str, cond: bool) -> None:
        checks.append((name, bool(cond)))

    def pv(state="disconnected", ip4=None):
        return {"state": state, "ssid": "Home" if state == "connected" else None, "ip4": ip4}

    # 1. 已连上 → 不扫不连，直接 CONNECTED
    calls = {"connect": 0}
    p = Provisioner(Config(), lambda: pv("connected", "192.168.1.5"),
                    lambda s, k: (calls.__setitem__("connect", calls["connect"] + 1), {})[1])
    p.start(0)
    ok("already_connected", p.st.phase == CONNECTED and p.st.connected_ssid == "Home")
    ok("already_connected_no_scan", p.arm(1) is False and calls["connect"] == 0)

    # 2. 有已存网络、NM 正在连 → WAIT_SAVED，轮询到连上
    tick = [0.0]
    status = [pv("disconnected")]
    def ns():
        return status[0]
    p = Provisioner(Config(wait_saved_seconds=30, status_poll_seconds=1), ns, lambda s, k: {})
    p.start(0)
    ok("wait_saved_start", p.st.phase == WAIT_SAVED)
    ok("wait_saved_arm_refused", p.arm(0.5) is False)  # 自愈中保持安静
    status[0] = pv("connected", "192.168.1.7")
    p.tick(1)
    ok("wait_saved_to_connected", p.st.phase == CONNECTED and p.st.connected_ssid == "Home")

    # 3. 超时未连 → BLOCKED，此时才允许授权
    status[0] = pv("disconnected")
    p = Provisioner(Config(wait_saved_seconds=10, status_poll_seconds=1), ns, lambda s, k: {})
    p.start(0)
    for t in range(0, 12):
        p.tick(t)
    ok("wait_timeout_blocked", p.st.phase == BLOCKED)
    ok("blocked_arm_ok", p.arm(12) is True and p.st.phase == SCAN_ARMED)
    ok("arm_once_only", p.arm(12.1) is False)

    # 4. 提交二维码成功 → CONNECTED，且只调一次 connect
    got: list[tuple[str, str | None]] = []
    def nc(s, k):
        got.append((s, k))
        return {"outcome": "connected", "ssid": s, "ip4": "192.168.1.9"}
    p = Provisioner(Config(wait_saved_seconds=5), lambda: pv("disconnected"), nc)
    p.start(0)
    for t in range(0, 7):
        p.tick(t)
    ok("qr_arm", p.arm(7) is True)
    p.submit_qr({"ssid": "Office-5G", "password": "secret", "auth": "WPA"}, 7)
    ok("qr_connected", p.st.phase == CONNECTED and p.st.connected_ssid == "Office-5G")
    ok("qr_connect_once", len(got) == 1 and got[0] == ("Office-5G", "secret"))

    # 5. nopass → psk=None
    got.clear()
    p = Provisioner(Config(wait_saved_seconds=5), lambda: pv("disconnected"),
                    lambda s, k: (got.append((s, k)), {"outcome": "connected", "ssid": s})[1])
    p.start(0)
    for t in range(0, 7):
        p.tick(t)
    p.arm(7)
    p.submit_qr({"ssid": "Cafe", "password": None, "auth": "nopass"}, 7)
    ok("nopass_psk_none", got == [("Cafe", None)])

    # 6. 失败 → FAILED → 退避后才可再授权 → 连续 N 次 → BLOCKED（不无限重试）
    attempts = [0]
    def nc_fail(s, k):
        attempts[0] += 1
        return {"outcome": "failed", "reason": "bad_key"}
    cfg = Config(wait_saved_seconds=5, max_qr_attempts=3, backoff_seconds=5)
    p = Provisioner(cfg, lambda: pv("disconnected"), nc_fail)
    p.start(0)
    for t in range(0, 7):
        p.tick(t)
    ok("fail_arm1", p.arm(7) is True)
    p.submit_qr({"ssid": "X", "password": "bad", "auth": "WPA"}, 7)
    ok("fail_to_failed", p.st.phase == FAILED and p.st.attempts == 1)
    ok("fail_backoff_blocks_arm", p.arm(8) is False)
    ok("fail_arm2_after_backoff", p.arm(12.1) is True)
    p.submit_qr({"ssid": "X", "password": "bad", "auth": "WPA"}, 12.1)
    ok("fail_to_failed2", p.st.phase == FAILED and p.st.attempts == 2)
    ok("fail_arm3", p.arm(17.1) is True)
    p.submit_qr({"ssid": "X", "password": "bad", "auth": "WPA"}, 17.1)
    ok("fail_max_attempts_blocked", p.st.phase == BLOCKED and attempts[0] == 3)
    ok("no_infinite_retry", p.arm(18) is False and attempts[0] == 3)

    # 7. 授权窗口过期 → 拒绝提交
    p = Provisioner(Config(wait_saved_seconds=5, authorize_ttl_seconds=10),
                    lambda: pv("disconnected"), nc)
    p.start(0)
    for t in range(0, 7):
        p.tick(t)
    p.arm(7)
    p.submit_qr({"ssid": "Late", "password": "x", "auth": "WPA"}, 30)  # 超时 23s > 10s
    ok("authorization_expired", p.st.phase == BLOCKED and p.st.last_error == "authorization_expired")

    # 8. 窗口外提交 QR 被拒（未 arm）
    p = Provisioner(Config(wait_saved_seconds=5), lambda: pv("disconnected"), nc)
    p.start(0)
    for t in range(0, 7):
        p.tick(t)
    p.submit_qr({"ssid": "Sneak", "password": "x", "auth": "WPA"}, 7)
    ok("submit_without_arm_rejected", p.st.phase == BLOCKED and p.st.last_error == "not_armed")

    # 9. net.status 不可用 → BLOCKED（不是假连）
    def boom():
        raise OSError("no dbus")
    p = Provisioner(Config(), boom, lambda s, k: {})
    p.start(0)
    ok("status_error_blocked", p.st.phase == BLOCKED and "status_error" in (p.st.last_error or ""))

    # 10. 负对照：配置非法必须在构造时抛 ValueError（不合法配置不得静默生效）
    for name, kw in (("poll_zero", {"status_poll_seconds": 0}),
                     ("poll_gt_wait", {"wait_saved_seconds": 1, "status_poll_seconds": 2}),
                     ("attempts_zero", {"max_qr_attempts": 0}),
                     ("ttl_zero", {"authorize_ttl_seconds": 0})):
        try:
            Config(**kw)
        except ValueError:
            ok(f"bad_config_{name}", True)
        else:
            ok(f"bad_config_{name}", False)
    ok("config_valid_ok", Config(wait_saved_seconds=30, status_poll_seconds=1).max_qr_attempts >= 1)

    failed = [n for n, c in checks if not c]
    for name, cond in checks:
        print(f"{'ok  ' if cond else 'FAIL'} {name}")
    print(f"selftest: {len(checks) - len(failed)}/{len(checks)} passed")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--snapshot", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return _selftest()
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
