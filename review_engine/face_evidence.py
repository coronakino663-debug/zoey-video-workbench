"""Validate non-presenter detections by confidence and short spatial continuity.

No identity or appearance matching. Unverified boxes remain review items, never
proof that an area is empty. Stop propagation at cuts, gaps and ambiguous matches.
"""
from .presenter_tracking import iou

REVISION = 'face-evidence-20261125-v1'


def verified(frames, confident, cuts, fps):
    accepted = [set() for _ in frames]
    boundaries = set(cuts)
    reach = max(1, round(fps * .6))
    high = [{i for i, box in enumerate(boxes)
             if any(iou(box, seed) > .8 for seed in confident[t])}
            for t, boxes in enumerate(frames)]
    for t, seeds in enumerate(high):
        for i in seeds:
            chain = [(t, i)]
            for direction in (-1, 1):
                box = frames[t][i]
                for distance in range(1, reach + 1):
                    at = t + direction * distance
                    if not 0 <= at < len(frames) or (at if direction > 0 else at + 1) in boundaries:
                        break
                    matches = sorted(((iou(box, other), j) for j, other in enumerate(frames[at])), reverse=True)
                    if not matches or matches[0][0] < .3:
                        break
                    if len(matches) > 1 and matches[0][0] - matches[1][0] < .25:
                        break
                    j = matches[0][1]
                    chain.append((at, j)); box = frames[at][j]
            # A solitary high-score hallucination must not seed a whole mask.
            if sum(j in high[at] for at, j in chain) >= 2:
                for at, j in chain:
                    accepted[at].add(j)
    return accepted


def append_range(ranges, frame):
    if ranges and ranges[-1][1] == frame - 1:
        ranges[-1][1] = frame
    else:
        ranges.append([frame, frame])
