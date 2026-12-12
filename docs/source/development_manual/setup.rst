.. _development_manual/setup:

=================
Development Setup
=================

The project is run with ``docker`` and all related files are in the ``docker/`` subfolder. Besides the actual Kompass
application, a database (postgresql) and a broker (redis) are setup and run in the docker container. No
external services are needed for running the development container.

Initial installation
--------------------

A working ``docker`` setup (with ``docker compose``) is required. For installation instructions see the
`docker manual <https://docs.docker.com/engine/install/>`_.

1. Clone the repository and change into the directory of the repository.

2. Add ``docker/development/docker.env`` (you may copy and rename the provided ``docker.env.example``) and ``docker/development/config/settings.toml`` file (you may copy and rename the provided ``settings.toml.example``).

3. Start docker using Make (recommended)

.. code-block:: bash

    make dev up

This runs the docker in your current shell, which is useful to see any log output. If you want to run
the development server in the background instead, use ``make dev up detach=true``.

During the initial run, the container is built and all dependencies are installed which can take a few minutes.
After successful installation, the Kompass initialization runs, which in particular sets up all tables in the
database.

If you need to rebuild the container (e.g. after changing the ``requirements.txt``), execute

.. code-block:: bash

    make dev build

4. Set up a superuser: in a separate shell, while the docker container is running, execute

.. code-block:: bash

    make dev createsuperuser

This creates a superuser with Kompass access. The development server serves Django on ``http://localhost:8000``;
the frontend runs separately with ``npm run dev`` in ``frontend/`` (see ``frontend/README.md``)
and is reached at ``http://localhost:5173``, where you sign in under ``/kompass`` with this user.

Alternative: Using docker compose directly
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

If you prefer to use ``docker compose`` commands directly instead of the Make targets, you need to manually
export the USER_ID, GROUP_ID, and USERNAME environment variables. These variables ensure that the owner of the
``/app/jdav_web`` directory in the Docker container matches your user, allowing automatic rebuilding upon
changes in the source.

.. code-block:: bash

    cd docker/development
    export USER_ID=$(id -u)
    export GROUP_ID=$(id -g)
    export USERNAME=$(id -un)
    docker compose up

You will need to export these variables every time you open a new shell before running ``docker compose`` commands.
The Make targets handle this automatically, which is why they are the recommended approach.


.. _development_manual/setup/uv:

Alternative: Using uv without Docker
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. note::

   The recommended development setup is via Docker as described above. The Docker environment
   includes a database and all required services. Using ``uv`` directly is only intended for
   running individual parts of the project, such as management commands or the translation
   workflow, without a full Docker environment.

`uv <https://docs.astral.sh/uv/>`_ is used to manage Python dependencies. To install all
project dependencies into a local virtual environment, run:

.. code-block:: bash

   uv sync

This also installs the ``dev`` dependency group (``coverage``). Sphinx, for building this
documentation, is in the ``docs`` group: ``uv sync --group docs``, or
``uv run --group docs sphinx-build -b html docs/source docs/build/html``. Neither group is
installed in the production image.

After syncing, commands can be run with ``uv run``, for example:

.. code-block:: bash

   uv run python jdav_web/manage.py <command>

Make targets prefixed with ``uv`` use this mechanism. For example:

.. code-block:: bash

   make uv translate


Development
-----------

If the initial installation was successful, you can start developing. Changes to files cause an automatic
reload of the development server. If you need to generate and perform database migrations, generate locale files,
or run tests, you can use make commands. Common development commands include:

.. code-block:: bash

    make dev translate # generate and compile translation files
    make dev test # run all tests
    make dev test members.tests # run specific tests or test modules

For more Info about the translation workflow, see https://docs.djangoproject.com/en/5.2/ref/django-admin/#django-admin-makemessages

For less common tasks, you can use the ``shell`` command, to enter the container shell and run any Django management commands:

.. code-block:: bash

    make dev shell

In the container shell, you can run Django management commands, such as:

