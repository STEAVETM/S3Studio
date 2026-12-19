"""Synthetic 10 Hz HUD crops, no recordings, model files or external project."""
import sys
import weakref
from pathlib import Path

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from refine import cv2, np
from feed_geometry import _ICON, _OCTOPUS
from occlusion import Recovery


def hud(*cards):
    # Textured background and a different set of lit blocks per name.
    image = np.random.default_rng(37).integers(12, 192, (308, 920), np.uint8)
    for level, name in enumerate(cards):
        y = 248 - 66*level
        image[y-10:y+46, 385:889] = 16
        icon = _OCTOPUS if name == 1 else _ICON
        image[y:y+38, 404:440] = cv2.resize(icon*15+10, (36, 38), interpolation=cv2.INTER_NEAREST)
        a = 456 + 100*name
        for x in range(a, a+96, 8):
            image[y+8:y+32, x:x+4] = 230
    return image


def scan(images, raw=(.7,), peaks=(), maps=(), skip=()):
    recovery = Recovery()
    for i, image in enumerate(images):
        if i not in skip:
            recovery.observe(i/10, 1701 + 137*i, image)
    return recovery.recover(raw, peaks, maps)


empty = hud()
first = hud(0)
pair = hud(1, 0)
blur = cv2.GaussianBlur(first, (51, 51), 10)
gap = [blur]*4
single = [empty]*3 + gap + [first]*3
double = [first]*3 + gap + [pair]*3
for seq in (single, double):
    result = scan(seq)
    assert len(result) == 1 and result[0][:2] == (.7, 2660) and result[0][2] > .86, result
    assert not scan(seq, raw=())
    assert not scan(seq, raw=(2.,))
    assert not scan(seq, peaks=[(.27, 135, .95)])
    assert not scan(seq, skip=(4,))
    assert not scan(seq[:-1])

# Textured map annotations can overlap or end one tick before the HUD returns.
mapped = [first]*3 + [empty]*4 + [pair]*3
assert not scan(mapped)
assert scan(mapped, maps=[(.3,.5), (.4,.6)]) == scan(double)
assert not scan(mapped, maps=[(.3,.8)])
assert not scan([first]*3 + gap + [first]*3)
assert not scan([first]*3 + [empty]*3 + gap + [first]*3, raw=(1.,))
assert not scan([first]*3 + gap + [hud(1)]*3)
assert not scan([first]*3 + gap + [hud(1, 2)]*3)
assert not scan([first]*3 + gap + [hud(0, 0)]*3)
assert not scan([empty]*3 + gap + [first, hud(1), first])
assert not scan([empty, first, empty] + gap + [first]*3)
assert not scan([empty]*3 + [blur] + [first]*3, raw=(.4,))
assert not scan([empty]*3 + [blur]*48 + [first]*3, raw=(5.1,))
assert not scan([empty]*3 + gap + [empty]*3)
assert not scan(gap + [first]*3)
assert not scan([first]*3 + gap)

recovery = Recovery()
image = hud(0)
ref = weakref.ref(image)
recovery.observe(0., 0, image)
del image
assert ref() is None
print("PASS map and blur recovery, shifted names, weak evidence, duplicates, native PTS and HUD release")
