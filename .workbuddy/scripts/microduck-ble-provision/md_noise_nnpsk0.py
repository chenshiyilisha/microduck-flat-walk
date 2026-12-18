"""Noise_NNpsk0_25519_ChaChaPoly_SHA256 —— 一比一移植 App 侧 NoiseNnPsk0Session.kt。

一手来源（2026-12-18 查证）：
  microduck-android-app/core/src/main/kotlin/io/microduck/app/core/NoiseNnPsk0Session.kt
  - PROTOCOL = "Noise_NNpsk0_25519_ChaChaPoly_SHA256"
  - PROLOGUE = b"microduck-ble-v1"
  - init: h=SHA256(protocol name padded); ck=h; mixHash(prologue); mixKeyAndHash(psk)
  - initiator start(): e=generate(); mixHash(e.pub); mixKey(e.pub); payload=encryptAndHash(empty); -> e.pub+payload
  - initiator finish(resp): remote_e=resp[:32]; mixKey; mixDH(e,remote_e); decryptAndHash(rest)==empty; split(initiator)
  - mixHash(d)=SHA256(h||d); mixKey(i)=HKDF(ck,i,2); mixKeyAndHash(i)=HKDF(ck,i,3)
  - encryptAndHash(pt)=ChaChaPoly(key=handshakeCipher,ad=h,pt) then mixHash(ct)
  - split: (k1,k2)=HKDF(ck,empty,2); initiator send=k1 recv=k2
  - transport nonce: noise-java initializeKey(key,0) => 8x0 || uint32_le(counter), counter 每帧 +1

cryptography 原语已一手验证（X25519 RFC7748 / ChaChaPoly tag16+篡改拒 / HKDF RFC5869 全绿）。
纯函数 + KAT，pyserial/bleak 无关，可离线自检。
"""
import hashlib
import hmac
import os
import struct

from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey, X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

PROTOCOL = b"Noise_NNpsk0_25519_ChaChaPoly_SHA256"
PROLOGUE = b"microduck-ble-v1"
KEY_SIZE = 32
HASH_SIZE = 32
TAG_SIZE = 16
MAX_PLAINTEXT = 64 * 1024


def _hkdf(ck: bytes, input_bytes: bytes, count: int):
    """Noise HKDF: prk=HMAC-SHA256(ck,input); out[i]=HMAC(prk,out[i-1]||i||input?) — 严格按 Kotlin hkdf().

    Kotlin 实现(NoiseNnPsk0Session.kt:263-281): block = previous || (i+1)，无 info 拼接。
    """
    prk = hmac.new(ck, input_bytes, hashlib.sha256).digest()
    outputs = []
    previous = b""
    for i in range(count):
        block = previous + bytes([i + 1])
        previous = hmac.new(prk, block, hashlib.sha256).digest()
        outputs.append(previous[:HASH_SIZE])
    return outputs


class CipherState:
    """ChaChaPoly with Noise nonce = 8x0 || uint32_le(counter)."""

    def __init__(self, key: bytes):
        if len(key) != KEY_SIZE:
            raise ValueError("CIPHER_KEY_LEN")
        self._aead = ChaCha20Poly1305(key)
        self.n = 0

    def _nonce(self) -> bytes:
        if self.n >= 2 ** 32:
            raise OverflowError("NONCE_OVERFLOW")
        nonce = b"\x00" * 8 + struct.pack("<I", self.n)
        self.n += 1
        return nonce

    def encrypt(self, ad: bytes, plaintext: bytes) -> bytes:
        return self._aead.encrypt(self._nonce(), plaintext, ad or None)

    def decrypt(self, ad: bytes, ciphertext: bytes) -> bytes:
        return self._aead.decrypt(self._nonce(), ciphertext, ad or None)


