"""Mask the knockout feed in source space, before any motion."""
import math

from refine import cv2, np, ROOT

from feed_geometry import STRICT, _LEFT, _hud, _bar, icon_rows
# Only an auxiliary masking fallback for translucent Chinese text. Calibration
# never reads this template, and all languages use icon_rows first.
template=np.load(ROOT/'engine'/'zh-hud.npy',allow_pickle=False)
_SMALL = cv2.resize(template, (38, 18), interpolation=cv2.INTER_AREA)


def _weak_rows(y):
    # On the first translucent exposure a bright background may erase the
    # left icon while part of the Chinese line is already readable.
    y = y[:, STRICT[0]-_LEFT:STRICT[0]-_LEFT+648]
    small = cv2.resize(y, (324, 154), interpolation=cv2.INTER_AREA)
    m = cv2.matchTemplate(small, _SMALL, cv2.TM_CCOEFF_NORMED)
    for _ in range(8):
        _, score, _, (i, j) = cv2.minMaxLoc(m)
        if score < .39:
            break
        m[max(0, j - 12):j + 13, max(0, i - 40):i + 41] = -1
        x0, y0 = max(0, 2 * i - 4), max(0, 2 * j - 4)
        patch = y[y0:2 * j + 40, x0:2 * i + 79]
        exact = cv2.matchTemplate(patch, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (dx, dy) = cv2.minMaxLoc(exact)
        x, top = x0 + dx + STRICT[0], y0 + dy + STRICT[1]
        entering = abs(top - 998) <= 3 and x < 840
        if 456 <= x <= 966 and top <= 1004 and score >= (.44 if entering else .53):
            yield x, top


def _locate(y):
    found=[(x,top) for x,top,_ in icon_rows(y)]
    # Preserve the entire row in weak fades and when the icon overlaps
    # background scenery. Never use a name's length to choose the mask.
    for x,top in _weak_rows(y):
        if any(abs(t+2-top)<8 and 72<=x-i<=390 for i,t in found):
            continue
        found.append((min(724,max(362,x-80)),top-2))
    return sorted(found,key=lambda r:(r[1],-r[0]))


def _boxes(rows):
    for i,(x,top) in enumerate(rows):
        left, right = x+72, x+478
        y, bottom = top-4, top+42
        # The old row is drawn over the entering row as it rises. Stop
        # at the old backing, then resume below its icon if still visible.
        for px,py in rows[:i]:
            # When two *translucent* cards are exactly superimposed, a
            # nickname can show through the second icon. In that one case
            # keep the leftmost icon and cover the full area of overlap.
            if px>x+40 and py+3<top and y<py+44 and right>px-22:
                if left<px-22:
                    yield left,y,px-22,min(bottom,py+44)
                y = py+44
        if y < bottom:
            yield left,y,right,bottom


class FeedMask:
    def __init__(self, mode):
        self.mode = mode
        self.held = []

    def boxes(self, frame, time):
        if self.mode == 'off':
            return ()
        if self.mode == 'strict':
            return (STRICT,)
        hud = _hud(frame)
        found = _locate(hud)
        # Retain fading rows across short confidence drops. A row that moves
        # upward, or finishes sliding to the right, replaces its prior box.
        held = [(x, y, at) for x, y, at in self.held if 0 <= time - at <= .085 and
                not any(abs(px - x) < 25 and -72 <= py - y <= 6 for px, py in found)
                and _bar(hud,x,y)]
        self.held = (held + [(x, y, time) for x, y in found if x >= 716])[-6:]
        found.extend((x, y) for x, y, _ in held)
        return list(_boxes(sorted(found,key=lambda row:(row[1],-row[0]))))


def _rect(box, w, h):
    x0, y0, x1, y1 = box
    left = int(x0*w/1920) if box == STRICT else round(x0*w/1920)
    return left, int(y0*h/1080), math.ceil(x1*w/1920), math.ceil(y1*h/1080)


def _background(rgb, box):
    if box == STRICT:
        return (0, 0, 0)
    h, w = rgb.shape[:2]
    x, y, right, bottom = _rect(box, w, h)
    # Keep the icon, team splat and any adjacent row out of the sample.
    # The first and last strips span the whole backing, away from glyphs.
    d = max(1,round(3*h/1080))
    band = np.concatenate((rgb[y:min(y+d,bottom),x:right,:3],
                           rgb[max(y,bottom-d-1):bottom-1,x:right,:3]))
    if not band.size:
        return (29, 30, 32)
    return tuple(int(v) for v in np.median(band, axis=(0,1)))


def paint(rgb, boxes, colors=None, *, protected=False):
    h, w = rgb.shape[:2]
    if protected:
        # These pixels were already replaced before any grade or filtering.
        # A model-generated frame may have no reliable HUD outside the mask.
        colors = tuple((0,0,0) if b == STRICT else tuple(rgb[
            int((b[1]+b[3])*h/2160),int((b[0]+b[2])*w/3840),:3]) for b in boxes)
    elif colors is None:
        colors = tuple(_background(rgb, box) for box in boxes)
    for box, color in zip(boxes, colors):
        x, y, right, bottom = _rect(box, w, h)
        rgb[y:bottom, x:right, :3] = color
    return colors
