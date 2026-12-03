#!/usr/bin/python3 -IB
"""Installer-local apt-get wrapper: retry only real lock contention."""
import os
import re
import subprocess
import sys
import time

LOCK_WAIT = 300
LOCKED = re.compile(
    rb'^E: Could not get lock (?:/var/lib/dpkg/lock(?:-frontend)?|/var/lib/apt/lists/lock|/var/cache/apt/archives/lock)'
    rb'(?:\. It is held by process [0-9]+| - open \(11: Resource temporarily unavailable\))', re.M,
)


def apt_get(args, wait=LOCK_WAIT):
    deadline = None
    while True:
        result = subprocess.run(['/usr/bin/apt-get', '-o', 'DPkg::Lock::Timeout=0', *args],
                                stderr=subprocess.PIPE, env={**os.environ, 'LC_ALL': 'C'})
        if result.returncode != 100 or not LOCKED.search(result.stderr):
            sys.stderr.buffer.write(result.stderr)
            return result.returncode
        if deadline is None:
            sys.stderr.buffer.write(result.stderr)
            print(f'APT is busy; waiting up to {wait} seconds for the lock.', file=sys.stderr, flush=True)
            deadline = time.monotonic() + wait
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            print('Timed out waiting for the APT lock; retry the same installer after the package manager finishes.',
                  file=sys.stderr, flush=True)
            return result.returncode
        time.sleep(min(2, remaining))


if __name__ == '__main__':
    sys.exit(apt_get(sys.argv[1:]))