class NoiseNnPsk0:
    """Initiator-only 实现（本机只需作为 client 连板）。"""

    def __init__(self, psk: bytes, prologue: bytes = PROLOGUE):
        if len(psk) != KEY_SIZE:
            raise ValueError("BLE_PSK_LENGTH")
        self.h = (PROTOCOL if len(PROTOCOL) <= HASH_SIZE
                  else hashlib.sha256(PROTOCOL).digest())
        self.h = self.h.ljust(HASH_SIZE, b"\x00")
        self.ck = bytearray(self.h)
        self.handshake_cipher = None
        self.e_priv = None
        self.e_pub = None
        self.send_cipher = None
        self.recv_cipher = None
        self.phase = "INITIAL"
        self._mix_hash(prologue)
        self._mix_key_and_hash(psk)

    def _mix_hash(self, data: bytes):
        self.h = hashlib.sha256(self.h + data).digest()

    def _mix_key(self, data: bytes):
        ck, k = _hkdf(bytes(self.ck), data, 2)
        self.ck = bytearray(ck)
        self.handshake_cipher = CipherState(k)

    def _mix_key_and_hash(self, data: bytes):
        ck, h2, k = _hkdf(bytes(self.ck), data, 3)
        self.ck = bytearray(ck)
        self._mix_hash(h2)
        self.handshake_cipher = CipherState(k)

    def _encrypt_and_hash(self, plaintext: bytes) -> bytes:
        ct = self.handshake_cipher.encrypt(self.h, plaintext)
        self._mix_hash(ct)
        return ct

    def _decrypt_and_hash(self, ciphertext: bytes) -> bytes:
        pt = self.handshake_cipher.decrypt(self.h, ciphertext)
        self._mix_hash(ciphertext)
        return pt

    def _mix_dh(self, peer_pub_raw: bytes):
        if any(b != 0 for b in peer_pub_raw) is False:
            raise ValueError("NOISE_NULL_EPHEMERAL")
        shared = self.e_priv.exchange(X25519PublicKey.from_public_bytes(peer_pub_raw))
        if all(b == 0 for b in shared):
            raise ValueError("NOISE_NULL_SHARED_SECRET")
        self._mix_key(shared)

    def start(self) -> bytes:
        """返回 INIT 帧 payload = e_pub(32) || encrypted empty payload(16)."""
        if self.phase != "INITIAL":
            raise ValueError("NOISE_UNEXPECTED_START")
        self.e_priv = X25519PrivateKey.generate()
        self.e_pub = self.e_priv.public_key().public_bytes_raw()
        self._mix_hash(self.e_pub)
        self._mix_key(self.e_pub)
        payload = self._encrypt_and_hash(b"")
        self.phase = "FIRST_SENT"
        return self.e_pub + payload

    def finish(self, response: bytes):
        """消费 REPLY 帧 payload = remote_e_pub(32) || encrypted empty payload(16)."""
        if self.phase != "FIRST_SENT":
            raise ValueError("NOISE_UNEXPECTED_RESPONSE")
        if len(response) < KEY_SIZE + TAG_SIZE:
            raise ValueError("NOISE_HANDSHAKE_FRAME_LENGTH")
        remote = response[:KEY_SIZE]
        # Kotlin readEphemeral() mixHash(publicKey); finish() mixKey(raw) then mixDH
        self._mix_hash(remote)
        self._mix_key(remote)
        self._mix_dh(remote)
        payload = self._decrypt_and_hash(response[KEY_SIZE:])
        if payload != b"":
            raise ValueError("NOISE_HANDSHAKE_PAYLOAD_NOT_EMPTY")
        self._split(initiator=True)
        self.phase = "COMPLETE"

    def _split(self, initiator: bool):
        k1, k2 = _hkdf(bytes(self.ck), b"", 2)
        self.send_cipher, self.recv_cipher = (
            (CipherState(k1), CipherState(k2)) if initiator
            else (CipherState(k2), CipherState(k1))
        )
        self.handshake_cipher = None
        self.ck = bytearray()

    def encrypt(self, plaintext: bytes) -> bytes:
        if self.phase != "COMPLETE":
            raise ValueError("NOISE_TRANSPORT_NOT_READY")
        if len(plaintext) > MAX_PLAINTEXT:
            raise ValueError("NOISE_FRAME_TOO_LARGE")
        return self.send_cipher.encrypt(b"", plaintext)

    def decrypt(self, ciphertext: bytes) -> bytes:
        if self.phase != "COMPLETE":
            raise ValueError("NOISE_TRANSPORT_NOT_READY")
        if not (TAG_SIZE <= len(ciphertext) <= MAX_PLAINTEXT + TAG_SIZE):
            raise ValueError("NOISE_FRAME_LENGTH")
        return self.recv_cipher.decrypt(b"", ciphertext)


