#!/bin/sh
# macOS용 하이웍스 연결. Python이 없어도 되며 관리자 권한을 쓰지 않는다.
# 전용 Python을 ~/.hiworks-chatgpt-mcp 안에만 두고, 고정한 SHA-256과 다르면 실행하지 않는다.
set -eu

release=20261215
version=3.13.18
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64)
    target=aarch64-apple-darwin
    sha256=d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8 ;;
  Darwin-x86_64)
    target=x86_64-apple-darwin
    sha256=f42a1c210e73a27dcbecb5bafc0ef6733b5d9f2606c73fc714ecef3e3428cfc0 ;;
  *) echo "이 파일은 macOS용입니다. Windows에서는 connect.cmd를 실행하세요." >&2; exit 1 ;;
esac

here=$(cd "$(dirname "$0")" && pwd)
data="$HOME/.hiworks-chatgpt-mcp"
python="$data/python/bin/python3"
build="$version+$release-$target"

if [ ! -x "$python" ] || [ "$(cat "$data/python/build.txt" 2>/dev/null)" != "$build" ]; then
  echo "연결에 필요한 Python을 내려받습니다(처음 한 번, 약 20MB)."
  mkdir -p "$data"
  work=$(mktemp -d "$data/download.XXXXXX")
  trap 'rm -rf "$work"' EXIT
  curl -fL --proto '=https' --retry 3 --progress-bar -o "$work/python.tar.gz" \
    "https://github.com/astral-sh/python-build-standalone/releases/download/$release/cpython-$build-install_only_stripped.tar.gz" ||
    { echo "내려받지 못했습니다. 인터넷 연결을 확인하세요." >&2; exit 1; }
  echo "$sha256  $work/python.tar.gz" | shasum -a 256 -c - >/dev/null 2>&1 ||
    { echo "내려받은 파일이 원본과 달라 중단했습니다." >&2; exit 1; }
  tar -xzf "$work/python.tar.gz" -C "$work"
  echo "$build" > "$work/python/build.txt"
  rm -rf "$data/python"
  mv "$work/python" "$data/python"
  rm -rf "$work"
  trap - EXIT
fi

[ $# -gt 0 ] || set -- setup --window
exec "$python" "$here/hiworks_mail_mcp.py" "$@"
