#!/usr/bin/env bash
# L3 worker_client_main.rs 草案交叉编译验证（离线、零板写）
# 在 WSL Linux 文件系统内独立编译，不污染原证据项目。
set -uo pipefail

SRC="/mnt/e/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/kws-worker-src"
DRAFT="/mnt/e/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/l3-flash-draft-20261219/worker_client_main.rs"
BUILD="$HOME/l3-worker-build-20261219"
LOG="$HOME/l3-worker-build-20261219/compile_aarch64.log"

echo "=== 1) prepare build dir (Linux FS) ==="
rm -rf "$BUILD"
mkdir -p "$BUILD"
cp -a "$SRC/." "$BUILD/"
echo "copied. target size: $(du -sh "$BUILD/target" 2>/dev/null | cut -f1)"

echo "=== 2) replace src/main.rs with draft ==="
cp "$DRAFT" "$BUILD/src/main.rs"
echo "draft src sha256:"
sha256sum "$BUILD/src/main.rs"
# 删除复制来的旧产物，强制真编译（否则旧二进制会被误判为成功）
rm -f "$BUILD/target/aarch64-unknown-linux-gnu/release/md-kws-worker"

echo "=== 3) aarch64 cross compile ==="
export PATH="$HOME/.cargo/bin:$PATH"
which cargo && cargo --version
cd "$BUILD"
bash build_kws_worker.sh aarch64 2>&1 | tee "$LOG"
RC=${PIPESTATUS[0]}
echo "=== COMPILE_RC=$RC ==="

echo "=== 4) artifact ==="
BIN="$BUILD/target/aarch64-unknown-linux-gnu/release/md-kws-worker"
if [ -x "$BIN" ]; then
  ls -la "$BIN"
  sha256sum "$BIN"
  file "$BIN"
  echo "ARTIFACT_OK"
else
  echo "ARTIFACT_MISSING"
fi
exit "$RC"
