# ruff: noqa F821

# Which Kompass this is. The image build stamps the release version and the
# commit it was built from into the environment (see
# docker/production/Dockerfile); a checkout that was not built that way, such
# as a development container, reads the version from pyproject.toml and has no
# build sha.
KOMPASS_VERSION = os.environ.get("KOMPASS_VERSION", "") or _project_version(
    os.path.join(BASE_DIR, os.pardir, "pyproject.toml")
)
KOMPASS_BUILD_SHA = os.environ.get("KOMPASS_BUILD_SHA", "")
