"""Decoy generation, shared by the offline reference data build (which has Chromium decide
which decoys are valid) and the grader (tests/grade.py regenerates the same decoys from the same ids).

A decoy is the test page with exactly ONE CSS declaration removed from an inline <style> block or a
style="" attribute. The cut is clean, so a page alone does not reveal that it was cut:
  * the declaration, its terminating ';' and the whitespace before it are removed;
  * a rule block left empty is removed with its selector (and so on outwards); a <style> element or a
    style attribute left empty is removed.
Declarations inside comments, strings and nested at-rule preludes are never touched.
"""
import re

STYLE_RE = re.compile(r'(<style\b[^>]*>)(.*?)(</style\s*>)', re.I | re.S)
ATTR_RE = re.compile(r'''(\s)style\s*=\s*("([^"]*)"|'([^']*)')''', re.I)
COMMENT_RE = re.compile(r'<!--.*?-->', re.S)


def _mask(css):
    """Same-length copy of css with comments and strings replaced by spaces/underscores."""
    out = list(css)
    i, n = 0, len(css)
    while i < n:
        if css.startswith('/*', i):
            j = css.find('*/', i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                out[k] = ' '
            i = j
        elif css[i] in '"\'':
            q = css[i]
            j = i + 1
            while j < n and css[j] != q:
                j += 2 if css[j] == '\\' else 1
            j = min(n, j + 1)
            for k in range(i, j):
                out[k] = '_'
            i = j
        else:
            i += 1
    return ''.join(out)


def _decls_in_block(masked, start, end):
    """Declarations in masked[start:end] (a block body without nested braces): list of (s, e)."""
    res = []
    pos = start
    depth = 0
    seg = start
    while pos <= end:
        ch = masked[pos] if pos < end else ';'
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth = max(0, depth - 1)
        elif ch == ';' and depth == 0:
            body = masked[seg:pos]
            if ':' in body and body.strip():
                s = seg + (len(body) - len(body.lstrip()))
                e = seg + len(body.rstrip())
                if re.match(r'-?-?[A-Za-z_][\w-]*\s*:', masked[s:e]):
                    res.append((s, e))
            seg = pos + 1
        pos += 1
    return res


def _enclosing_open(m, p):
    depth = 0
    for i in range(p - 1, -1, -1):
        if m[i] == '}':
            depth += 1
        elif m[i] == '{':
            if depth == 0:
                return i
            depth -= 1
    return None


def _matching_close(m, o):
    depth = 0
    for i in range(o, len(m)):
        if m[i] == '{':
            depth += 1
        elif m[i] == '}':
            depth -= 1
            if depth == 0:
                return i
    return None


def stylesheet_decls(css):
    """(s, e, block_open, block_close) for every declaration in a style sheet's innermost blocks."""
    m = _mask(css)
    out = []
    stack = []
    for i, ch in enumerate(m):
        if ch == '{':
            stack.append(i)
        elif ch == '}' and stack:
            o = stack.pop()
            inner = m[o + 1:i]
            if '{' in inner:
                continue
            for s, e in _decls_in_block(m, o + 1, i):
                out.append((s, e, o, i))
    return out


def candidates(src):
    """Every removable declaration of a page, as an opaque, stable id tuple: ('S', k, j) is the j-th
    declaration of the k-th <style> block, ('A', k, j) the j-th of the k-th style attribute."""
    ids = []
    for k, m in enumerate(STYLE_RE.finditer(src)):
        for j, _ in enumerate(stylesheet_decls(m.group(2))):
            ids.append(('S', k, j))
    for k, m in enumerate(ATTR_RE.finditer(src)):
        val = m.group(3) if m.group(3) is not None else m.group(4)
        for j, _ in enumerate(_decls_in_block(_mask(val), 0, len(val))):
            ids.append(('A', k, j))
    return ids


def cut(src, cid):
    """The page with declaration `cid` removed (see module docstring). Returns (new_src, removed_text)."""
    kind, k, j = cid
    if kind == 'S':
        m = list(STYLE_RE.finditer(src))[k]
        css, base = m.group(2), m.start(2)
        s, e, o, c = stylesheet_decls(css)[j]
        e2 = e
        if e2 < len(css) and css[e2] == ';':
            e2 += 1
        s2 = s
        while s2 > 0 and css[s2 - 1] in ' \t\r\n':
            s2 -= 1
        if s2 <= o:  # never eat the '{'
            s2 = o + 1
        new_css = css[:s2] + css[e2:]
        p = s2
        while True:  # a block left empty goes with its prelude, and so on outwards
            mo = _mask(new_css)
            o2 = _enclosing_open(mo, p)
            if o2 is None:
                break
            c2 = _matching_close(mo, o2)
            if c2 is None or mo[o2 + 1:c2].strip():
                break
            sel = o2
            while sel > 0 and mo[sel - 1] not in '{};':
                sel -= 1
            s3 = sel
            while s3 > 0 and new_css[s3 - 1] in ' \t\r\n':
                s3 -= 1
            new_css = new_css[:s3] + new_css[c2 + 1:]
            p = s3
        if not _mask(new_css).strip():  # the whole <style> element goes
            return src[:m.start()] + src[m.end():], css[s:e]
        return src[:base] + new_css + src[m.end(2):], css[s:e]
    m = list(ATTR_RE.finditer(src))[k]
    val = m.group(3) if m.group(3) is not None else m.group(4)
    vstart = m.start(3) if m.group(3) is not None else m.start(4)
    s, e = _decls_in_block(_mask(val), 0, len(val))[j]
    e2 = e
    if e2 < len(val) and val[e2] == ';':
        e2 += 1
    s2 = s
    while s2 > 0 and val[s2 - 1] in ' \t\r\n':
        s2 -= 1
    if s2 == 0:
        while e2 < len(val) and val[e2] in ' \t\r\n':
            e2 += 1
    new_val = val[:s2] + val[e2:]
    if not new_val.strip(' \t\r\n;'):
        return src[:m.start()] + src[m.end():], val[s:e]
    return src[:vstart] + new_val + src[vstart + len(val):], val[s:e]


MATCH_LINK_RE = re.compile(r'''[ \t]*<link\b[^>]*\brel\s*=\s*["']?\s*(?:match|mismatch)\b[^>]*>[ \t]*(?:\r?\n)?''', re.I)
FUZZY_META_RE = re.compile(r'''[ \t]*<meta\b[^>]*\bname\s*=\s*["']?fuzzy\b[^>]*>[ \t]*(?:\r?\n)?''', re.I)


def strip_annotations(text):
    """What is staged for the engine: the page without its <link rel=match|mismatch> and <meta name=fuzzy>
    (they name the reference and the tolerance; neither affects rendering)."""
    return FUZZY_META_RE.sub('', MATCH_LINK_RE.sub('', text))
