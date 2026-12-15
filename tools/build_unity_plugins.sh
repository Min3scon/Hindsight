#!/usr/bin/env bash
# Build the Unity package's native plugins (the engine's C ABI, native/cabi) into unity/Plugins/ and check that
# each one exports exactly the functions of the cbindgen header, native/cabi/include/hindsight.h.
#
#   bash tools/build_unity_plugins.sh               # build all four into unity/Plugins, then check them
#   bash tools/build_unity_plugins.sh --out DIR     # into DIR instead (same layout), then check them
#   bash tools/build_unity_plugins.sh --check DIR   # only check DIR's plugins (e.g. --check unity/Plugins)
#
#   plugin (under Plugins/)            cargo zigbuild --target                       Unity editor
#   x86_64/hindsight.dll               x86_64-pc-windows-gnu                         Windows x64
#   macOS/x86_64/libhindsight.dylib    x86_64-apple-darwin                           macOS, Intel
#   macOS/arm64/libhindsight.dylib     aarch64-apple-darwin (signed ad hoc by zig)   macOS, Apple Silicon
#   Linux/x86_64/libhindsight.so       x86_64-unknown-linux-gnu.2.17 (glibc 2.17)    Linux x64
#
# macOS gets two thin dylibs, not one universal: the universal one is over the repo's 5 MB file limit.
# Needs Rust with the targets above, cargo-zigbuild and zig (tools/dev_env.sh pins them; found in $HINDSIGHT_TOOLS
# as for build_native.sh, or on PATH), and llvm-objdump for the check ($LLVM_OBJDUMP, on PATH, or rustup's
# llvm-tools component). Plugins are only copied after all four built and passed the check. The .meta files next
# to them (the import settings) are never touched.
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/unity/Plugins"
CHECK=""
TOOLS="${HINDSIGHT_TOOLS:-/home/user/venvs/tools}"
STAGE="${HINDSIGHT_BUILD_DIR:-$ROOT/.tmp/unity-plugins}"
HEADER="$ROOT/native/cabi/include/hindsight.h"

while [ $# -gt 0 ]; do
  case "$1" in
    --out) shift; mkdir -p "$1" && OUT="$(cd "$1" && pwd)" ;;
    --check) shift; CHECK="$1" ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "build_unity_plugins: unknown option $1"; exit 2 ;;
  esac
  shift
done

# cargo zigbuild target|cargo's output folder|file|path under Plugins/
PLUGINS=(
  "x86_64-pc-windows-gnu|x86_64-pc-windows-gnu|hindsight.dll|x86_64/hindsight.dll"
  "x86_64-apple-darwin|x86_64-apple-darwin|libhindsight.dylib|macOS/x86_64/libhindsight.dylib"
  "aarch64-apple-darwin|aarch64-apple-darwin|libhindsight.dylib|macOS/arm64/libhindsight.dylib"
  "x86_64-unknown-linux-gnu.2.17|x86_64-unknown-linux-gnu|libhindsight.so|Linux/x86_64/libhindsight.so"
)

export PATH="$TOOLS/bin:$HOME/.cargo/bin:$PATH"
OBJDUMP="${LLVM_OBJDUMP:-$(command -v llvm-objdump || echo "$(rustc --print sysroot 2>/dev/null)/lib/rustlib/$(rustc -vV 2>/dev/null | sed -n 's/^host: //p')/bin/llvm-objdump")}"

exports() {  # exports FILE: the hs_ functions FILE exports, sorted
  case "$1" in
    *.dll) "$OBJDUMP" -p "$1" ;;
    *.so) "$OBJDUMP" -T "$1" | grep -v '\*UND\*' ;;
    *.dylib) "$OBJDUMP" --macho --exports-trie "$1" ;;
  esac | grep -oE '[[:space:]]_?hs_[a-z0-9_]+$' | sed -E 's/^[[:space:]]_?//' | sort -u
}

check() {  # check DIR: every plugin in DIR exports exactly the header's functions (and arm64 code is signed)
  local want n bad=0 row rel f got
  want="$(grep -vE '^[[:space:]]*/?\*' "$HEADER" | grep -oE '\bhs_[a-z0-9_]+[[:space:]]*\(' | tr -d '( ' | sort -u)"
  n="$(echo "$want" | wc -l | tr -d ' ')"
  [ -x "$OBJDUMP" ] || command -v "$OBJDUMP" >/dev/null || { echo "build_unity_plugins: no llvm-objdump ($OBJDUMP)"; return 1; }
  for row in "${PLUGINS[@]}"; do
    IFS='|' read -r _ _ _ rel <<< "$row"
    f="$1/$rel"
    [ -f "$f" ] || { echo "MISSING $rel"; bad=1; continue; }
    got="$(exports "$f")"
    if [ "$got" = "$want" ]; then echo "ok $rel: the header's $n functions"
    else
      echo "WRONG $rel: < missing, > not in the header"
      diff <(echo "$want") <(echo "$got") | grep '^[<>]'; bad=1
    fi
    if [[ "$rel" == */arm64/* ]] && ! "$OBJDUMP" --macho --private-headers "$f" | grep -q LC_CODE_SIGNATURE; then
      echo "WRONG $rel: not signed, Apple Silicon will not load it"; bad=1
    fi
  done
  return $bad
}

if [ -n "$CHECK" ]; then check "$CHECK"; exit $?; fi

command -v cargo-zigbuild >/dev/null || { echo "build_unity_plugins: cargo-zigbuild not found (run tools/dev_env.sh)"; exit 1; }
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$STAGE/target}"
rm -rf "$STAGE/plugins"; mkdir -p "$STAGE/plugins"
cd "$ROOT/native" || exit 1
for row in "${PLUGINS[@]}"; do
  IFS='|' read -r target dir file rel <<< "$row"
  echo "build_unity_plugins: $target"
  rustup target list --installed 2>/dev/null | grep -qx "$dir" || rustup target add "$dir" >/dev/null 2>&1
  if ! cargo zigbuild --release --package hindsight_cabi --target "$target" > "$STAGE/$dir.log" 2>&1; then
    tail -15 "$STAGE/$dir.log"; echo "build_unity_plugins: FAILED $target, nothing copied"; exit 1
  fi
  mkdir -p "$(dirname "$STAGE/plugins/$rel")"
  cp "$CARGO_TARGET_DIR/$dir/release/$file" "$STAGE/plugins/$rel"
done
check "$STAGE/plugins" || { echo "build_unity_plugins: the check failed, nothing copied"; exit 1; }
for row in "${PLUGINS[@]}"; do
  IFS='|' read -r _ _ _ rel <<< "$row"
  mkdir -p "$(dirname "$OUT/$rel")"; cp "$STAGE/plugins/$rel" "$OUT/$rel"
  ls -l "$OUT/$rel"
done
echo "build_unity_plugins: done, four plugins in $OUT"
