# Editor code and test index

| Responsibility | Owner | Checks |
| --- | --- | --- |
| Startup, mounted routes and shared scene | `server/main.ts` | `tests/standalone.mjs` |
| Independent access and request origin | `server/editor-auth.ts` | `tests/standalone.mjs` |
| Editor composition, geometry, tools, document undo | `project/curvelab.html` | `tests/geometry-regressions.cjs`, `tests/editor-audit.mjs` |
| Camera, zoom and view persistence | `public/editor/camera.js`, editor camera adapters | `tests/camera.cjs`, editor audit |
| Selection and hover | `public/editor/selection-hover.js`, editor selection adapters | Editor audit |
| Shared document autosave/reception | Editor `sceneSnapshot`, `writeAutosave`, `loadRemoteScene`; server scene routes | Editor audit and standalone browser checks |
| Live camera, peer leases and cursors | `public/presence.js`, `server/presence.ts` | Standalone multi-client checks; manual real-device follow-up |
| Explicit editor export | `server/main.ts` (`GET /api/project/download`) | Standalone test; no scheduled or retained archives |
| Existing monogram studio | `public/loopform.html` | Standalone route/boot smoke test |
| Preserved Skeleton reference, panels and tool slots | `public/shell.html`, `/skeleton/` below the mount | `tests/chrome-browser.mjs` via standalone |
| Common template header and stable navigation | `public/editor/chrome.css`; headers of editor/Skeleton/Loopform | Original dimensions/order/coordinates and right-rail parity at four widths; full navigation cycle |

`data/`, installed dependencies and access keys are runtime state, not portable source. The application has no chat, model catalog, Pi executable or provider credential readers.

Known mathematical limitations remain documented in `EDITOR-AUDIT.md` and printed as OPEN probes by the audit. Extraction does not change or fix them.
