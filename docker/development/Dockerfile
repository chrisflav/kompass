FROM python:3.13-trixie

# install additional dependencies
RUN apt-get update && apt-get install -y gettext texlive texlive-fonts-extra pandoc

WORKDIR /app

# install requirements
COPY ./pyproject.toml ./uv.lock /app/
# with the `dev` group (coverage, for `make dev test`) and the `docs` group (Sphinx, for
# `make dev docs`)
RUN pip install uv && uv export --group docs -o requirements.txt && pip install -r requirements.txt

ARG GID
ARG UID
ARG USER

RUN if ! getent group $GID > /dev/null 2>&1; then \
        groupadd -g $GID $USER; \
    fi && \
    useradd -g $GID -u $UID -m -d /app $USER

USER $USER

COPY ./docker /app/docker
