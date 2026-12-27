.. _development_manual/ci:

=======================
Continuous Integration
=======================

Every pull request and every commit on ``main`` is validated by a set of GitHub Actions workflows.
All checks must pass before a pull request can be merged. Pull requests into a release branch
(``release/X.Y``) run the same checks; see :ref:`development_manual/releases`.

Workflows
---------

Pre-commit checks
^^^^^^^^^^^^^^^^^

The ``pre-commit`` workflow runs on every pull request and every push to ``main``. It executes
all `pre-commit <https://pre-commit.com>`_ hooks on all files, which includes linting and
formatting of Python code via `ruff <https://docs.astral.sh/ruff/>`_.

Check translations
^^^^^^^^^^^^^^^^^^

The ``check-translations`` workflow runs on every pull request and every push to ``main``. It
regenerates the translation files using ``make uv translate`` and checks two things:

- The generated ``.po`` files must not differ from the committed files. If they do, the
  translation files are out of date and need to be regenerated and committed.
- No fuzzy markers may remain in any ``.po`` file.

See :ref:`development_manual/translations` for details on how to update translation files.

Build documentation
^^^^^^^^^^^^^^^^^^^

The ``build-docs`` workflow runs on every pull request and every push to ``main``. Its ``docs``
job builds the Sphinx documentation with a read-only token. A separate ``deploy`` job then
deploys the result to GitHub Pages, for ``main`` and for pull requests from a branch of this
repository. For such pull requests, a comment is posted with a link to the deployed documentation
preview. Pull requests from forks are built but not deployed; see :ref:`development_manual/ci/forks`.

Build and test
^^^^^^^^^^^^^^

The ``build-internal`` workflow runs on every pull request, every push to ``main`` and every
pushed version tag (``v*``). It builds the production Docker image and then:

- Run the full test suite.
- Enforce 100% test coverage. Any uncovered line causes the job to fail.

Only then are the app, nginx and SPA images published to GHCR, tagged after what was built:
``pr-<number>`` for a pull request, ``main``, ``main-<sha>`` and ``latest`` for ``main``, and the
tag's name (for example ``v2.0.1``) for a version tag. For pull requests, a comment is posted
with the tags of the built Docker images. See :ref:`development_manual/releases` for how
releases are tagged. Pull requests from forks are built and tested the same way, but publish
nothing; see :ref:`development_manual/ci/forks`.

See :ref:`development_manual/testing` for details on how to run the tests locally.

.. _development_manual/ci/forks:

Pull requests from forks
------------------------

A pull request from a fork runs every check under the ``pull_request`` event, like any other
pull request, but GitHub gives it a read-only token and no secrets. No workflow runs fork code
under ``pull_request_target``, which would execute it with write access and the repository's
secrets.

So a fork pull request gets the same build and test signal as an internal one: the production
image is built, the full test suite runs, the 100% coverage gate applies, the nginx and SPA
images are built and the documentation is built. Its checks carry the same names (``build /
build``, ``docs``, ...), so the same rules gate its merge. What it does not get:

- no images are pushed to GHCR, so there is no ``pr-<number>`` tag and no comment listing it;
- no documentation preview is deployed to GitHub Pages, and no comment links to one;
- it cannot be deployed to a staging server with the ``awaiting-deployment`` label.

To preview a fork pull request, push its branch to this repository and open a pull request
from there. For a first-time contributor, GitHub holds the workflows until a maintainer approves
them on the pull request.

Deploying pull requests to a staging server
--------------------------------------------

A pull request can be deployed to a staging server by adding the ``awaiting-deployment`` label
to it. This triggers the ``deploy-pr`` workflow, which deploys the pull request to the staging
server and posts a comment with the URL of the deployed instance.

The ``deploy-pr`` workflow is always dispatched on ``main``: the workflow that runs with the
``deploy-web`` environment and its secrets is ``main``'s copy, whatever the pull request
changes. It checks out no code; the staging server deploys the pull request's published
``pr-<number>`` images. Only an open pull request from a branch of this repository is deployed.

The ``deploy-web`` environment holds the secrets ``SSH_PRIVATE_KEY``, ``SSH_HOST``,
``SSH_USERNAME``, optionally ``SSH_PORT`` (22 if unset), and ``DEPLOY_KNOWN_HOSTS``: the staging
server's host key in ``known_hosts`` format, for instance the output of
``ssh-keyscan -p <port> <host>`` once its fingerprint has been checked against the one the server
itself reports (``ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub``). The workflow connects only
to a server presenting that key; without the secret it stops before connecting. The environment
should allow deployments from ``main`` only.
