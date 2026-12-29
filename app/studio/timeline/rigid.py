"""Measure decoded registration dots. Ground-truth injection parameters never enter this module."""
from __future__ import annotations

import math
from statistics import mean

from PIL import ImageStat

LANDMARKS = dict(search_radius_px=12, rgb_tolerance=73, min_pixels=7, shape_px=1.7,
                 motion_px=1.7, target_px=1.7, min_edge_retained=.58, min_edge_contrast=28.)
HANDOFF = dict(search_radius_px=7, rgb_tolerance=76, min_pixels=31, position_px=1.3)

# A light-colored background must not masquerade as the highlight. The production
# marker has a 5 px luminous core and a dark annulus just inside its 9 px outline.
MIN_LIGHT_CONTRAST = 105.


def marker_contrast(image, point):
    x, y = map(round, point)
    values = image.crop((x-8, y-8, x+9, y+9)).convert("L", (.2126, .7152, .0722, 0)).load()
    core, ring = [], []
    for j in range(-8, 9):
        for i in range(-8, 9):
            d = i*i+j*j
            if d <= 9:
                core.append(values[i+8, j+8])
            elif 40 <= d <= 60:
                ring.append(values[i+8, j+8])
    return round(mean(core)-mean(ring), 3)


def rounded(pt):
    return [round(x, 4) for x in pt]


def percentile(values, p=.95):
    if not values:
        return None
    return sorted(values)[max(0, math.ceil(len(values)*p)-1)]


def locate(image, predicted, color, limits):
    """Connected-component centroid nearest the prediction in a bounded tracking window."""
    x, y = map(round, predicted)
    radius = limits["search_radius_px"]
    tol = limits["rgb_tolerance"]
    pixels = image.load()
    r, g, b = color
    mask = set()
    for j in range(max(0, y-radius), min(image.height, y+radius+1)):
        for i in range(max(0, x-radius), min(image.width, x+radius+1)):
            a, u, v = pixels[i, j]
            if abs(r-a) <= tol and abs(g-u) <= tol and abs(b-v) <= tol:
                mask.add((i, j))
    options = []
    while mask:
        stack = [mask.pop()]
        sx = sy = n = 0
        while stack:
            i, j = stack.pop()
            sx, sy, n = sx+i, sy+j, n+1
            for pair in ((i-1, j), (i+1, j), (i, j-1), (i, j+1)):
                if pair in mask:
                    mask.remove(pair)
                    stack.append(pair)
        if n >= limits["min_pixels"]:
            options.append((sx/n, sy/n))
    return min(options, default=None, key=lambda pt: (math.dist(pt, predicted), pt))


def similarity(ref, actual):
    """Least-squares orientation-preserving similarity fit on the independent anchors."""
    x, y = mean(p[0] for p in ref), mean(p[1] for p in ref)
    u, v = mean(p[0] for p in actual), mean(p[1] for p in actual)
    denom = sum((i-x)**2+(j-y)**2 for i, j in ref)
    if denom < 1e-6:
        raise ValueError("degenerate registration anchors")
    a = sum((i-x)*(k-u)+(j-y)*(l-v) for (i, j), (k, l) in zip(ref, actual))/denom
    b = sum((i-x)*(l-v)-(j-y)*(k-u) for (i, j), (k, l) in zip(ref, actual))/denom
    return lambda pt: (u+a*(pt[0]-x)-b*(pt[1]-y), v+b*(pt[0]-x)+a*(pt[1]-y))


def _mean_rgb(image, p):
    x, y = map(round, p)
    return ImageStat.Stat(image.crop((x-1, y-1, x+2, y+2))).mean


def edge_strength(clean, expected, actual, locations):
    """Response along the expected RGB contrast vector after compositing soft edges."""
    fractions = []
    for p in locations:
        base, wanted, observed = [_mean_rgb(im, p) for im in (clean, expected, actual)]
        diff = [a-b for a, b in zip(wanted, base)]
        energy = sum(d*d for d in diff)
        if energy >= LANDMARKS["min_edge_contrast"]**2:
            fractions.append(sum((a-b)*d for a, b, d in zip(observed, base, diff))/energy)
    return fractions


