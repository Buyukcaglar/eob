# Oblique automap: implementation and visual study

2026-12-03; zoom and path-readability follow-ups through 2026-12-04; merged into `main` 2026-12-15 from `codex/pseudo-3d-automap`.

Status: implemented and released in v1.3.0, after the owner's review of the forest study and correction of its floor.
The earlier design discussion below is retained as context; the implemented behavior is described first.

## Implemented behavior

| Control (map open) | Action |
|---|---|
| T | Switch plain / oblique; plain remains the default when no preference exists |
| Q / E | Rotate oblique counterclockwise / clockwise, in 90-degree steps |
| PgUp / PgDn | Zoom around the viewport centre |
| Mouse wheel | Zoom around the floor point under the pointer |
| Arrow keys / Home | Pan along the rotated map axes / return to the party |
| F1 | Show controls; Esc closes help without closing the map |
| Tab / Esc | Close the map |

Existing layers, level browsing, notes, hover details and debug tools remain available. Letter keys continue
to enter text while editing a note. Party direction, doors, features, items and note positions follow the
projection; mouse picking follows the same transformed surfaces and gives foreground symbols priority.

The oblique cutaway keeps the central 60% of each known floor tile clear in every rotation. Rear forest faces
are .32 cells high, masonry .28, foreground faces .12, and partitions between floor cells .10. A subtle contact
edge locates each known wall at ground level. This prevents the original .72-high tree faces from obscuring a
whole tile of depth; the original art is still cropped upright at its original texel density.

A ground-aligned outline locates the party's tile. A dimmer outline and small chevron identify exactly one
verified open tile ahead. Both render before walls and feature markers, so they cannot be painted over a wall
face. The cue requires explored faces on both sides of the connection and excludes closed doors, walls, unknown
illusion passages, pits and known damage tiles. It describes an open step, not guaranteed safety from hidden
triggers. Small map scales suppress these extra strokes. The header now explicitly distinguishes Party and
Hover coordinates; narrow windows prioritize Party.

Both styles start zooming from the displayed scale. Fractional camera coordinates keep the anchor stable across
zoom steps, including when a plain-map axis grows beyond the viewport. Zooming out stops at the fitted scale
without recentering; Home deliberately centres on the party. The zoom ceiling allows at least four times the
fitted scale, so zoom-in remains useful on large windows. Keyboard and wheel zoom share these bounds.

The full map and live side panel share the selected style and rotation. Oblique fit uses discovered cells only,
or relevant level content when explicitly revealing/peeking. Only known faces beside known floor are emitted;
unknown topology must not influence their caps. The existing plain drawing path is retained, with a new header
hint. No gameplay coordinates are rotated or changed.

`<savedir>/automap/view.cfg` stores the game ID, selected style and rotation. Discovery and notes retain the
existing `slot_NN.map` format, and the game's own saves are untouched. Oblique PNG exports fit the displayed
level into 1024x768; plain exports retain their original dimensions.

`materials.c` decodes the player's original EOB1/2 VCN/VMP/PAL and EOB3 VFX resources in memory, with bounded
input/decompression and missing-material fallback. EOB1/2 raw-wall mappings and effective palette identity now
belong to each loaded level. EOB3 uses its live wall resource ID or an ID observed earlier in this game session;
an unobserved browsed level uses neutral colors rather than borrowing another area's material.

The forest uses original tree faces and the original brown dirt/green-fleck ground strip at x16,y104,144x16.
Ground samples are mirrored continuously in world coordinates at 64 texels per cell, with no global cell grid
or random green placeholder pattern. A short foreground wall crops the upright source image; it does
not squeeze the whole image vertically. Forest walls have no masonry cap.

This is still a visual adaptation of painted first-person artwork, not recovered overhead assets. Ground
perspective is approximated; buttons, levers, niches and doors retain semantic markers. Ordinary decorations
use the artwork in the normal oblique view; high contrast retains their markers. This avoids a field of bright
squares over EOB3's trees. EOB3's existing door-state classification and file-derived geometry for noncurrent
levels are not replaced by a new simulation.

## Validation commands

```
python -I tools/port/build.py eob
python -I tests/unit/test_automap_materials.py
python -I tests/unit/test_automap_oblique.py
python -I tests/unit/test_automap_interaction.py
python -I tools/inspect/levels.py
python -I tools/inspect/automap_oblique_ui.py --plain
```

