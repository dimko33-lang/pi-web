#!/usr/bin/env bash
# Recreate only the Python and Chromium dependencies for the existing web worker.
set -euo pipefail
umask 022
[[ $EUID -eq 0 ]] || { echo 'Run as root.' >&2; exit 1; }
e=$(cd -- "$(dirname -- "$0")" && pwd -P)
case $# in
  0) venv=/opt/nikita-web-venv; browsers=/opt/nikita-web-browsers
     if systemctl is-active --quiet nikita-web.service; then
       echo 'Stop nikita-web.service before updating its live dependencies.' >&2; exit 1
     fi ;;
  2) [[ $1 == --stage ]] || exit 2
     dest=$(realpath -e -- "$2"); [[ -d "$dest" && "$dest" != / ]]
     venv="$dest/venv"; browsers="$dest/browsers"
     [[ ! -e "$venv" && ! -L "$venv" && ! -e "$browsers" && ! -L "$browsers" ]] ;;
  *) echo "Usage: $0 [--stage EMPTY_DIRECTORY]" >&2; exit 2 ;;
esac
# libatomic is required by the Playwright driver before it can compute apt dependencies.
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends python3-venv libatomic1 nftables acl ca-certificates
/usr/bin/python3 -m venv "$venv"
"$venv/bin/python" -IB -m pip --disable-pip-version-check install --no-deps -r "$e/requirements.lock"
"$venv/bin/python" -IB -m pip check
export PLAYWRIGHT_BROWSERS_PATH="$browsers"
"$venv/bin/python" -IB -m playwright install --with-deps chromium
"$venv/bin/python" -IB - <<'PY'
from pathlib import Path
from playwright.sync_api import sync_playwright
with sync_playwright() as driver:
    assert Path(driver.chromium.executable_path).is_file()
    browser = driver.chromium.launch(headless=True)
    page = browser.new_page()
    page.set_content('<title>Nikita Chromium self-test</title><p>Offline fixture</p>')
    assert page.title() == 'Nikita Chromium self-test'
    assert page.screenshot(type='jpeg').startswith(b'\xff\xd8')
    browser.close()
print('Locked Chromium HTTP-independent renderer ready.')
PY
