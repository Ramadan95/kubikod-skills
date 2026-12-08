---
name: unity-scene-composition
description: Improve the visual composition of an existing Unity scene through gameplay-camera framing, shape hierarchy, density, color, lighting and grounding. Use for environment dressing or scene readability; route mechanical level layout and traversal to game-level-design.
---

# Unity scene composition

For a modular dark isometric ARPG level, the kit, assembly, wall cutaway, light and acceptance frames come from [location-kit](../location-kit/SKILL.md); this skill polishes the assembled scene.

Inspect the real scene, accepted art direction and gameplay requirements before
placing props. Confirm the target scene and preserve authored placements and
working camera behavior. Use [level design](../game-level-design/SKILL.md) when
routes, objectives or traversal need changing.

## Compose a representative playable area

1. Read the actual game cameras, aspect ratios, movement and interaction ranges.
   Inspect a baseline capture. A first-person game needs near-field detail and
   motion through the area; a third-person game also needs player silhouette and
   camera clearance. A fixed orthographic upstream example is not a default.
2. Establish the intended visual reads: immediate action, objective or destination,
   then world landmarks. Use large landscape forms and a few clear anchors, medium
   prop groups and small detail. Choose densities from the scene and camera.
3. Group repeated props into deliberate clusters. Preserve readable paths and
   interaction space; use palette and contrast to distinguish usable objects from
   decoration. Reuse verified asset families and their metric scale.
4. Check terrain grounding, roots, wheel/foot contact, shadow consistency, material
   response and vegetation orientation. Inspect placement from multiple gameplay
   positions; a good static angle cannot excuse a blocked moving camera.
5. Adjust placement, scale, materials, light and contrast to solve composition issues.
   Introduce additional asset generation only when the missing visual role warrants
   it. Measure relevant rendering and physics cost before expanding dense dressing.
6. Capture comparable before/after frames and a short traversal where motion matters.
   Check silhouette, depth, cohesion, interaction readability and occlusion. Keep
   an observed issue list and the user's aesthetic acceptance distinct from technical
   checks or a numerical score.

Expand the level from the reviewed representative area. Keep seed/route/camera
comparable during a visual review and record unavoidable differences. Use
[gameplay visual review](../gameplay-visual-review/SKILL.md) for native evidence.

## References

Use [the composition template](references/composition-template.yaml) only for
fields relevant to the game's cameras and target hardware.
[Scene measurement](references/scene-measurement.md) and
[screenshot review](references/screenshot-acceptance.md) contain detailed examples.
Exact upstream MCP calls, sprite rules, Gemini critique commands and mobile budgets
need adaptation. Qualitative native image inspection can use the host's available
image tools; an additional paid vision provider is not required.

Adapted from tea-x-random/unity-game-skills at commit
`dafb97ef00f94e64e42e6260bc6b3af74cc83dad`; its MIT license is kept in `LICENSE.upstream`.
Complete shared references and sibling modules: https://github.com/tea-x-random/unity-game-skills