The integration script checks both styles, four orientations and reversible turns, picking and notes,
high contrast, small windows, panels, exports, help and persisted preferences in a fresh process. It compares
plain map bodies to preserved screenshots whose full hashes matched the existing goldens; the changed header
hint is excluded from that comparison. It does not silently replace golden hashes.

The native test-only automap loops now render both styles and rotate forward/backward. Targeted EOB1/EOB2
oracle-state and EOB3 VM-trace checks with `EOB_AUTOMAP_TEST=5` verify that rendering does not alter game state
or saved game files. Windows is the validation platform for this implementation; no macOS/Linux runtime
validation is claimed.

Before the zoom-positioning correction, the three-game integration run produced 69 screenshots and passed 85
comparisons of existing plain-map bodies. Zoomed/panned plain screenshots now intentionally change because their
camera behaviour is corrected; unzoomed views, exports and panels continue to use the same plain renderer.
All 48 level-model goldens matched. Exercised rendering preserved 52,620 EOB1 oracle-state digests, 104,942 EOB2
digests and 28,233 EOB3 VM-trace lines, with existing save comparisons passing. Local results and screenshots are
under `build/inspect/automap_oblique_ui/`; original plain references remain under
`build/inspect/automap_plain_reference/`.

A pre-readability-change EOB2 FOREST CPU benchmark over 120 warm frames per orientation measured 4.26-5.30 ms/frame for the
1024x768 terrain view and 0.57-0.93 ms/frame for the 256x768 panel. This includes clearing and cached material
lookup, and excludes semantic overlays, SDL upload and game updates. It is not an interactive frame-rate
measurement; actual SDL interaction and throughput have not been measured. Results are in
`build/automap-study/oblique-benchmark.json`.

The zoom regression fixtures exercise production keyboard and mouse input in both styles and all four oblique
orientations, at window sizes through 3840x2160. They cover first zoom from fit, transitions past per-axis fit
thresholds, pointer anchoring, panning before zoom-out, repeated inverse zoom steps and no movement at limits.
The original implementation fails the anchor/scale regressions; the corrected implementation passes them.
All 13 interaction tests pass, including eight zoom cases. The corrected three-game replay run produced 72
screenshots with no failures: 24 unaffected plain views remain pixel-identical, while 61 views following zoom
or pan are explicitly reported as intentional camera changes. Sidecars and party fields remain identical, and
plain exports before and after camera movement match. Results are in `build/inspect/automap_zoom_ui/report.json`.

The 2026-12-04 readability follow-up passes six geometry tests and 16 interaction tests. Geometry checks compare
every rendered pixel in the protected central floor areas with a floor-only reference, covering all rotations,
forest transparency, masonry caps, floor-owned partitions and high contrast. Navigation checks cover all four
party headings by all four view rotations, draw/pick agreement, unknown faces, doors, pits and undiscovered
illusions (including the optional illusion layer). The three-game replay run again passed 72 screenshots, 24
unchanged plain views and the 61 explicitly listed earlier zoom changes. Report:
`build/inspect/automap_readability_ui/report.json`. Matching native before/after forest views are under
`build/automap-study/forest-wall-review/readability-before/` and `readability-after/`.

## Original visual study

The following sections record the initial recommendation and the constraints investigated before integration.

## Recommendation

Prototype a **fixed oblique cutaway map**: a slightly tilted floor plan bounded by low vertical walls.
Put original masonry pixels on those vertical planes. Use restrained, separately designed floor material
and simple palette-matched wall caps. Keep foreground walls especially low and draw navigation markers
after the scene. The result should resemble an opened miniature dungeon while remaining useful as a map.

The key change is the relationship between artwork and surfaces, not just adding height to the old squares.
The original wall images describe upright masonry. Their perspective floor and ceiling images do not describe
overhead surfaces. Changing the camera cannot remove the perspective or baked shading inside those images.

| Direction | Benefits | Costs | Suggested role |
|---|---|---|---|
| Shallow oblique cutaway | Shows original wall material on upright faces; compact; a stable compass; relatively simple picking | Some occlusion; careful wall height and texture sampling needed | First full-map prototype |
| Dimetric/isometric cutaway | Strong miniature-dungeon appearance; two wall directions read clearly | Diamond footprint wastes space in narrow panels; more occlusion and less familiar orientation | Optional later full-map style |
| Flat map with restrained relief | Best overview and narrow-panel readability; simplest interaction | Little room for recognizable wall artwork; limited depth | Keep the existing plain style; consider a subtle panel treatment later |

