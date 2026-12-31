# The image is assembled from throwaway stages, so that what is only needed to
# build it (a compiler, header files, Sphinx, the whole of texlive-fonts-extra)
# never ends up in it. `base` starts from the slim Python image and copies in
# what the stages before it produced.

# The HTML documentation, served under /static/docs/ and linked from the
# startpage. Built here, in a throwaway stage with the `docs` dependency group,
# so that the image itself needs no Sphinx: none of its containers builds it.
FROM python:3.13-trixie@sha256:c755b9da2bbf247d2ee0b9ea65436657f28b6e16fe086a8f5a3db99eea1d46de AS docs
WORKDIR /src
COPY ./pyproject.toml ./uv.lock /src/
RUN pip install --no-cache-dir uv && uv export --only-group docs -o requirements-docs.txt \
    && pip install --no-cache-dir -r requirements-docs.txt
# All of it: autodoc imports `kompass.rules` from the Django project directory.
COPY . /src
# The docs name the version the image is stamped with; see the end of `base`.
ARG KOMPASS_VERSION=""
RUN KOMPASS_VERSION=$KOMPASS_VERSION sphinx-build -b html docs/source /docs-html

# The Python dependencies, in a virtual environment under /opt/venv that `base`
# copies as it is. `mysqlclient` and `uwsgi` are source-only on PyPI, and the
# full Python image has the compiler and the header files they build against.
FROM python:3.13-trixie@sha256:c755b9da2bbf247d2ee0b9ea65436657f28b6e16fe086a8f5a3db99eea1d46de AS python
COPY ./pyproject.toml ./uv.lock /src/
# The application's own requirements, without the `dev` and `docs` dependency
# groups (coverage, Sphinx), which it never imports. `uv` itself goes into the
# environment as well: the configuration template's rules check runs `uvx`
# inside the image (deploy/config-template/.github/workflows/check-rules.yml).
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir uv \
    && cd /src \
    && /opt/venv/bin/uv export --no-dev -o /requirements.txt \
    && /opt/venv/bin/uv export --only-group dev -o /requirements-dev.txt \
    && /opt/venv/bin/pip install --no-cache-dir -r /requirements.txt
# The Debian packages of the shared libraries the compiled modules link
# against (libmariadb for `mysqlclient`, libxml2 and others for `uwsgi`), for
# `base` to install. Read off the binaries, so that a new dependency, or a
# `uwsgi` that links something new, cannot leave the image with a module that
# fails to load. The script fails the build when it cannot account for a
# library; `base` checks the result again.
COPY ./docker/production/runtime-packages.sh /tmp/
RUN /tmp/runtime-packages.sh > /runtime-packages.txt \
    && test -s /runtime-packages.txt \
    && cat /runtime-packages.txt