def measure(image, rig, pose, size, *, clean=None, expected=None):
    """Hold out the true (including curved) outline. Fit and translation use anchors alone."""
    if rig.reference == "perspective":
        return dict(status="unknown", reason="3D_PROJECTION_REQUIRED", issues=[])
    ref = rig.anchors+rig.contour
    target = [pose.map(p, size) for p in ref]
    observed = [locate(image, point, rig.color, LANDMARKS) for point in target]
    missing = [i for i, point in enumerate(observed) if point is None]
    if missing:
        return dict(status="failed", missing=missing, issues=["RIG_LOST"],
                    target=[rounded(p) for p in target], observed=[rounded(p) if p else None for p in observed])
    n = len(rig.anchors)
    fitted = similarity(rig.anchors, observed[:n])
    residuals = [math.dist(fitted(p), actual) for p, actual in zip(rig.contour, observed[n:])]
    # The object center follows the intended trajectory, independently of shape residuals.
    middle = ((size[0]-1)/2, (size[1]-1)/2)
    fitted_center = fitted(middle)
    displacement = math.dist(fitted_center, pose.map(middle, size)) if rig.reference == "target" else None
    errors = ([math.dist(p, q) for p, q in zip(target, observed)] if rig.reference == "target" else residuals)
    issues = []
    if max(residuals) > LANDMARKS["shape_px"]:
        issues.append("RIG_DEFORMED")
    if displacement is not None and displacement > LANDMARKS["motion_px"]:
        issues.append("MOTION_DRIFT")
    # Uniform scaling or rotation about the correct center can fit perfectly but
    # still violate the declared transform. A fitted-only rig has no such target.
    if rig.reference == "target" and not issues and max(errors) > LANDMARKS["target_px"]:
        issues.append("RIG_TRANSFORM_DRIFT")
    edges = []
    if rig.edge and expected is not None and clean is not None:
        locations = [pose.map(p, size) for p in rig.edge]
        edges = edge_strength(clean, expected, image, locations)
        if edges and min(edges) < LANDMARKS["min_edge_retained"]:
            issues.append("EDGE_LOSS")
    unknown = bool(rig.edge and len(edges) != len(rig.edge))
    return dict(status="failed" if issues else "unknown" if unknown else "passed", issues=issues,
                reference=rig.reference, observed=[rounded(p) for p in observed], target=[rounded(p) for p in target],
                target_or_fit_errors_px=[round(e, 4) for e in errors], anchor_count=n,
                max_px=round(max(errors), 4), p95_px=round(percentile(errors), 4),
                shape_px=round(max(residuals), 4), center=rounded(fitted_center),
                motion_px=round(displacement, 4) if displacement is not None else None,
                edge_samples=len(edges), min_edge_retained=round(min(edges), 5) if edges else None,
                reason="INSUFFICIENT_EDGE_CONTRAST" if unknown else None)


def intervals(frames):
    result = []
    for i in sorted(set(frames)):
        if result and i == result[-1][1]:
            result[-1][1] += 1
        else:
            result.append([i, i+1])
    return result


def summary(rows, fps):
    """Max and nearest-rank P95 over measured point-frames, durations over distinct frames."""
    all_points = [x for _, row in rows for x in row.get("target_or_fit_errors_px", [])]
    bad = [i for i, row in rows if row["issues"]]
    runs = intervals(bad)
    worst = max(((row["max_px"], -i) for i, row in rows if "max_px" in row), default=(None, None))

    def peak(key, fn=max):
        return fn((row[key] for _, row in rows if row.get(key) is not None), default=None)

    return dict(frames_checked=len(rows), points_checked=len(all_points),
                unknown=sum(r["status"] == "unknown" for _, r in rows),
                max_px=worst[0], worst_frame=-worst[1] if worst[1] is not None else None,
                p95_px=percentile(all_points), shape_max_px=peak("shape_px"), motion_max_px=peak("motion_px"),
                min_edge_retained=peak("min_edge_retained", min), bad_intervals=runs,
                duration_frames=len(set(bad)), duration_seconds=round(len(set(bad))*fps[1]/fps[0], 6))
