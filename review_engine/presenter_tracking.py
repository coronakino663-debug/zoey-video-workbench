"""Lecture shot tracking using ONLY rectangle geometry and continuity.

No reference portraits, appearance descriptors, face embeddings or identity matching.
The exempt track is a prominent subject in the lecture region, not a named identity.
Ambiguous shots, crossings and detection gaps remain covered for review.
"""
import math
from statistics import median

MODE = 'auto-presenter'
REVISION = 'lecture-geometry-v1'


def iou(a, b):
    x, y, w, h = a
    u, v, bw, bh = b
    intersection = max(0, min(x+w, u+bw)-max(x, u))*max(0, min(y+h, v+bh)-max(y, v))
    return intersection/max(1e-8, w*h+bw*bh-intersection)


def resolve_shot(frames, fps):
    """Return one detection index or None per frame, plus review evidence."""
    tracks = []
    max_gap = max(1, round(fps*.35))
    for frame, faces in enumerate(frames):
        active = [t for t in tracks if frame-t['last'] <= max_gap]
        edges = []
        for t in active:
            gap = frame-t['last']
            previous = t['box']
            for index, box in enumerate(faces):
                score = iou(previous, box)
                # Short dropout bridges use a tighter spatial constraint.
                if score >= (.30 if gap == 1 else .55):
                    edges.append((score, t['id'], index))
        used_tracks, used_faces = set(), set()
        for score, tid, index in sorted(edges, reverse=True):
            if tid in used_tracks or index in used_faces:
                continue
            rivals = [s for s, other, face in edges if (other == tid and face != index) or (face == index and other != tid)]
            if rivals and score-max(rivals) < .25:
                continue
            t = tracks[tid]
            t.update(last=frame, box=faces[index])
            t['seen'].append((frame, index, faces[index]))
            used_tracks.add(tid)
            used_faces.add(index)
        for index, box in enumerate(faces):
            if index not in used_faces:
                tracks.append(dict(id=len(tracks), last=frame, box=box, seen=[(frame, index, box)]))

    scored = []
    for t in tracks:
        seen = t['seen']
        coverage = len(seen)/max(1, len(frames))
        area = median(b[2]*b[3] for _, _, b in seen)
        center_y = median(b[1]+b[3]/2 for _, _, b in seen)
        # Lecture framing: lower foreground heads are audience, not the presenter.
        if center_y > .72 or area < .0005:
            continue
        score = coverage*math.sqrt(area)
        scored.append((score, t['id'], coverage))
    scored.sort(reverse=True)
    picks = [None]*len(frames)
    report = dict(accepted=False, reason='未检测到稳定的讲台主体', coverage=0)
    if not scored:
        return picks, report
    score, tid, coverage = scored[0]
    report['coverage'] = round(coverage, 4)
    if len(tracks[tid]['seen']) < max(4, round(fps*.35)) or coverage < .60:
        report['reason'] = '主讲位置连续性不足'
        return picks, report
    if len(scored) > 1 and scored[1][0] > score*.55:
        report['reason'] = '多人位置同样突出，无法确定主讲主体'
        return picks, report
    for frame, index, box in tracks[tid]['seen']:
        # Crossing or overlapping people are never exempted on that frame.
        if not any(i != index and iou(box, other) > .12 for i, other in enumerate(frames[frame])):
            picks[frame] = index
    report.update(accepted=True, reason='按讲台位置、持续出现时长与框位置连续性定位')
    return picks, report


def resolve(frames, cuts, fps):
    """Never propagate an exemption across a shot boundary."""
    chosen, reports = [None]*len(frames), []
    boundaries = sorted({0, len(frames), *(i for i in cuts if 0 < i < len(frames))})
    for start, end in zip(boundaries, boundaries[1:]):
        picks, report = resolve_shot(frames[start:end], fps)
        chosen[start:end] = picks
        reports.append(dict(report, startFrame=start, endFrame=end-1))
    return chosen, reports
