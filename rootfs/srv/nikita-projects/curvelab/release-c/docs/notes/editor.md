# Editor / geometry / history

Start here for general editor work, mathematical tools, undo/redo, import/export or scene recovery. Then read only the relevant specialized note: `camera.md`, `selection.md` or `collaboration.md`.

## Ownership

- `project/curvelab.html`: working editor, not a generated artifact. Most geometry, tool routing, document state and history still share an inline script.
- `public/editor/`: the extracted camera and hover modules; do not assume complete modularization.
- `public/loopform.html`: separate monogram studio.

## Search anchors

- History: `snapshotState`, `pushHistory`, `beginGesture`, `endGesture`, `applySnapshot`.
- Scene storage: `sceneSnapshot`, `writeAutosave`, `flushAutosave`, `restoreScene`.
- Geometry transforms: `scaleObjectAround`, `rotatePointAbout`, `remapAngularAnchors`.
- Input: `pointerdown`, `pointermove`, `endDrag`; tool-specific constructors such as `addRect`.
- JSON import and SVG export: locate the current handlers before editing; preserve IDs, flags and user formulas.

## Invariants

- Document snapshots exclude the camera. Freeze asynchronous save payloads.
- A gesture should make one coherent undo step; no-op gestures must not erase redo.
- Publish final changed geometry when a gesture ends.
- Shared scene reception must advance ID allocation and must not overwrite a local gesture or a newer startup edit.
- Do not change mathematics during navigation cleanup or module extraction.
- Rail buttons registered in `TOOL_INFO` use the existing custom hover card only. Remove their native `title` during initialization to avoid a second delayed browser tooltip; retain existing accessible names or use the card title as `aria-label`. Controls without a custom card keep their native tooltips.

## Verification and open issues

`node tests/geometry-regressions.cjs` and `node tests/editor-audit.mjs`. Camera checks are separate: `npm run test:camera`.

`docs/EDITOR-AUDIT.md` and its tests track known geometry issues, including rotated-curve anchors, user-formula translation/vertical scaling and nonuniform transforms of rotated shapes/clothoids. Reproduce on current code; do not assume old findings are still exact or already fixed.

See `../ARCHITECTURE.md` only when adding a tool, extracting a module or changing ownership boundaries.

## Dependent curves

Select a circle, ellipse, regular Bézier or formula to add a normal offset,
rolling trace, evolute, involute or reflection caustic in the inspector. Use
**Select source** to edit the profile, even when it is hidden. JSON stores the
source ID and editable parameters; SVG captures the currently rendered paths.
Start and end are percentages of the source parameter, not percentages of
arc length. Involutes integrate arc length along the chosen interval.

An evolute traces the centres of curvature. A reflection caustic is an
analytically sampled envelope of specular rays from a point at **Light X/Y**
(world coordinates). It does not check occlusion, multiple reflections or
illumination intensity. **Forward rays only** excludes virtual branches.
**Maximum distance** limits the offset along the normal or reflected ray;
branches separated by undefined or out-of-range intervals are not joined.
The **Night Optics** Library scene uses both reflected-ray envelopes and the
other dependent tools; its ground is a filled offset, not editor decoration.

## Editable optical glass

Vespers stores 1,612 independent, detached cubics in `curves`. `glass` is a
one-based slot, separate from the object ID. `theatre.glass: 1` binds those
slots to the compound fills and instanced panes in `glass-curves.js`; absent
slots stay absent. Do not reorder the master construction calls in
`examples/vespers.js` without versioning the bindings and migrating drafts.
Duplicating a span creates an ordinary independent cubic. Removing the
optical layer leaves the original source curves. Unbound older theatre files
remain readable. The first edition's tab draft is available with `&draft=original`.

Use the Curves button (Кривые) for the zero-exposure editing position. Other
exposures and print modes show projections, not extra editable copies. Glass
is painted once in canvas/SVG; the separate hit geometry and handles are
never printed. Analytic caustics, lace, lighting and particle fields remain
procedural. To rebuild the shipped design after deliberate authoring changes,
run `node tests/build-glass.cjs`, `node tests/optics.cjs --write-plates`, then
`npm test`. Do not run these commands against a user's saved scene.