.. code-block:: bash

    python3 manage.py makemigrations # run when you made changes to the data models
    python3 manage.py migrate # run to apply database migrations
    python3 manage.py import_members members/test_data/members.csv # import example members data from CSV file
    python3 manage.py <command>

For more information on Django management commands, see the https://docs.djangoproject.com/en/4.0/ref/django-admin.

Make commands reference
~~~~~~~~~~~~~~~~~~~~~~~~

The following Make commands are available for development:

- ``make dev build`` - Build the development containers
- ``make dev build BUILD_ARGS=--no-cache`` - Build without using cached layers (useful when dependencies change)
- ``make dev build BUILD_ARGS="--no-cache --pull"`` - Build with multiple docker compose arguments
- ``make dev up`` - Start the development environment in foreground
- ``make dev up detach=true`` - Start the development environment in background
- ``make dev down`` - Stop the development environment
- ``make dev shell`` - Open a bash shell in the running container
- ``make dev createsuperuser`` - Create a Django superuser account
- ``make dev translate`` - Generate and compile translation files (runs ``makemessages`` and ``compilemessages``)
- ``make dev docs`` - Build Sphinx documentation (output: ``docs/build/html/index.html``)
- ``make dev test`` - Run all tests with coverage in the development environment (uses ``--keepdb`` by default)
- ``make dev test <test-path>`` - Run specific tests (e.g., ``make dev test members.tests.basic``)
- ``make dev test keepdb=false`` - Run tests without keeping the database between runs

Additional docker compose build arguments can be passed using the ``BUILD_ARGS`` variable, such as ``--no-cache``,
``--pull``, or ``--progress=plain``. For multiple arguments, quote them: ``BUILD_ARGS="--no-cache --pull"``.


Email Configuration
~~~~~~~~~~~~~~~~~~~

By default, the development environment is configured to use the **console email backend**, which means that
emails are not actually sent but instead are printed to the console output. This is useful for development
as it allows you to see what emails would be sent without requiring a mail server or risking accidentally
sending emails during development.

To switch from the console backend to actually sending emails via SMTP, you need to modify the
``docker/development/config/settings.toml`` file:

1. Set ``use_console_backend = false`` in the ``[mail]`` section
2. Configure the SMTP server credentials:

.. code-block:: toml

    [mail]
    host = 'smtp.example.com'
    user = 'user@example.com'
    password = 'your-password'
    default_sending_address = 'info@example.com'
    default_sending_name = 'Your Organization'
    use_console_backend = false  # Set to false to send actual emails

When ``use_console_backend = true`` (the default for development), the SMTP configuration is ignored and
all emails are printed to the console where you can inspect their content.


Rate Limits
~~~~~~~~~~~

The public API, the public forms and the sign-in form count requests per client address. Django
reads that address from the last entry of ``X-Forwarded-For``, as ``num_proxies = 1`` in the
``[django]`` section assumes a proxy in front. That is harmless for development: without the
header, as with ``runserver`` or the development container, the connecting address is used. Set
``num_proxies = 0`` if you want Django to ignore the header entirely.


Known Issues
------------

- If you use ``docker compose`` directly without exporting the ``USER_ID``, ``GROUP_ID``, and ``USERNAME`` variables,
  you will encounter the following error message after running ``docker compose up``:

.. code-block:: bash

    => ERROR [master 6/7] RUN groupadd -g  fritze && useradd -g  -u  -m -d /app fritze                                                                                                                0.2s
    ------
    > [master 6/7] RUN groupadd -g  fritze && useradd -g  -u  -m -d /app fritze:
    0.141 groupadd: invalid group ID 'fritze'
    ------
    failed to solve: process "/bin/sh -c groupadd -g $GID $USER && useradd -g $GID -u $UID -m -d /app $USER" did not complete successfully: exit code: 3

In this case, either:

- Use the Make commands (``make dev up``) which handle variable exports automatically (recommended), or
- Export the required variables as shown in the "Alternative: Using docker compose directly" section above
