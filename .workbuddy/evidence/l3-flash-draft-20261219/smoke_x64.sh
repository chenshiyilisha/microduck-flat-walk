#!/usr/bin/env bash
# L3 worker 草案 x64 wav 零回归冒烟（离线，零板写）
# 复用 compile_verify.sh 已建好的 BUILD 目录（src/main.rs 已是草案）。
set -uo pipefail
BUILD="$HOME/l3-worker-build-20261219"
export PATH="$HOME/.cargo/bin:$PATH"
cd "$BUILD"

echo "=== 1) x64 compile (draft main.rs) ==="
sha256sum src/main.rs
bash build_kws_worker.sh x86_64 2>&1 | tail -6
RC=${PIPESTATUS[0]}
echo "X64_COMPILE_RC=$RC"
[ "$RC" -eq 0 ] || exit "$RC"

echo "=== 2) silence wav -> expect KWS_NONE (zero false wake) ==="
BIN="$BUILD/target/release/md-kws-worker"
OUT=$(timeout 30 "$BIN" --model model --keywords keywords.txt --wav test_silence.wav 2>&1)
echo "STDOUT_STDERR:"
echo "$OUT"
echo "$OUT" | grep -q '"event":"KWS_NONE"' && echo "SMOKE_NONE_OK" || echo "SMOKE_NONE_FAIL"
echo "$OUT" | grep -q 'KWS_HIT' && echo "FALSE_WAKE_DETECTED" || echo "NO_FALSE_WAKE"

echo "=== 3) noise wav -> decode runs (no crash) ==="
OUT2=$(timeout 30 "$BIN" --model model --keywords keywords.txt --wav test_noise.wav 2>&1)
echo "NOISE_OUT:"
echo "$OUT2" | head -5
echo "SMOKE_DONE"
