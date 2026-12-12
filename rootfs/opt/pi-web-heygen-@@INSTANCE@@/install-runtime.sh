#!/usr/bin/env bash
# Rebuild the old renderer's venv from Save. Does not install a key or start units.
set -euo pipefail
umask 022
home=$(cd -- "$(dirname -- "$0")" && pwd -P)
[[ $(uname -m) == x86_64 && -x /usr/bin/ffmpeg && -x /usr/bin/ffprobe ]]
[[ ! -e $home/venv && ! -L $home/venv ]]
/usr/bin/ffmpeg -hide_banner -encoders 2>/dev/null | awk '$2=="libx264" {v=1} $2=="aac" {a=1} END{exit !(v&&a)}'
/usr/bin/python3.12 -m venv "$home/venv"
trap 'rm -rf -- "$home/venv"' EXIT
export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
"$home/venv/bin/python" -m pip install --only-binary=:all: --require-hashes -r "$home/requirements.lock"
"$home/venv/bin/python" -m pip check
"$home/venv/bin/python" -IB -c 'import av, numpy, scipy.signal'
trap - EXIT
