"""Canonical monitor list for RemoteDesk v3.

Monitors are indexed by position (left to right) as reported by mss.
dxcam output numbers follow a different order, so each output is
matched to a monitor by frame size.
"""
import dxcam
import mss

_cache = None


def list_monitors():
    global _cache
    if _cache is None:
        with mss.MSS() as sct:
            mons = [dict(m) for m in sct.monitors[1:]]
        mons.sort(key=lambda m: (m['left'], m['top']))
        outs = []
        for idx in range(len(mons)):
            try:
                cam = dxcam.create(output_idx=idx)
                outs.append((cam.width, cam.height))
            except Exception:
                break
        result = []
        for i, m in enumerate(mons):
            out = i
            same = [j for j, s in enumerate(outs) if s == (m['width'], m['height'])]
            if len(same) == 1:
                out = same[0]
            result.append({'left': m['left'], 'top': m['top'], 'width': m['width'], 'height': m['height'], 'dxcam': out})
        _cache = result
    return _cache


def get(index):
    mons = list_monitors()
    if not isinstance(index, int) or not 0 <= index < len(mons):
        index = 0
    return mons[index]