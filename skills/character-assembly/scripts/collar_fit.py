"""Seat the upper, rear panel of a cape while protecting the lower folds."""
import numpy as np
from mathutils import Vector

import fitlib as F
from fabric_geometry import proper_crossings


def limit_new_crossings(obj, before, before_state, evaluate):
    """Keep the largest tested fabric displacement that adds no crossing pairs."""
    original_pairs = set(map(tuple, proper_crossings(*before_state)))
    displacement = F.V(obj) - before
    trials = []
    for weight in (1.0, 0.5, 0.25, 0.125):
        if weight != 1:
            F.setV(obj, before + weight * displacement)
        points, faces = evaluate(obj)
        if not np.array_equal(faces, before_state[1]):
            raise ValueError("Cannot backtrack a fabric adjustment across a topology change")
        pairs = set(map(tuple, proper_crossings(points, faces)))
        added = len(pairs - original_pairs)
        trials.append({'strength': weight, 'added_pairs': added})
        if not added:
            return {'applied_strength': weight, 'trials': trials}
    F.setV(obj, before)
    return {'applied_strength': 0, 'trials': trials}


def seat_back_panel(cloak, underneath, chest, top, half_width, height, gap):
    if not 0 <= gap < 0.05 * height or not chest < top:
        raise ValueError("Expected a collar above the chest and a small nonnegative gap in metres")
    points = F.V(cloak)
    target = F.tree_of(underneath)
    cloth = F.tree(cloak)
    xs = np.linspace(-half_width, half_width, 15)
    zs = np.linspace(chest, top, 13)
    back = max(float(F.V(o)[:, 1].max()) for o in underneath + [cloak]) + height
    front = min(float(points[:, 1].min()), -height) - height
    anchors, shifts = [], []
    for x in xs:
        for z in zs:
            body_hit = target.ray_cast(Vector((x, back, z)), Vector((0, -1, 0)))[0]
            inner_hit = cloth.ray_cast(Vector((x, front, z)), Vector((0, 1, 0)))[0]
            if body_hit is not None and inner_hit is not None:
                anchors.append((x, z))
                shifts.append(float(body_hit.y + gap - inner_hit.y))
    if len(shifts) < 5:
        raise ValueError("Too few collar landmarks. Inspect its height, width and facing.")
    anchors, shifts = np.array(anchors), np.array(shifts)
    # Smooth offsets on the upper panel; all layers in a given column move together.
    # Lower panels retain their source geometry below the blend zone.
    low = chest - 0.13 * height
    selected = np.where(points[:, 2] > low)[0]
    radius = max(half_width * 0.22, height * 0.02)
    for start in range(0, len(selected), 2048):
        ids = selected[start:start + 2048]
        pos = points[ids][:, [0, 2]]
        squared = ((pos[:, None, :] - anchors[None, :, :]) ** 2).sum(axis=2)
        weight = np.exp(-(squared - squared.min(axis=1)[:, None]) / (2 * radius ** 2))
        dy = (weight @ shifts) / weight.sum(axis=1)
        blend = np.clip((pos[:, 1] - low) / (chest - low), 0, 1)
        points[ids, 1] += dy * blend ** 2 * (3 - 2 * blend)
    F.setV(cloak, points)
    return len(shifts)
