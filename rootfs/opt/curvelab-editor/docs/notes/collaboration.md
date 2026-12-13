# Collaboration / Live

Read for shared geometry, presenter camera, remote cursors and peer presence. Camera implementation: `camera.md`; selection behavior: `selection.md`.

## Ownership

- `public/presence.js`: `animateCamera`, `applyRemoteView`, `paintCursors`, Live controls and heartbeats.
- `server/presence.ts`: peer state and presenter lease.
- `server/main.ts`: `/api/presence*`, `/api/scene*` and `/api/watch` transport.
- `project/curvelab.html`: `sceneSnapshot`, `writeAutosave`, `loadRemoteScene`, `applySnapshot`.

## Current behavior

- Object edits are shared independently of Live.
- Live presents one peer's camera and cursor. Following must not revoke object editing.
- Cursor positions are SVG scene coordinates. Convert through `getScreenCTM()` and its inverse, not viewport percentages.
- The presenter publishes camera changes up to 25 Hz; viewers interpolate using animation frames.
- Runtime scene is `data/scene-live.json`. Freeze payloads before asynchronous saves.
- Publish final geometry when a changing gesture ends; long resize gestures must not leave viewers with an intermediate size.
- Do not apply foreign scene state during local gestures or overwrite edits made during a startup request. Foreign updates clear stale local history.
- `/api/scene/lead` author metadata and `/api/presence/take` presenter leases are distinct existing mechanisms; do not casually merge them.
- Remote selection is not a separate polished presence feature; do not assume snapshots implement independent colored selections.

## Checks

`node tests/editor-audit.mjs` covers scene reception and final resize publication. Manually check two clients, camera release, cursor alignment and simultaneous object edits.

Two ordinary windows on one origin share the presence ID in localStorage. Use different browsers or isolated browser contexts for distinct participants. A portrait viewport is useful, but real touch devices and network latency still need testing.
