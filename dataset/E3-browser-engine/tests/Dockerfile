# Verifier image for MA-Bench E3 (a web rendering engine written from scratch, judged on WPT reftests).
# Built from tests/ only. It owns everything the agent never sees: the hidden test and reference pages,
# the table of scored tests with their valid decoys (decided offline with Chromium; no browser is in this
# image), Chromium's 50x38 thumbnails of the references, and the grader. The only input taken from the
# agent is /app/submission (task.toml artifacts). Base pinned by digest, same as environment/.

# WPT at the pinned commit (3-Clause BSD), fetched with git in a builder stage so that the content is pinned by the
# commit id (a codeload archive of a commit is regenerated on demand: its bytes, hence a sha256 of them, are not
# stable). Sparse checkout of exactly the paths the image keeps; only the finished trees reach the final stage.
# The stage leaves the document root /opt/e3/wpt and the hidden scored pages /tests/data/pages.
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f AS wpt
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*
ARG WPT_COMMIT=4527d579a4f1ddf8e3697846b7db5e4d7375d30a
COPY --chmod=644 data/suite.json data/candidate-pages.txt.gz /tests/data/
RUN git init -q /tmp/x && cd /tmp/x \
 && git remote add origin https://github.com/web-platform-tests/wpt.git \
 && git config core.sparseCheckout true \
 && printf '/css/\n/html/\n/fonts/\n/resources/\n/images/\n/common/\n/LICENSE.md\n' > .git/info/sparse-checkout \
 && git fetch -q --depth 1 origin "${WPT_COMMIT}" \
 && git -c advice.detachedHead=false checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "${WPT_COMMIT}" && cd / \
 && mkdir -p /tmp/w /opt/e3/wpt /tests/data/pages \
 && mv /tmp/x/css /tmp/x/html /tmp/x/fonts /tmp/x/resources /tmp/x/images /tmp/x/common /tmp/w/ && rm -rf /tmp/x \
 && test "$(ls /tmp/w | tr '\n' ' ')" = "common css fonts html images resources " \
 && python3 -c "import json,os,shutil; s=json.load(open('/tests/data/suite.json')); ps={t['path'] for t in s['tests']}|{r['path'] for r in s['refs'].values()}; [os.makedirs(os.path.dirname('/tests/data/pages/'+p),exist_ok=True) or shutil.copyfile('/tmp/w/'+p,'/tests/data/pages/'+p) for p in sorted(ps)]; print(len(ps),'hidden pages')" \
 && cd /tmp/w && gunzip -c /tests/data/candidate-pages.txt.gz | xargs -d '\n' rm -f -- \
 && cp -a /tmp/w/. /opt/e3/wpt/ && rm -rf /tmp/w \
 && chown -R root:root /opt/e3 && chmod -R u+rwX,go+rX,go-w /opt/e3

FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f

# The submitted `render` runs here, so this image carries the agent image's runtime: the same base, the same
# Debian packages, the same fonts and the same Python packages at the same versions.
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential ca-certificates curl procps less file \
 && rm -rf /var/lib/apt/lists/* \
 && dpkg-query -W gcc g++ > /opt/build-versions.txt \
 && command -v setpriv prlimit pkill pgrep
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

# 16 slot users (test.sh runs 7 of them on the 8-CPU verifier): each page is rendered by one of them, never two
# pages of a slot at a time.
RUN for k in $(seq 0 15); do n=$(printf 'e3r%02d' $k); groupadd -g $((61000 + k)) $n \
      && useradd -u $((61000 + k)) -g $((61000 + k)) -M -d /nonexistent -s /usr/sbin/nologin $n; done

# WPT at the pinned commit (3-Clause BSD): the document root /opt/e3/wpt holds every file of css/ html/
# fonts/ resources/ images/ common/ EXCEPT the candidate pages (tests and references, public or hidden);
# a scored page is staged into it, alone, only while it is being rendered. /tests/data/pages holds the hidden
# scored pages (root-only). Both trees are built in the `wpt` stage above; grade.py checks their pinned digests.
COPY --chmod=644 data/ /tests/data/
COPY --from=wpt /tests/data/pages /tests/data/pages
COPY --from=wpt /opt/e3/wpt /opt/e3/wpt

COPY --chmod=755 test.sh /tests/test.sh
COPY --chmod=644 grade.py p3lib.py decoys.py /tests/
# The grader, its data and the hidden pages are root-only: the submission runs as the e3r* users and must
# not be able to read any of them.
RUN chown -R root:root /tests && chmod -R go-rwx /tests && chmod 700 /tests && chmod 755 /tests/test.sh
WORKDIR /app
