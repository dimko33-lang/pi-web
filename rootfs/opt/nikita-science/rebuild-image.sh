#!/usr/bin/env bash
# Restore/install only. Never change the worker configuration, limits, or service state.
set -euo pipefail
umask 077
if (( EUID != 0 || $# != 0 )); then
  echo 'Run as root, without arguments, from the reviewed science source directory.' >&2
  exit 2
fi
base=$(cd -- "$(dirname -- "$0")" && pwd -P)
if [[ $base == /opt/nikita-science ]] && systemctl is-active --quiet nikita-science.service; then
  echo 'Build before starting nikita-science.service, or use a separate source staging directory.' >&2
  exit 2
fi
scratch=$(mktemp -d)
pending=
cleanup() {
  [[ -z $pending ]] || rm -f -- "$pending"
  rm -rf -- "$scratch"
}
trap cleanup EXIT
mkdir "$scratch/context"
for recipe in Dockerfile requirements.lock; do
  [[ -f $base/$recipe && ! -L $base/$recipe ]]
  install -m 0644 "$base/$recipe" "$scratch/context/$recipe"
done
# Use the fixed base digest and package versions; ignore any image ID from an archive.
/usr/bin/docker build --pull --no-cache --iidfile "$scratch/image-id" "$scratch/context"
built=$(<"$scratch/image-id")
[[ $built =~ ^sha256:[0-9a-f]{64}$ ]]
[[ $(/usr/bin/docker image inspect --format '{{.Id}}' "$built") == "$built" ]]
if [[ $base == /opt/nikita-science ]]; then
  if systemctl is-active --quiet nikita-science.service; then
    echo 'Science started during the build; the pin was not changed.' >&2
    exit 2
  fi
  /usr/bin/docker image tag "$built" nikita-science:locked
fi
pending=$(mktemp "$base/.image-id.XXXXXX")
printf '%s\n' "$built" > "$pending"
chmod 0644 "$pending"
mv -fT -- "$pending" "$base/image-id"
pending=
printf 'Verified local science image: %s\n' "$built"
