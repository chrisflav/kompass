.. _development_manual/releases:

========
Releases
========

Development happens on ``main``. A release is a version tag on a commit, and every version that
still receives fixes has a maintenance branch, so a fix can be shipped to an older version
without everything that has landed on ``main`` since.

Versions and branches
---------------------

- **Tags** are annotated and named ``vX.Y.Z``, for example ``v2.0.1``. The tag message says what
  the release contains. The version in ``pyproject.toml`` matches the tag.
- **Maintenance branches** are named ``release/X.Y`` and start from a commit on ``main``. Fixes
  for that version land there and are released as new ``vX.Y.Z`` tags on the branch.
- **Fixes go to main first.** A fix is merged into ``main`` and then *backported* into the
  release branches that need it, never the other way around, so ``main`` never lacks a fix that a
  release has.

Docker images of a release
--------------------------

Pushing a ``v*`` tag runs the :ref:`build and test <development_manual/ci>` workflow for the
tagged commit: it builds the images, runs the full test suite with the coverage check, and only
then publishes them. The app, nginx and SPA images (``ghcr.io/chrisflav/kompass``,
``ghcr.io/chrisflav/kompass-nginx`` and ``ghcr.io/chrisflav/kompass-spa``) always carry the same
tags:

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - Tag
     - Points to
   * - ``latest``
     - The newest commit on ``main``, released or not. A release tag never moves it, and neither
       do the ``main`` and ``main-<sha>`` tags.
   * - ``stable``
     - The highest released version (by semantic version, not by date). It moves with a final
       release that is newer than every release before it, so a backport release such as
       ``v2.0.4`` cut after ``v2.1.0`` leaves it on ``2.1.0``.
   * - ``X.Y`` (``2.1``)
     - The highest release of the ``X.Y`` line: it takes in the line's fixes, never a new
       minor or major version. A rebuild of an older patch release leaves it alone.
   * - ``X.Y.Z`` (``2.1.0``)
     - Exactly that release. Also published as the tag's own name, ``vX.Y.Z``.
   * - ``X.Y.Z-rc.N`` (``2.1.0-rc.1``)
     - A release candidate, tagged ``vX.Y.Z-rc.N``. It moves neither ``X.Y`` nor ``stable``.

A deployment that should take in releases on its own pulls ``stable``, one that should only take
in fixes pulls ``X.Y``, and one that upgrades deliberately pins ``X.Y.Z``. The image reports the
version it is (see below), whichever tag it was pulled by.

Which tags a version tag gets is decided by ``.github/scripts/release_tags.py`` from the ``v*``
tags in the repository at the start of the build; ``python3 -m unittest discover -s
.github/scripts`` runs its tests, and so does every build. Two release tags pushed at the same
time can race for ``stable`` and ``X.Y``: push them one after the other.

.. important::

   GitHub runs the workflow **from the tagged commit**, not from ``main``. A release branch only
   publishes images for its tags if it already contains the workflow that does so (added in
   #355). A branch cut from an older commit needs that change backported before its first tag is
   pushed; otherwise the tag push runs nothing. Likewise, a tag only gets the ``X.Y.Z``, ``X.Y``
   and ``stable`` tags if its branch contains ``.github/scripts/release_tags.py`` and the step
   that runs it; without them it is published as ``vX.Y.Z`` only.

Which version is running
------------------------

Every image knows which Kompass it is. The build workflow passes two build arguments into the
application image, which ``docker/production/Dockerfile`` turns into environment variables:

- ``KOMPASS_VERSION`` -- for a tag build the tag without its ``v`` (``v2.0.2`` stamps ``2.0.2``),
  empty for every other build;
- ``KOMPASS_BUILD_SHA`` -- the commit the image was built from, for every build.

The settings read them into ``settings.KOMPASS_VERSION`` and ``settings.KOMPASS_BUILD_SHA``
(``jdav_web/settings/components/version.py``). Where ``KOMPASS_VERSION`` is empty -- an image
built from ``main`` or a pull request, or a development checkout -- the version is the
``version`` in ``pyproject.toml``; the build sha then tells such an image apart from the release.
A checkout that was not built as an image has no build sha.

Both are served, without authentication, by ``GET /api/startpage/public/site`` as ``version`` and
``build_sha``, and the Kompass frontend shows them in the footer of every page, for example
``JDAV Ludwigsburg · Kompass 2.0.2 (15cb252)``. A bug report should name that line. The finance
engine records the same version with every imported ruleset.

Backporting a fix
-----------------

Once the fix is merged into ``main``:

1. Create a branch off the release branch, preferably in a separate worktree so that the
   development environment keeps running on its own checkout, and cherry-pick the fix's commits:

   .. code-block:: bash

      git fetch origin
      git worktree add -b backport/<topic> ../kompass-backport origin/release/2.0
      cd ../kompass-backport
      git cherry-pick <commit>...

   Use ``git cherry-pick -x`` for commits that are not part of the fix itself (such as a CI
   change the old branch also needs), so the backported commit records where it came from.

2. Open a pull request **into the release branch** (``--base release/2.0``). The CI workflows
   run for pull requests into any branch, so the backport is tested against the old code base,
   with the same coverage and translation checks as ``main``.

3. Merge it. The repository only allows squash merges, so the backport lands as one commit:
   name each of its parts and where it came from in the squash message.

Cutting a release
-----------------

1. Make sure the release branch contains everything the release should, and that ``version`` in
   ``pyproject.toml`` is the version to tag.
2. Tag the head of the release branch and push the tag:

   .. code-block:: bash

      git fetch origin
      git tag -a v2.0.2 origin/release/2.0     # the editor opens for the tag message
      git push origin v2.0.2

3. Watch the "Build and Test (Internal)" run for the tag. Its "Select release tags" step prints
   the tags it adds besides the tag's own name. Once it succeeds, the three images are on GHCR
   under those tags.

To start a new maintenance branch, push the commit on ``main`` it should start from:

.. code-block:: bash

   git push origin <commit>:refs/heads/release/X.Y