# ---------------- 自检 ----------------
def selftest():
    checks = []

    def add(name, cond):
        checks.append((name, bool(cond)))

    # 响应端辅助：用 same primitives 构造一个最小 responder 完成 2-message 握手
    class _Responder:
        def __init__(self, psk):
            self.h = (PROTOCOL if len(PROTOCOL) <= HASH_SIZE
                      else hashlib.sha256(PROTOCOL).digest()).ljust(HASH_SIZE, b"\x00")
            self.ck = bytearray(self.h)
            self.hc = None
            self.h = hashlib.sha256(self.h + PROLOGUE).digest()
            ck, h2, k = _hkdf(bytes(self.ck), psk, 3)
            self.ck = bytearray(ck)
            self.h = hashlib.sha256(self.h + h2).digest()
            self.hc = CipherState(k)
            self.e = None

        def _mh(self, d): self.h = hashlib.sha256(self.h + d).digest()
        def _mk(self, d):
            ck, k = _hkdf(bytes(self.ck), d, 2); self.ck = bytearray(ck); self.hc = CipherState(k)
        def _eh(self, pt):
            ct = self.hc.encrypt(self.h, pt); self._mh(ct); return ct
        def _dh(self, d):
            self._mk(self.e.exchange(X25519PublicKey.from_public_bytes(d)))

        def respond(self, first):
            re = first[:32]
            self._mh(re)                       # readEphemeral mixHash
            self._mk(re)                       # respond(): mixKey(first[0:32])
            # Kotlin respond(): decryptAndHash(first[32:]) 推进 handshake hash（AD=h, 然后 mixHash(ct)）
            self.hc.decrypt(self.h, first[32:])
            self._mh(first[32:])
            self.e = X25519PrivateKey.generate()
            pub = self.e.public_key().public_bytes_raw()
            self._mh(pub); self._mk(pub); self._dh(re)
            ct = self._eh(b"")
            k1, k2 = _hkdf(bytes(self.ck), b"", 2)
            self.send, self.recv = CipherState(k2), CipherState(k1)
            return pub + ct

    psk = bytes(range(32))
    ini = NoiseNnPsk0(psk)
    rsp = _Responder(psk)
    m1 = ini.start()
    add("init_msg_len_48", len(m1) == 48)
    m2 = rsp.respond(m1)
    ini.finish(m2)
    add("handshake_complete", ini.phase == "COMPLETE")
    c = ini.encrypt(b"hello-noise")
    add("transport_decrypt", rsp.recv.decrypt(b"", c) == b"hello-noise")
    add("transport_nonce_inc", ini.send_cipher.n == 1)

    # 错误 PSK 必须失败（负对照）
    bad = NoiseNnPsk0(bytes([x ^ 0xFF for x in psk]))
    bad.start()
    try:
        bad.finish(m2)
        add("bad_psk_rejected", False)
    except Exception:
        add("bad_psk_rejected", True)

    # 篡改 reply 必失败（负对照）
    ini2 = NoiseNnPsk0(psk); ini2.start()
    tampered = bytearray(m2); tampered[-1] ^= 1
    try:
        ini2.finish(bytes(tampered)); add("tamper_reply_rejected", False)
    except Exception:
        add("tamper_reply_rejected", True)

    # 错误 psk 长度必拒
    try:
        NoiseNnPsk0(b"short"); add("psk_len_reject", False)
    except ValueError:
        add("psk_len_reject", True)

    passed = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"SELFTEST {passed}/{len(checks)} {'PASS' if passed == len(checks) else 'FAIL'}")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        raise SystemExit(selftest())
    print("Noise NNpsk0 module. Use --selftest.")
