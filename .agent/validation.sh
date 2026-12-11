#!/usr/bin/env bash
#
# What an agent's work has to pass before the task is considered done.
#
# Everything here runs on `uv` alone, in a single container with no services beside it. The
# previous version shelled out to `make`, which runs the tests through `docker compose` — four
# services, built images, a MariaDB — and an agent has no Docker socket and no capabilities to
# get one. It failed at line 12 with `pre-commit: command not found`, three retries deep, on
# every task.
#
# The tools this does need — gettext for the catalogues, pdflatex and pandoc for the documents
# the tests generate — are in docker/agent/Dockerfile, which `.agent/config.json` names as the
# image a task runs in. Nothing here guards against their absence: an image that lacks them
# cannot validate this project, and saying so by failing is better than skipping checks.
#
# The fuller check still exists and still runs: CI builds docker/production as `kompass:test`
# and runs `make test-only` against MariaDB, memcached and Redis, which is also what `make test`
# does locally. What runs here is the subset that needs no services — worth more than a check
# that cannot run at all, and not a replacement for the one that can.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

# The task runner may run a copy of this script kept outside the checkout. Then the directory
# above it is no repository, and the checkout is the one the script was started in, or
# /task/work, where a task's checkout lives.
if ! git rev-parse --git-dir >/dev/null 2>&1; then
  cd "$OLDPWD"
  git rev-parse --git-dir >/dev/null 2>&1 || cd /task/work
  cd "$(git rev-parse --show-toplevel)"
fi

# Verify the worktree is clean
if ! [ -z "$(git status --porcelain)" ]; then
  echo "The working tree is not clean. Commit changes or discard if temporary."
  exit 1
fi

# Formatting and lint. `uvx` rather than a bare `pre-commit`: it is a developer tool rather than
# a dependency of the project, so it is not in the lock file and not in the environment.
uvx --python 3.13 pre-commit run --all-files

# The catalogues Django reads at runtime. `*.mo` is gitignored and not committed, so without
# this a test asserting a German string reads the English msgid instead -- a real failure in
# `contrib`, and nothing to do with the change being validated. docker/test's entrypoint does
# the same thing before its run, for the same reason.
(cd jdav_web && uv run --python 3.13 python manage.py compilemessages --locale de -v 0)

# Whether the `.po` sources are up to date with the code.
(cd jdav_web && uv run --python 3.13 python manage.py makemessages --locale de --no-location --no-obsolete)
if ! [ -z "$(git diff --name-only)" ]; then
  echo "'makemessages' reported that translation files are not up to date."
  git diff
  exit 1
fi

# Whether anything in them is still English. `makemessages` produces no diff for an entry whose
# `msgstr` is empty, and CI's fuzzy check does not look at one either, so a new string can reach a
# German deployment untranslated with every gate green -- which is how two explanatory sentences on
# the finance admin's new pages did. `--no-obsolete` because an obsolete entry (`#~`) is a string
# no code mentions any more: counting those would fail the build while printing nothing to fix.
UNTRANSLATED=0
for CATALOGUE in $(find . -name '*.po' -not -path './.venv/*' -not -path './node_modules/*'); do
  COUNT=$(msgattrib --untranslated --no-obsolete "$CATALOGUE" | grep -c '^msgid "' || true)
  if [ "$COUNT" -gt 0 ]; then
    echo "$CATALOGUE has untranslated entries:"
    msgattrib --untranslated --no-obsolete "$CATALOGUE" | grep '^msgid "' | grep -v '^msgid ""$'
    UNTRANSLATED=1
  fi
done
if [ "$UNTRANSLATED" -eq 1 ]; then
  echo "Translate them, or a German deployment reads the English source string."
  exit 1
fi

# Whether every model change has its migration. CI runs the same check.
(cd jdav_web && KOMPASS_CONFIG_DIR_PATH=../.agent/config \
  uv run --python 3.13 python manage.py makemigrations --check --dry-run -v 0)

# Whether frontend/openapi.json is the current export of the API. CI runs the same check.
(cd jdav_web && KOMPASS_CONFIG_DIR_PATH=../.agent/config \
  uv run --python 3.13 python export_openapi.py)
if ! [ -z "$(git diff --name-only)" ]; then
  echo "frontend/openapi.json is stale: re-export it with jdav_web/export_openapi.py."
  git diff --stat
  exit 1
fi

# Tests, against SQLite and an in-process cache -- see .agent/config/settings.toml. The app list
# is docker/test/entrypoint-master.sh's, so the two run the same suite.
cd jdav_web
KOMPASS_CONFIG_DIR_PATH=../.agent/config \
  uv run --python 3.13 python manage.py test \
  startpage finance members contrib logindata mailer notify material equipment ludwigsburgalpin feedback audit access \
  test_data jdav_web \
  --noinput -v "${DJANGO_TEST_VERBOSITY:-1}" --parallel "${DJANGO_TEST_PARALLEL:-auto}"
