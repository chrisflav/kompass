FROM python:3.13-trixie@sha256:c755b9da2bbf247d2ee0b9ea65436657f28b6e16fe086a8f5a3db99eea1d46de

# install additional dependencies: the full TeX collections rather than the
# production image's selection (docker/production/Dockerfile), so a template
# under development can try out any package
RUN apt-get update && apt-get install -y --no-install-recommends \
        gettext pandoc texlive texlive-fonts-extra texlive-latex-extra \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# install requirements
COPY ./pyproject.toml ./uv.lock /app/
# with the `dev` group (coverage, for `make dev test`) and the `docs` group (Sphinx, for
# `make dev docs`)
RUN pip install --no-cache-dir uv && uv export --group docs -o requirements.txt \
    && pip install --no-cache-dir -r requirements.txt

ARG GID
ARG UID
ARG USER

RUN if ! getent group $GID > /dev/null 2>&1; then \
        groupadd -g $GID $USER; \
    fi && \
    useradd -g $GID -u $UID -m -d /app $USER

USER $USER

COPY ./docker /app/docker
