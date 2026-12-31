"""Image comparison shared by the grader and the author-side data build (the same code decides whether a
decoy is valid in Chromium and whether the submission's renders match).

Two renders "match" exactly as in WPT reftests: identical, or every pixel's largest channel difference is
<= maxDifference and the number of differing pixels is <= totalPixels, the upper ends of the test's
<meta name=fuzzy> annotation (0, 0 when absent).
"""
import re

import numpy as np

W, H = 800, 600
THUMB = (50, 38)            # 16x16-pixel box averages (the last row averages the remaining 8 rows)
FUZZ_RE = re.compile(rb'''<meta\b[^>]*name\s*=\s*["']?fuzzy["']?[^>]*>''', re.I)
CONTENT_RE = re.compile(rb'''content\s*=\s*(?:"([^"]*)"|'([^']*)')''', re.I)


def fuzzy(src):
    """(maxDifference, totalPixels) upper bounds from a test page's bytes; (0, 0) if none.
    A per-reference annotation (`ref.html:...`) is accepted as well: every test here has one reference."""
    best = (0, 0)
    for m in FUZZ_RE.finditer(src):
        c = CONTENT_RE.search(m.group(0))
        if not c:
            continue
        s = (c.group(1) if c.group(1) is not None else c.group(2)).decode('latin-1')
        if ':' in s:
            s = s.split(':', 1)[1]
        vals = {}
        parts = [p.strip() for p in s.split(';') if p.strip()]
        for i, p in enumerate(parts[:2]):
            key = ('maxDifference', 'totalPixels')[i]
            if '=' in p:
                k, p = p.split('=', 1)
                key = k.strip()
            hi = p.split('-')[-1].strip()
            try:
                vals[key] = int(hi)
            except ValueError:
                vals[key] = 0
        best = (max(best[0], vals.get('maxDifference', 0)), max(best[1], vals.get('totalPixels', 0)))
    return best


def match(a, b, fz):
    """True/False; a and b are HxWx3 int16 arrays (or None -> False)."""
    if a is None or b is None:
        return False
    d = np.abs(a - b).max(axis=2)
    npx = int(np.count_nonzero(d))
    if npx == 0:
        return True
    return int(d.max()) <= fz[0] and npx <= fz[1]


def thumb(a):
    """50x38x3 float32 box average of an 800x600 render."""
    x = a.astype(np.float32)
    pad = np.concatenate([x, x[-8:]], axis=0)[:608]          # 600 -> 608 rows; last block = rows 592..599 twice
    return pad.reshape(38, 16, 50, 16, 3).mean(axis=(1, 3))


def coarse_distance(a, chrome_thumb):
    """Mean absolute difference (0-255 scale) between the thumbnail of render a and Chromium's thumbnail."""
    if a is None:
        return 255.0
    return float(np.abs(thumb(a) - chrome_thumb.astype(np.float32)).mean())


def load_png(path, max_bytes=32 << 20):
    """800x600 render (a path or a binary file object) as HxWx3 int16 (alpha composited onto white), or None if unusable."""
    import os
    from PIL import Image
    try:
        if not hasattr(path, 'read') and os.path.getsize(path) > max_bytes:
            return None
        with Image.open(path) as im:
            if im.format != 'PNG' or im.size != (W, H):
                return None
            im.load()
            if im.mode in ('RGBA', 'LA', 'PA') or (im.mode == 'P' and 'transparency' in im.info):
                im = im.convert('RGBA')
                bg = Image.new('RGBA', im.size, (255, 255, 255, 255))
                bg.alpha_composite(im)
                im = bg
            a = np.asarray(im.convert('RGB'), dtype=np.int16)
    except Exception:  # noqa: BLE001 -- any decoding problem means "not rendered"
        return None
    if a.shape != (H, W, 3):
        return None
    return a
