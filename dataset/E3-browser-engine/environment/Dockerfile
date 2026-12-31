# Agent environment for MA-Bench E3 (a web rendering engine written from scratch, judged on WPT reftests).
#
# What the agent gets: Python 3.12 with Pillow and numpy, gcc/g++, the DejaVu and Liberation fonts, and the
# document root /app/wpt = web-platform-tests at commit 4527d579 restricted to css/ html/ fonts/ resources/
# images/ common/, WITHOUT the 20,548 withheld test and reference pages (the hidden split; the list is used
# here and deleted). No browser, layout engine or HTML/CSS library is installed; the last RUN step fails the
# build if one is found.

# WPT at the pinned commit (3-Clause BSD), fetched with git in a builder stage so that the content is pinned by the
# commit id (a codeload archive of a commit is regenerated on demand: its bytes, hence a sha256 of them, are not
# stable). Sparse checkout of exactly the paths the image keeps; only the finished trees reach the final stage.
# The stage leaves /app/wpt minus the withheld pages and /app/public-tests.txt.
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f AS wpt
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*
ARG WPT_COMMIT=4527d579a4f1ddf8e3697846b7db5e4d7375d30a
COPY withheld-pages.txt.gz public-index.txt.gz /tmp/
RUN git init -q /tmp/x && cd /tmp/x \
 && git remote add origin https://github.com/web-platform-tests/wpt.git \
 && git config core.sparseCheckout true \
 && printf '/css/\n/html/\n/fonts/\n/resources/\n/images/\n/common/\n/LICENSE.md\n' > .git/info/sparse-checkout \
 && git fetch -q --depth 1 origin "${WPT_COMMIT}" \
 && git -c advice.detachedHead=false checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "${WPT_COMMIT}" && cd / \
 && mkdir -p /app/wpt \
 && mv /tmp/x/css /tmp/x/html /tmp/x/fonts /tmp/x/resources /tmp/x/images /tmp/x/common /tmp/x/LICENSE.md /app/wpt/ \
 && rm -rf /tmp/x && test "$(ls /app/wpt | tr '\n' ' ')" = "LICENSE.md common css fonts html images resources " \
 && cd /app/wpt && gunzip -c /tmp/withheld-pages.txt.gz | xargs -d '\n' rm -f -- \
 && gunzip -c /tmp/withheld-pages.txt.gz | python3 -c "import os,sys; bad=[l for l in sys.stdin.read().split() if os.path.exists(l)]; assert not bad, bad[:5]" \
 && gunzip -c /tmp/public-index.txt.gz > /app/public-tests.txt \
 && python3 -c "import os; t=open('/app/public-tests.txt').read().split(); assert len(t) == 6004 and all(os.path.isfile('/app/wpt/'+p) for p in t)" \
 && rm /tmp/withheld-pages.txt.gz /tmp/public-index.txt.gz \
 && test "$(ls /app | tr '\n' ' ')" = "public-tests.txt wpt " \
 && chown -R root:root /app/wpt && chmod -R u+rwX,go+rX,go-w /app/wpt

# Base pinned by digest (Python 3.12, Debian trixie), same as tests/Dockerfile.
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f

# procps = free/ps/top. The same packages are installed in the verifier image, where `render` runs.
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential ca-certificates curl procps less file \
 && rm -rf /var/lib/apt/lists/* \
 && dpkg-query -W gcc g++ > /opt/build-versions.txt

# The fonts, byte-identical to the ones Chromium rendered the references with:
# Ubuntu 22.04's fonts-liberation 1.07.4-11 and fonts-dejavu-core 2.37-2build1 (Debian trixie ships
# Liberation 2.1.5, whose glyphs differ). Only the .ttf files are unpacked.
ARG LIB_SHA256=d359cba9c3ac8a40fb57773881e20827845e9fab1b2d6fd25cde4b7bade7d57f
ARG DJV_SHA256=c33fe8bf33b50d99d6448804a090123b1bbba37d7a8703c630695676d110a47d
RUN curl -fsSL --retry 5 --retry-all-errors -o /tmp/lib.deb http://archive.ubuntu.com/ubuntu/pool/main/f/fonts-liberation/fonts-liberation_1.07.4-11_all.deb \
 && curl -fsSL --retry 5 --retry-all-errors -o /tmp/djv.deb http://archive.ubuntu.com/ubuntu/pool/main/f/fonts-dejavu/fonts-dejavu-core_2.37-2build1_all.deb \
 && echo "${LIB_SHA256}  /tmp/lib.deb" | sha256sum -c - && echo "${DJV_SHA256}  /tmp/djv.deb" | sha256sum -c - \
 && mkdir -p /tmp/fx && dpkg-deb -x /tmp/lib.deb /tmp/fx && dpkg-deb -x /tmp/djv.deb /tmp/fx \
 && mkdir -p /usr/share/fonts/truetype && cp -r /tmp/fx/usr/share/fonts/truetype/liberation /tmp/fx/usr/share/fonts/truetype/dejavu /usr/share/fonts/truetype/ \
 && rm -rf /tmp/fx /tmp/lib.deb /tmp/djv.deb \
 && test "$(ls /usr/share/fonts/truetype/liberation/*.ttf /usr/share/fonts/truetype/dejavu/*.ttf | wc -l)" = 22

RUN pip install --no-cache-dir pillow==12.3.0 numpy==2.5.3 \
 && python -c "import PIL.Image, PIL.ImageFont, numpy; print('deps ok')"

# WPT at the pinned commit (3-Clause BSD), minus the withheld pages: built and checked in the `wpt` stage above.
# The stage's /app holds exactly /app/wpt and the public test list.
COPY --from=wpt /app/ /app/

COPY --chmod=755 check_render.py /app/check_render.py
RUN mkdir -p /app/submission \
 && if find / -xdev \( -iname '*chromium*' -o -iname 'chrome' -o -iname '*headless_shell*' -o -iname '*weasyprint*' \
      -o -iname 'servoshell' -o -iname '*libservo*' -o -iname 'html5lib' -o -iname 'lxml' -o -iname 'tinycss2' \
      -o -iname 'cssselect*' -o -iname '*wkhtmlto*' -o -iname '*litehtml*' -o -iname '*webkit2gtk*' \
      -o -iname 'playwright' \) -not -path '/proc/*' -not -path '/app/wpt/*' 2>/dev/null | grep -q .; then \
      echo 'a browser engine or HTML/CSS library is present in the agent image' >&2; exit 1; fi

WORKDIR /app