Avoid free camera orbit, strong perspective, tall opaque walls and party-relative rotation in the first version.
They add complexity without establishing whether the art and map remain readable together.

## What the earlier attempt teaches us

[Phase 6 section 4.5](9a-phase6.md#45-the-textured-style-withdrawn) records the withdrawn implementation:
nearest front-wall images on solid squares, perspective floor images on floors, then wall tops sampled from a
top band with the wall image squeezed onto a south face. It was withdrawn on 2026-11-14.

The new proposal differs in three concrete ways:

1. All surfaces share one geometric projection. Vertical wall faces are generated at exposed boundaries,
   rather than placing one textured raised block on every solid square.
2. A low wall uses a material crop at a consistent scale. It does not squeeze an entire tall wall picture into
   a short strip. Large frames, pillars, niches and doors need separate treatment instead of being tiled as stone.
3. Floors and top caps have their own visual treatment. No wall painting is laid flat, and no perspective
   floor/ceiling background is treated as an overhead texture.

## Art treatment

- Start with EOB1's BRICK masonry. Extract a clean frontal material region, preserve the game's palette and
  pixel character, and map it onto low vertical planes. Crop rather than compress vertically. Original art
  contains baked lighting, so use restrained additional face shading and avoid a second strong lighting model.
- Repeat masonry at a stable world scale across adjacent segments. A crop is not automatically seamless;
  inspect seams and choose material-specific crops instead of assuming every image tiles.
- Use quiet floor colors and sparse pixel variation derived from the level's palette for the first study.
  These are newly designed surfaces, not recovered overhead game textures. An original perspective floor could
  later be rectified only where a known planar region and projection can be established; do not make that a
  prerequisite or assume rectification recovers hidden detail.
- Use flat or lightly varied caps matching the wall material. Never put an entire wall's framing on a cap.
- Keep the original plain/high-contrast map available. At small cell sizes, simplify texture and height rather
  than letting a full-level overview become noisy. Select switching thresholds through actual screenshots.
- Use clear screen-facing party, note, item, stairs and pit markers. Material decoration should not imply an
  interactive button, a secret or a doorway that the map does not know about.

Local sample decodes cover EOB1 BRICK, EOB2 DUNG and EOB3 Mausoleum. These confirm that useful frontal masonry
exists, not that one extraction recipe is correct for every wall set. EOB3's sample in particular contains
architectural framing that needs a deliberate interior crop.
Forest, rubble and other open or irregular environments will need their own treatment; do not turn them all
into masonry enclosures merely because they share a map grid.

## Projection and visibility

A useful initial oblique projection, with map Y increasing south and Z increasing upward, is:

```
screen_x = origin_x + cell_size * (x + 0.35 * y)
screen_y = origin_y + cell_size * (0.72 * y - z)
```

These coefficients are tuning seeds, not approved dimensions. Try wall heights around 0.35-0.55 cells, with
foreground walls reduced to roughly 0.12-0.18. A fixed compass makes the slightly diagonal north direction
explicit. Floor-plane picking inverts the same transform; the formula alone does not identify raised wall faces.

Build geometry from **visible semantic faces**, not only from solid-cell occupancy. Deduplicate shared edges,
keep door orientation, and apply exploration rules before emitting caps, surfaces or shadows. Unknown topology
must not become visible through the shape of a wall top, the opposite side of a wall, or a cast shadow.
Undiscovered illusionary walls must continue to look solid.

For picking, return a floor cell from inverse projection or use a small cell/face ID buffer for raised surfaces.
Define which surface owns a click. Notes, tooltips, debug teleport, arrow keys, Home and scripted mouse movement
must agree with the displayed projection. A decorative overlap must not select the wrong corridor.

## Fit with the current engine

The map is already a 32x32 semantic model with four faces per square. This can remain the source of truth.
The existing CPU ARGB frame can render affine textured triangles/quads; a GPU or a new 3D engine is not required
for an initial experiment. Performance remains to be measured, particularly while the live side panel is open.

| Owning source | Implication |
|---|---|
| `src/automap/model.h`, `AmCell` / `AmLevel` | Raw wall IDs, semantic faces, features and EOB1/2 wall-set names are already available. Add material references without changing gameplay semantics. |
| `src/automap/automap.c`, `Layout`, `draw_level`, `hovered` | Add a separate projected renderer and shared projection/picking helpers. Changing only `draw_cell` is insufficient. Full map, panel and export share drawing. |
| `src/automap/automap.c`, `seen`, `draw_cell` | Preserve seen-cell, seen-face, visited, illusion and layer rules. Apply them before geometry generation. |
| `src/automap/draw.h`, `draw.c` | Filled triangles exist; textured triangle/quad drawing does not. Add clipped affine sampling and deterministic depth handling. |
| `src/automap/am_sdl.c` | Already presents a CPU-generated ARGB image. Cache decoded materials; do not decode assets each frame. |
| `src/automap/eob12.c`, `vmp_now`, `parse_eob1`, `parse_eob2` | Wall-to-view mappings are currently file-global, not retained per `AmLevel`. Store a per-level material mapping so browsing does not borrow another level's mapping. EOB2's skipped palette override also needs verification. |
| `src/inspect/inspect.h`, `InspPos.wallset`; `src/automap/eob3.c` | EOB3 exposes the live wall-set resource ID, but loaded maps use `wallset="-"`. Browsed-level materials need recorded/resolved identity or a plain fallback. |
| `src/automap/eob3.c`, door classification | EOB3 does not currently fill `AmCell.open` like EOB1/2. Do not claim a universally accurate animated door without resolving that state. |

The removed decoder at git revision `0ed7fdf:src/automap/textures.c` is useful reference code, not a reason to
restore the previous renderer wholesale. `src/automap/wwfile.c` still supplies game-file reading/decompression.
Preserve the current sidecar format in the first prototype; optional new presentation preferences should be
separate from discovery/save semantics.

Browsing another level currently displays its file-derived starting model, not remembered live geometry.
Remembering a material name alone would not preserve that level's changed doors or walls. Retaining historical
geometry would be a separate behavior change, outside the first visual prototype.

## A bounded first implementation

1. Add an opt-in oblique full-map renderer for one known EOB1 wall set, with a plain fallback. Keep the existing
   plain renderer selectable. Establish wall cropping, floor style, marker contrast and cutaway height first.
2. Route projection and picking consistently through mouse hover, notes, debug tools and scripted tests.
   Add exploration/illusion cases and geometry for doors, pits, stairs and face decorations.
3. Expand material resolution to EOB2 and EOB3, checking palettes, framing/decorations, live changes and level
   browsing. Missing materials should degrade to semantic plain colors, never a guessed unrelated wall set.
4. Evaluate the side panel separately. It may remain plain or use very shallow relief even if the full map uses
   the cutaway. Choose export dimensions intentionally; the current 8-pixels-per-cell export is too small for
   meaningful material detail.

## Acceptance checks for that implementation

- Compare the same known dungeon positions against first-person screenshots and the plain map in all three
  games, including a one-cell passage, junction, door, pit, stairs and a previously undiscovered illusion.
- Preserve plain-mode hashes in `tools/inspect/automap_ui.py`. Add projected cases for zoom/pan, all four face
  directions, mouse selection, notes, layers, level browsing, tiny windows, panel and export.
- Check that undiscovered topology and unseen decorations do not leak through geometry or shadows; that
  foreground walls do not hide the party or important markers; and that opening a door does not erase its jambs.
- Run the existing no-gameplay-influence checks (`tests/run.py --port --automap`) after integration, and inspect
  live SDL responsiveness. Scripted still images alone establish neither frame cost nor gameplay readability.
- Keep original assets and generated sample art in local ignored output. The tracked design document contains
  no game pixels. Review by the owner remains the visual acceptance step.

## Local study evidence and limits

`build/automap-study/texture-provenance.json` records source paths, SHA-256 hashes and decode methods for three
frontal wall samples and their perspective backgrounds. `decode_samples.py` reproduces the samples using local
game data and the historical decoder as reference. The conversation preview uses synthetic room geometry,
actual sampled wall pixels, illustrative floor treatment and map symbols. It is a visual direction study,
not a screenshot of an integrated engine feature or a test of real-level exploration rules.

No production build or runtime performance result is claimed by this study. Material seams, crop selection
across all wall sets, EOB2 palette overrides and EOB3 off-level material/door state remain implementation work.

Study checks: JavaScript syntax passed; the three material selections produced different rendered images;
both alternate projections switched correctly; the preview fit 768px and 328px content widths without
horizontal overflow; no browser script exceptions were reported. Screenshots of all three projection modes
and the narrow oblique view were inspected. The document passed the repository's text/data hygiene check.
These checks validate the study only, not the future game renderer.
