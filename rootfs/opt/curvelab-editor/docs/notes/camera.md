# Camera / zoom

Read for viewport pan, zoom, local view persistence or screen/scene conversion. For sharing a camera, also read `collaboration.md`.

## Ownership

- `public/editor/camera.js`: `CurveLabCamera.create({ svg, readView, writeView, storage, redraw })`.
- Public methods: `apply`, `restore`, `screenToWorld`, `getView`, `setRemoteView`, `panWheel`, `zoomAt`.
- `project/curvelab.html`: `CAMERA WIRING`, `CAMERA ADAPTERS`, wheel/touch gesture routing, `fitView` and compatibility hooks `__cvGetView` / `__cvSetView`.

## Contracts

- Camera bounds are `{x, y, w, h}` in SVG scene units. They are not object geometry.
- `state.view` remains shared lexical state in the editor; extraction is partial, not complete.
- `curvelab.camera` persists browser-local view. Restore after document initialization so defaults cannot overwrite it.
- Shared document snapshots exclude camera bounds. Receiving geometry must not reset the camera.
- Applying a remote camera must update SVG `viewBox`, not just the stored values.
- Zoom around a scene point keeps that point at the same screen position.
- The camera module has no network, geometry or document-history ownership.

## Checks

`npm run test:camera` checks persistence, blocked storage, coordinate conversion, wheel units and anchor-preserving zoom. Browser audit: `node tests/editor-audit.mjs`.

Also check trackpad pan/pinch, reload and different viewport proportions. Live integration needs independent browser identities; see `collaboration.md`.
