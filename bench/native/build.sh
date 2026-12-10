#!/bin/sh
set -eu
cd "$(dirname "$0")"
: "${CC:?Set CC to the Android NDK r27d aarch64-linux-android26-clang executable}"
: "${GENIEX_LIB_DIR:?Set GENIEX_LIB_DIR to the directory containing arm64 libgeniex.so from SDK 0.10.0}"
: "${LLAMA_SRC:?Set LLAMA_SRC to llama.cpp commit 19cce6919992fdffd92e0ac152caaf1e2b8f254e}"
test "$(git -C "$LLAMA_SRC" rev-parse HEAD)" = 19cce6919992fdffd92e0ac152caaf1e2b8f254e
mkdir -p build
"$CC" -O2 -std=c11 -D_GNU_SOURCE -D_POSIX_C_SOURCE=200809L -Iinclude -Isrc \
  src/benchmark.c src/options.c src/report.c src/resolve.c src/run.c src/stats.c src/util.c \
  -L"$GENIEX_LIB_DIR" -lgeniex -lm -ldl -Wl,-z,max-page-size=16384 -o build/geniex-bench
"$CC" -O2 -std=c11 -I"$LLAMA_SRC/tools/mtmd" -I"$LLAMA_SRC/include" -I"$LLAMA_SRC/ggml/include" -Wl,-z,max-page-size=16384 -shared -fPIC mtmd_warmup_config.c -ldl -o build/libmtmd_warmup_config.so