# The few TeX Live packages the document templates load that Debian only ships
# inside very large collections: `cmbright` and its Type 1 fonts `hfbright`
# from texlive-fonts-extra (1.4 GB installed); `ltablex`, `makebarcode`,
# `pbox`, `textpos` and `titlesec` from texlive-latex-extra; and `pgf` (which
# `tikz` is part of) from texlive-pictures. `pgf` needs no other package at
# runtime: `xcolor` is in texlive-latex-recommended, installed below already.
# Taken out of the Debian packages into a TEXMFLOCAL tree for `base` to copy.
# docker/production/tex-check.tex lists what the templates use. All stages
# install from trixie, but each is cached on its own, so the copies can come
# from an older point release than the TeX Live in `base` until the cache is
# rebuilt; the check in `base` compiles them against it.
FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS tex-extras
RUN apt-get update \
    && mkdir -p /tmp/debs /tmp/root && cd /tmp/debs \
    && apt-get download texlive-fonts-extra texlive-latex-extra texlive-pictures \
    && dpkg-deb --fsys-tarfile texlive-fonts-extra_*.deb | tar -x -C /tmp/root --wildcards \
        './usr/share/texlive/texmf-dist/*/cmbright/*' \
        './usr/share/texlive/texmf-dist/*/hfbright/*' \
    && dpkg-deb --fsys-tarfile texlive-latex-extra_*.deb | tar -x -C /tmp/root --wildcards \
        './usr/share/texlive/texmf-dist/tex/latex/ltablex/*' \
        './usr/share/texlive/texmf-dist/tex/latex/makebarcode/*' \
        './usr/share/texlive/texmf-dist/tex/latex/pbox/*' \
        './usr/share/texlive/texmf-dist/tex/latex/textpos/*' \
        './usr/share/texlive/texmf-dist/tex/latex/titlesec/*' \
    && dpkg-deb --fsys-tarfile texlive-pictures_*.deb | tar -x -C /tmp/root --wildcards \
        './usr/share/texlive/texmf-dist/tex/generic/pgf/*' \
        './usr/share/texlive/texmf-dist/tex/latex/pgf/*' \
    && mv /tmp/root/usr/share/texlive/texmf-dist /texmf \
    && rm -rf /texmf/doc /texmf/source /tmp/debs /tmp/root /var/lib/apt/lists/*

FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS base

# Fail a `RUN` whose pipeline fails anywhere, not only in its last command.
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# What the application runs besides Python:
#
#   gettext                     `compilemessages` (msgfmt), here and in entrypoint-master.sh
#   pandoc                      the .docx seminar report
#   texlive-latex-base,         `pdflatex` and the packages of every PDF the
#   texlive-latex-recommended,  members, finance and equipment apps produce;
#   texlive-fonts-recommended   the rest comes from the `tex-extras` stage
#   mariadb-client              `mysql` and `mysqldump`, with which the parallel
#                               test run copies the test database for each
#                               worker (and `manage.py dbshell` connects)
#   libjemalloc2                the memory allocator of every process, see below
#
# `--no-install-recommends` matters most here: pandoc and texlive recommend
# XeTeX, LuaTeX and their fonts, none of which a template uses.
RUN apt-get update && apt-get install -y --no-install-recommends \
        gettext \
        pandoc \
        texlive-latex-base \
        texlive-latex-recommended \
        texlive-fonts-recommended \
        mariadb-client \
        libjemalloc2 \
    && rm -rf /var/lib/apt/lists/* \
    && ln -s "$(dpkg -L libjemalloc2 | grep '/libjemalloc\.so\.2$')" /usr/local/lib/libjemalloc.so.2

# Into TEXMFLOCAL, then indexed, and the `hfbright` font map enabled. The
# updmap.cfg Debian generates comes first and names only the maps of installed
# packages, so the map is enabled in /etc/texmf/web2c/updmap.cfg, which comes
# before both.
COPY --from=tex-extras /texmf /usr/local/share/texmf
RUN mktexlsr && updmap-sys --enable Map=hfbright.map

# The shared libraries the Python dependencies link against; see the `python`
# stage.
COPY --from=python /runtime-packages.txt /tmp/runtime-packages.txt
RUN apt-get update \
    && xargs -a /tmp/runtime-packages.txt apt-get install -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* /tmp/runtime-packages.txt

# create user
RUN groupadd -g 501 app && useradd -g 501 -u 501 -m -d /app app

# create static directory and set permissions, when doing this before mounting a named volume
# in docker-compose.yaml, the permissions are inherited during the mount.
RUN mkdir -p /var/www/jdav_web/static && chown -R app:app /var/www/jdav_web/static

# create media directory and set permissions, so that the celery worker can render PDFs
# here in deployments that do not mount anything over it. Where ./media is bind mounted in
# docker-compose.yaml, the ownership of the host directory applies instead.
RUN mkdir -p /var/www/jdav_web/media && chown -R app:app /var/www/jdav_web/media

# create static directory and set permissions, when doing this before mounting a named volume
# in docker-compose.yaml, the permissions are inherited during the mount.
RUN mkdir -p /tmp/uwsgi && chown -R app:app /tmp/uwsgi

# The frontend's uwsgi gets its own socket directory, so its worker pool is
# separate from the one serving the old administration.
RUN mkdir -p /tmp/uwsgi-spa && chown -R app:app /tmp/uwsgi-spa

# The Python dependencies, from the `python` stage. First on PATH, so that
# `python`, `celery`, `uwsgi` and `uv` in the entrypoints are the environment's.
COPY --from=python /opt/venv /opt/venv
ENV VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app
USER app

# Every compiled module and `uwsgi` finds its shared libraries (the script
# from the `python` stage fails on one that is not found), and the modules
# load, as the user the containers run as.
COPY ./docker/production/runtime-packages.sh /tmp/
RUN /tmp/runtime-packages.sh > /dev/null \
    && python -c 'import MySQLdb, PIL._imaging, psycopg; psycopg.pq.version()' \
    && uwsgi --version

# Compile a document with every package and font the templates use, as the
# application user, and fail the build if one is missing or a font would only
# be a bitmap (a `.pk` file in place of the `.pfb` outline). The suite
# compiles each template as well; this catches a broken TeX before it runs.
COPY --chown=app:app ./docker/production/tex-check.tex /tmp/
RUN mkdir /tmp/tex-check && cd /tmp/tex-check \
    && max_print_line=10000 pdflatex -interaction=nonstopmode -halt-on-error /tmp/tex-check.tex \
    && grep -q 'hfbr10\.pfb' tex-check.log \
    && ! grep -qE '[0-9]+pk>' tex-check.log \
    && rm -rf /tmp/tex-check /tmp/tex-check.tex

COPY --chown=app:app . /app

# Into the project's static directory, where `collectstatic` (in
# entrypoint-master.sh) picks them up for /static/docs/.
COPY --from=docs --chown=app:app /docs-html /app/jdav_web/static/docs

# Compile the German catalogues into the image rather than into one container's
# filesystem. `.mo` files are gitignored and `.dockerignore`d, so the build
# context carries only the `.po` sources, and five containers run from this
# image with entrypoints of their own: `spa_master` serves the SPA's `/api`,
# the celery worker renders PDFs and mail, `lmtp` receives it. None of them
# compiles, so every translated string they produced fell back to its English
# msgid.
#
# Scoped to the project tree: the third-party catalogues under /opt/venv are
# compiled already, and a single one of them failing `msgfmt --check-format`
# would fail the build.
RUN cd jdav_web && python manage.py compilemessages --locale de

# jemalloc in place of glibc's malloc. Python keeps its small objects in its own
# pools, but everything larger (query results, response bodies, the strings of a
# rendered document) comes from malloc, and glibc's holds on to what a request
# used long after it is freed. jemalloc hands it back to the system sooner:
# the frontend's uwsgi pool settles ~100 MB (12 %) lower under load, at the
# same speed. A deployment can switch it off with an empty LD_PRELOAD in the
# container's environment.
#
# Set once the image is built, so that the build steps above (apt, TeX, the
# library check, compilemessages) run with the allocator they were made for.
# The `test` stage inherits it: the suite runs with the allocator production
# runs with. The check fails the build if the library is not loaded: a
# preload that fails is only a warning of the dynamic linker.
ENV LD_PRELOAD=/usr/local/lib/libjemalloc.so.2
RUN python -c "assert 'libjemalloc' in open('/proc/self/maps').read()"

# Which Kompass this image is, read by `settings.KOMPASS_VERSION` and
# `KOMPASS_BUILD_SHA` and served by `/api/startpage/public/site`. The build
# workflow passes the release version for a tag build and the commit for every
# build. Declared last so a new commit does not invalidate the layers above.
# Left empty, the version falls back to pyproject.toml.
ARG KOMPASS_VERSION=""
ARG KOMPASS_BUILD_SHA=""
ENV KOMPASS_VERSION=$KOMPASS_VERSION \
    KOMPASS_BUILD_SHA=$KOMPASS_BUILD_SHA

# The image the test suite runs in: the production image plus `coverage` (the
# `dev` group). Built with `--target test`, by CI and by docker/test; nothing
# publishes it.
FROM base AS test
COPY --from=python /requirements-dev.txt /tmp/requirements-dev.txt
USER root
RUN pip install --no-cache-dir -r /tmp/requirements-dev.txt && rm /tmp/requirements-dev.txt
USER app

# Last, so that a build without `--target` (docker compose, a deployment's own
# build) gets the production image.
FROM base AS production
