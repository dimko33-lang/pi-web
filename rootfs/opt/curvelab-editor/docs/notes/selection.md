# Selection / hover / object identity

Read for contour picking, previews, selection frames, handles or the wrong object being transformed.

## Ownership

- `public/editor/selection-hover.js`: disposable SVG hover preview; never changes the document.
- `project/curvelab.html`: `selectionPreviewTarget`, `hitObjectByOutline`, `objectById`, `allocateObjectId`, pointer handlers and `outline-body` hit paths.

## Contracts

- Preview the object that the same click will select. Explicit body targets take precedence; editing handles suppress contour fallback.
- Unfilled circles, ellipses and rectangles use contour hit zones, not transparent interiors. Filled bodies retain interior picking.
- Direct body hit strokes are 12 screen pixels wide with `non-scaling-stroke`. Outline fallback uses the existing tolerance; do not silently change selection ranking.
- Curves, corners and formulas have explicit `outline-body` paths; links have their own selection path.
- Hover overlays are noninteractive and transient. Preserve transforms; never serialize them or add undo steps.
- Hidden geometry must not have live hit targets.
- IDs must be unique across object collections and links. `allocateObjectId` scans existing IDs even if `nextId` is stale.

## Diagnostic trap

Identical code can behave differently on damaged scene data. Duplicate IDs can make curve control handles work while the selection frame transforms an ellipse: type-specific lookup and global lookup resolve differently.

A local scene with duplicate IDs was repaired separately. Its original provenance was not established. The allocator guard does not automatically repair existing duplicates or prove every incoming payload is validated. Back up before repair; do not guess ambiguous link endpoints.

## Checks

`node tests/editor-audit.mjs`: object allocation with a stale counter, nested ellipse picking, every contour preview/click agreement, hidden-object hit targets and real frame resizing. General geometry checks: `node tests/geometry-regressions.cjs`.
