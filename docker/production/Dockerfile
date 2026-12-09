# The HTML documentation, served under /static/docs/ and linked from the
# startpage. Built here, in a throwaway stage with the `docs` dependency group,
# so that the image itself needs no Sphinx: none of its containers builds it.
FROM python:3.13-trixie AS docs
WORKDIR /src
COPY ./pyproject.toml ./uv.lock /src/
RUN pip install uv && uv export --only-group docs -o requirements-docs.txt \
    && pip install -r requirements-docs.txt
# All of it: autodoc imports `kompass.rules` from the Django project directory.
COPY . /src
# The docs name the version the image is stamped with; see the end of `base`.
ARG KOMPASS_VERSION=""
RUN KOMPASS_VERSION=$KOMPASS_VERSION sphinx-build -b html docs/source /docs-html

FROM python:3.13-trixie AS base

# install additional dependencies
RUN apt-get update && apt-get install -y gettext texlive texlive-fonts-extra pandoc

# `mysql` and `mysqldump`, with which the parallel test run copies the test database
# for each worker (and `manage.py dbshell` connects). A layer of its own, so the
# one above, which is by far the largest, stays cached.
RUN apt-get update && apt-get install -y --no-install-recommends mariadb-client \
    && rm -rf /var/lib/apt/lists/*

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

# The pilot frontend's uwsgi gets its own socket directory, so its worker pool
# is separate from the one serving the existing site.
RUN mkdir -p /tmp/uwsgi-spa && chown -R app:app /tmp/uwsgi-spa

WORKDIR /app
USER app

# add .local/bin to PATH
ENV PATH="/app/.local/bin:$PATH"

# install requirements: the application's own, without the `dev` and `docs`
# dependency groups (coverage, Sphinx), which it never imports.
COPY --chown=app:app ./pyproject.toml ./uv.lock /app/
RUN pip install uv && uv export --no-dev -o requirements.txt && pip install -r requirements.txt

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
# Scoped to the project tree: from `/app` the walk would also take in the
# ~1600 third-party catalogues under `/app/.local`, and a single one of them
# failing `msgfmt --check-format` would fail the build.
RUN cd jdav_web && python manage.py compilemessages --locale de

# Which Kompass this image is, read by `settings.KOMPASS_VERSION` and
# `KOMPASS_BUILD_SHA` and served by `/api/startpage/public/site`. The build
# workflow passes the release version for a tag build and the commit for every
# build. Declared last so a new commit does not invalidate the layers above.
# Left empty, the version falls back to pyproject.toml.
ARG KOMPASS_VERSION=""
ARG KOMPASS_BUILD_SHA=""
ENV KOMPASS_VERSION=$KOMPASS_VERSION \
    KOMPASS_BUILD_SHA=$KOMPASS_BUILD_SHA

# The image CI runs the test suite in: the production image plus `coverage`
# (the `dev` group). Built with `--target test`; nothing publishes it.
FROM base AS test
RUN uv export --only-group dev -o requirements-dev.txt && pip install -r requirements-dev.txt

# Last, so that a build without `--target` (docker compose, a deployment's own
# build) gets the production image.
FROM base AS production
