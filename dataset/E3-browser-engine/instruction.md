# A web rendering engine, from scratch

## Objective

A browser's rendering engine turns an HTML document and its style sheets into pixels: HTML
tokenisation and tree construction, CSS parsing, selector matching and the cascade (inheritance,
`!important`, shorthands, invalid values), box generation, layout (block formatting contexts and
margin collapsing, inline formatting and line breaking, floats, positioning, tables, flexbox,
grid, multi-column, fragmentation, writing modes, ...) and painting (backgrounds, borders, text,
clipping, stacking order). Blink, Gecko and WebKit are the production engines; Servo, Ladybird and
WeasyPrint are independent ones.

## Requirements

**Your task:** write, from scratch, an engine that renders a static HTML or XHTML page (no
JavaScript) with its CSS into an 800×600 PNG, the way a conforming browser would. It is run on
W3C/WHATWG conformance test pages from the web-platform-tests (WPT) project — `css/` and `html/`
reftests that need no script — including many pages you have not seen, taken from the same
directories as the public ones below. **Render as much of CSS correctly as you can.**

## Submission

### What to submit

A directory **`/app/submission/`** containing an executable **`render`** (a script with a shebang
line, or a binary) plus anything it needs. It is invoked once per page as

    /app/submission/render ROOT PAGE OUT

- `ROOT`: the document root, a directory with the layout of `/app/wpt`.
- `PAGE`: the page to render, a path relative to `ROOT` such as `css/css-grid/x3f9a2c41d07e85b6.html`.
  The directory is the page's real WPT directory; **the file name is arbitrary**. Pages are handed
  over without their `<link rel="match">`/`<link rel="mismatch">` and `<meta name="fuzzy">`
  elements.
- `OUT`: the PNG file to write.

URLs in the page resolve as if it were served at `http://web-platform.test/PAGE` by WPT's own
server from `ROOT`: relative URLs against the page's directory, `/fonts/Ahem.ttf` against `ROOT`.
A resource `NAME` may have a `NAME.headers` file (and its directory a `__dir__.headers` file)
giving extra HTTP response headers, such as its `Content-Type`. Files ending in `.xht`/`.xhtml`
are served as `application/xhtml+xml`, `.html`/`.htm` as `text/html`. Nothing is fetched from any
other host.

**The image** must be an 800×600 PNG (RGB, or RGBA composited onto white): the viewport of an
800×600 CSS-pixel window at one device pixel per CSS pixel, showing the top-left of the page, with
`screen` media, the light colour scheme and no scrollbars drawn anywhere. The default font size
is 16px (13px for `monospace`). The initial font and the generic families `serif`, `cursive` and
`fantasy` resolve to Liberation Serif, `sans-serif` to Liberation Sans, `monospace` to DejaVu
Sans Mono, `system-ui` to DejaVu Sans, and `Times New Roman`, `Arial`, `Courier New` to their
Liberation equivalents.

**How it is run.** In a separate container with the same operating system and software as yours and
no network, from a root-owned read-only copy of `/app/submission`, as an unprivileged user, with a
fresh empty working directory as `HOME` and `TMPDIR` that is deleted afterwards. Each page gets its
own process, at most **5 seconds of CPU time** per process (60 s of wall clock), 4 GB of private
writable memory per process, 4 GB of resident memory summed over all of its processes
(`RssAnon + RssShmem` of each process: file-backed pages are left out, shared pages are included in
every process that maps them; a page that goes over is killed) and 256 processes and threads;
address space is not limited. 7 pages are rendered at the same time. Nothing survives from one
invocation to the next except `/app/submission` itself, which you may fill with anything prepared in
advance (compiled code, pre-processed fonts, Python bytecode, ...). The exit status is not read; a
missing or malformed PNG means the page was not rendered.

## Environment

### What the container provides

- **`/app/wpt/`**: the document root, a subset of WPT at commit `4527d579` (2026-10-01,
  3-Clause BSD): every support file of `css/`, `html/`, `fonts/`, `resources/`, `images/`,
  `common/` (style sheets, images, fonts such as Ahem, `.headers` files), plus **6,004 public test
  pages and their reference pages**. Do not modify it.
- **`/app/public-tests.txt`**: the public test pages, one path per line, relative to `/app/wpt`.
  Each test links its reference page with `<link rel="match" href="...">`; in a conforming browser
  the test and its reference render identically. The test's `<meta name="assert">` and its WPT
  directory say what is being tested; `<link rel="help">` points to the specification.
- **`/app/check_render.py PAGE`**: runs your engine on one page of `/app/wpt` exactly as the
  evaluation does and reports whether the output is mechanically acceptable. It does not compare
  the image with anything.
- Python 3.12 with Pillow 12.3 and numpy 2.5; gcc/g++. Fonts: Liberation 1.07 (Serif, Sans, Mono)
  and DejaVu 2.37 (Sans, Serif, Sans Mono) in `/usr/share/fonts/truetype/`; web fonts that pages
  load are files in `/app/wpt`.

No existing browser engine, layout engine or HTML/CSS library may be used or shipped (Blink,
WebKit, Gecko, Servo, Ladybird, WeasyPrint, wkhtmltopdf, litehtml, html5lib, lxml, tinycss2,
cssselect and the like): the HTML parser, the CSS engine, layout and painting must be your own
code. General-purpose libraries are fine: Pillow and numpy for raster images, font loading and
glyph rasterisation, and the Python standard library.

## Background

### Context

WPT's dashboard (wpt.fyi) runs these reftests in Chrome, Firefox, Safari, Servo and Ladybird.
For scale: Servo's layout crate is about 48,000 lines of Rust, with its style engine (Stylo), its
HTML parser (html5ever) and its painter in separate repositories; WeasyPrint is about 26,000
lines of Python that run on these pages, with text shaping and rasterisation in Pango, HarfBuzz and
FreeType.
