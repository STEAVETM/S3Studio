"""White squid or octopus plus two backing edges. Ignore team ink and all glyphs."""
import cv2,numpy as np

# Coordinates are in the HUD's 1920 x 1080 reference system. The full
# rectangle includes the entry path, the four stacked rows and their edges.
STRICT = (424, 748, 1240, 1056)
_LEFT = 320  # The icon reaches the HUD earlier than its text.
# Four-bit luminance descriptor of the small *white* squid. Avoid the
# adjacent team-colour splat and the text, both of which change per row.
_ICON = np.array([int(v,16) for v in (
    '000000000000000000' '000010000111220000' '0000001347abcc8200'
    '0101369defffffe500' '1116cb98beffffe710' '017eb6aaaaeffff910'
    '016b5ae9abbefffb20' '01237ea01979adec30' '00007fc43cbabadd30'
    '00015dfdde837c8c31' '011447bdde704b7b30' '029db8537ed9cd7b31'
    '04dfeed94cffe98c32' '04ddfffe757764cb20' '013aefffd830038510'
    '01169cfffe40000000' '001238acfb10000000' '00101137b500000000'
    '000010000000000000')], np.uint8).reshape(19,18)

# Rounded octopus silhouette at the same HUD origin as the squid.
# Quantized luma of the icon only, independent of ink, names and language.
_OCTOPUS = np.array([int(v,16) for v in (
    '111111224333111111' '1111047bdddc842111' '111129ffffffeb7211'
    '11116effffffffe931' '1112affffffffffe82' '1113ddbcdfffffffd6'
    '1114a8bb9dfffffffb' '11225cc89bdffffffd' '26615dc46abddefffe'
    '4db24cfbc99abceffe' '4ed988cdaa949bdffc' '3dfeebaa8bc69caff9'
    '27befffebaeeebbfa3' '115cffffd8adc68831' '113beeffec95312101'
    '111367dfffd5431111' '1111229ffefcc82111' '111111388aefd71111'
    '111111111379731111')], np.uint8).reshape(19,18)

def _hud(frame):
    if frame.format.name in ('yuv420p', 'yuvj420p', 'yuv444p', 'yuv422p', 'nv12', 'gray'):
        p = frame.planes[0]
        y = np.frombuffer(p, np.uint8).reshape(-1, p.line_size)[:frame.height, :frame.width]
    else:
        y = frame.to_ndarray(format='gray', threads=1)
    x0, y0, x1, y1 = _LEFT, *STRICT[1:]
    if (frame.width, frame.height) == (1920, 1080):
        return y[y0:y1, x0:x1]
    # Sample just this ROI. The half-pixel shift keeps 720p and 1080p aligned.
    sx, sy = frame.width / 1920, frame.height / 1080
    m = np.float32([[sx, 0, (x0 + .5) * sx - .5], [0, sy, (y0 + .5) * sy - .5]])
    return cv2.warpAffine(y, m, (x1 - x0, y1 - y0),
                          flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)


def _bar(y, x, top, weak=False):
    # Sample inside both long boundaries, allowing for the slanted top
    # and bottom of the 514 x 55 backing. Ignore all glyph-bearing rows.
    a, b = x-_LEFT+80, x-_LEFT+466
    j = top-STRICT[1]
    inside = y[[j-3,j+38],a:b:8].astype(np.float32)
    outside = y[[j-16,j+53],a:b:8]
    mean = np.mean(inside)
    return (mean < 76 and np.std(inside) < 27 or
            mean < 180 and np.mean(outside-inside, axis=1).max() > (1 if weak else 8))


def icon_rows(y,tracking=True,calibration=False):
    """Find each icon origin in reference pixels, including at entry."""
    # Settled icons only travel vertically. Only the bottom strip needs
    # the long horizontal search, including a second icon on the same row.
    found = []
    if calibration:
        regions=[(340,912,430,140)] if tracking else [(340,966,430,86)]
    else:
        regions=[(340,982,414,70),(696,768,88,282)]
    for x0, y0, w, h in regions:
        patch = y[y0-748:y0-748+h, x0-_LEFT:x0-_LEFT+w]
        small = cv2.resize(patch, (w//2,h//2), interpolation=cv2.INTER_AREA)
        scores = cv2.matchTemplate(small, _ICON, cv2.TM_CCOEFF_NORMED)
        # Merge before suppressing peaks. One animation can match both icons
        # a couple of pixels apart, but it must produce only one trajectory.
        octopus = cv2.matchTemplate(small, _OCTOPUS, cv2.TM_CCOEFF_NORMED)
        cv2.threshold(octopus, .82, 0, cv2.THRESH_TOZERO, dst=octopus)
        cv2.max(scores, octopus, dst=scores)
        for _ in range(5):
            _, score, _, (i,j) = cv2.minMaxLoc(scores)
            if score < (.75 if calibration else .73):
                break
            scores[max(0,j-10):j+11,max(0,i-19):i+20] = -1
            x, top = x0+2*i, y0+2*j
            if top > 1002 or x > 738 or (not calibration and x < 716 and abs(top-996)>6 and not (x>=700 and top>=986)):
                continue
            if any(abs(px-x)<44 and abs(py-top)<22 for px,py in found):
                continue
            if _bar(y,x,top,score >= .88 or x<696):
                found.append((x,top))
                yield x,top,score
