# Native angle/radius manual reference contract

## Visual authority

The project visual authority is the user-approved manual screenshot:

`knowledge/reference/native_angle_radius_manual_reference_20260809.png`

The collision-priority supplement is the user-adjusted screenshot:

`runs/20260814_angle_grip0_beauty_live_01/reports/manual_reference/approved_text_line_collision_hierarchy_20260814.png`

Its immutable rule receipt is:

`runs/20260814_angle_grip0_beauty_live_01/reports/manual_reference/approved_text_line_collision_hierarchy_20260814.json`

Screenshots that merely show zero text-box collisions are not accepted visual
references.  In particular, the rejected global near/far text-band layouts must
not be used as training or replay targets.

## Angle-dimension rules

1. One source polyline reads as one close, continuous dimension band.
2. The normal gap between source curve and dimension arc is approximately one
   native text height.  Larger offsets are fallback candidates only after a
   collision or insufficient-clearance gate fails.
3. Closed paths do not default to the exterior.  Compare usable space on both
   sides and prefer the wider continuous corridor, as shown by the approved
   manual reference.
4. Adjacent arc dimensions remain head-to-tail, aligned and on the same band.
   A local side change is allowed only when the preferred corridor cannot fit
   the native text/arrows or causes a verified collision.
5. Native text is evaluated in both `TMirDim` states.  Choose the readable state
   that avoids the source-curve corridor and neighbouring annotation bodies
   while preserving the close dimension band.  Do not create fixed global text
   bands.
6. Only angle values are displayed.  Chord length and straight-line length are
   excluded from this angle-only gate.
7. Text size is inherited from the native annotation scale; it is never reduced
   to make a crowded layout pass.  Source gap, collision padding, local text
   relief and radius-band spacing are expressed as multiples of the observed
   native text height.  The current drawing uses the approximately 1:500 road
   centreline annotation scale as the visual reference, while other plot scales
   retain the same text-height-relative proportions.
8. Collision priority follows visual weight.  Text-to-text and text-to-arrow or
   other filled/thick-body overlap are hard failures.  A thin dimension,
   extension or leader line crossing part of a text body is a finite soft
   fallback when the native-size text cannot fit otherwise.  Prefer zero such
   crossings, then the fewest crossings; do not push the whole dimension band
   far away merely to eliminate every thin-line contact.

## Radius-dimension rules

1. Radius text/leaders sit outside the accepted angle band.
2. The radius marker remains associated with and may slide only along its source
   arc; do not move the whole annotation away from its geometry.
3. Angle and radius text bodies must not overlap.  Fine radius leaders may cross
   other fine leaders and, only when space is insufficient, may cross part of a
   text body as a soft fallback.  Radius arrows/markers and other filled or
   visually heavy bodies must never overlap text.

## Acceptance boundary

A run passes only when native-object persistence, zero hard annotation-body
collisions, source-corridor clearance, band continuity and visual comparison
against the approved screenshot all pass.  The receipt records thin-line/text
contacts separately as soft defects, so a pass may contain a justified minimal
contact but may not contain text/arrow, text/text or dimension-curve pile-up.
Native save/reopen persistence alone does not prove that the layout is
aesthetically accepted.
