#!/usr/bin/env bash
# Rebuild the original Anam venv without starting services or loading credentials.
set -euo pipefail
umask 022
home=$(cd -- "$(dirname -- "$0")" && pwd -P)
[[ ! -e $home/venv && ! -L $home/venv ]]
trap 'rm -rf -- "$home/venv"' EXIT
/usr/bin/python3.12 -m venv "$home/venv"
export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
"$home/venv/bin/python" -m pip install -q -r "$home/requirements.lock"
"$home/venv/bin/python" -m pip check
"$home/venv/bin/python" -IB -c 'from anam.types import PersonaConfig, DirectorNotes; import av, scipy.signal; av.Codec("libx264","w"); av.Codec("aac","w")'
trap - EXIT
