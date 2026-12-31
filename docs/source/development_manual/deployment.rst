.. _development_manual/deployment:

=====================
Production Deployment
=====================

Kompass runs in production as a set of containers started with ``docker compose``. The images are
published on ``ghcr.io`` with every release (see :ref:`development_manual/releases`), so a
deployment needs no checkout of the source code, only a compose file and a configuration directory.
The ``deploy/`` directory of the repository contains both:

``deploy/docker-compose.yaml``
   The recommended setup, which the installation guide below follows. It runs Kompass, the
   frontend, nginx, the background workers, redis and memcached, but **no database**: Kompass
   connects to a MySQL/MariaDB (or PostgreSQL) server on the host, at ``host`` (``10.26.42.1``).
   A database on the host is easier to back up, upgrade and keep safe than one inside a container.
   Uploaded files are kept in ``media/`` next to the compose file.

``deploy/complete/docker-compose.yaml``
   The same services plus a MariaDB container (``db``), which reads its root password, user,
   password and database from a ``docker.env`` file next to the compose file (``MYSQL_ROOT_PASSWORD``,
   ``MYSQL_USER``, ``MYSQL_PASSWORD``, ``MYSQL_DATABASE``); in ``settings.toml`` the database
   ``host`` is then ``'db'``. It needs nothing on the host but docker, which makes it the quickest way
   to try Kompass or to run a test instance, and CI starts it to check every build. It keeps the
   database and the uploaded files in the containers rather than in directories on the host, so for
   an instance whose data matters, prefer ``deploy/docker-compose.yaml``, or add volumes for the
   database and ``media/`` (as in ``deploy/docker-compose.yaml``) and back them up.

``deploy/config/``
   An example configuration directory with a ``settings.toml`` listing the settings and their
   defaults. Both compose files mount ``./config`` into the containers.

``deploy/config-template/``
   A template for the section's finance rules, see `Local configuration`_.

``docker/production/docker-compose.yaml`` is a third compose file, which builds the images from
the source code instead of pulling them; it is for testing the images locally, not for a
deployment.

.. _user_manual/initial_installation:

Initial installation
====================

We give here step-by-step instructions how to set up an initial Kompass installation starting from a fresh
Debian Bookworm installation. Of course these steps can be easily adapted to a different Linux distribution,
the steps will mostly differ in the way the system dependencies are installed.

The instructions describe the recommended setup with a docker-independent MySQL database server on the host system.

We assume that all instructions are executed as ``root`` or with ``sudo``.

1. Install the dependencies: To install ``docker``, please follow the `official instructions`_. For the MySQL
   server, run the following command:

   .. code-block:: console

      apt install mariadb-server

2. Setup the database: We need to create the database and create a user with a strong password. To generate
   a strong password, run

   .. code-block:: console

      PASSWORD=$(tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 24)

   Now create the database and a MySQL user with the generated password, by executing:

   .. code-block:: console

      mysql <<EOF
      CREATE DATABASE kompass CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
      CREATE USER 'kompass'@'10.26.42.0/255.255.255.0' IDENTIFIED BY '$PASSWORD';
      GRANT ALL PRIVILEGES ON kompass.* to 'kompass'@'10.26.42.0/255.255.255.0';
      FLUSH PRIVILEGES;
      EOF

   To make the MySQL server available from the docker container, edit ``/etc/mysql/mariadb.cnf`` and
   uncomment the ``port`` line in the ``[client-server]`` code block. It could then look like this:

   .. code-block:: console

      [client-server]
      port = 3306
      socket = /run/mysqld/mysqld.sock

   Finally, edit ``/etc/mysql/mariadb.conf.d/50-server.cnf`` and add ``10.26.42.1`` [#ip-address]_ to the
   ``bind-address`` line. It could then look like this:

   .. code-block:: console

      bind-address  = 127.0.0.1,10.26.42.1

   Now restart the MySQL database by running:

   .. code-block:: console

      systemctl restart mariadb.service

   .. note::
      If you are running a firewall service, you will need to allow connections to the ``3306`` port
      from the ``10.26.42.0/24`` subnet. If you use ``ufw``, you can do:

      .. code-block:: console

         ufw allow from 10.26.42.0/24 to 10.26.42.1 port 3306

3. Install Kompass:

   .. code-block:: console

      mkdir /opt/kompass
      cd /opt/kompass

   Copy ``deploy/docker-compose.yaml`` and ``deploy/config/`` of the `Kompass repository`_ into this
   folder. Afterwards, the folder structure should look like this:

   .. code-block::

      .
      ├── config
      │   └── settings.toml
      └── docker-compose.yaml

   The compose file uses the images tagged ``latest``, which follow ``main``. To run a release
   instead, replace ``latest`` by its tag (``vX.Y.Z``) for all three images, see
   :ref:`development_manual/releases`.

   Now set the password of the MySQL user in the ``settings.toml`` by running

   .. code-block:: console

      sed -i "s/kompass-db-user-password/$PASSWORD/g" config/settings.toml

   redis, which queues the background tasks, only accepts clients that know its password. Docker
   compose reads it from a ``.env`` file next to the ``docker-compose.yaml`` and hands it to redis
   and to the Kompass containers alike (see `Networks and internal services`_):

   .. code-block:: console

      echo "REDIS_PASSWORD=$(tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 32)" > .env
      chmod 600 .env

   The frontend signs in through an OAuth2 application that the ``master`` container registers
   on every start. Its redirect URIs come from ``FRONTEND_OAUTH_REDIRECT_URIS`` in the same file,
   separated by spaces. Without it, the main domain's ``<protocol>://<base_url>/callback`` (or
   ``<frontend_base_url>/callback``, where that is set) is added, which is all a single domain
   needs. To list them yourself, e.g. for a second domain serving the frontend:

   .. code-block:: console

      echo "FRONTEND_OAUTH_REDIRECT_URIS=https://jdav-town.de/callback" >> .env

   See `The frontend and the old administration`_.

   Finally, we can start the docker containers for the first time by running:

   .. code-block:: console

      docker compose up

   This will download the images and then launch the application. If everything
   works as expected, there should be no error messages. In this case open a second terminal,
   navigate to ``/opt/kompass/`` and run

   .. code-block:: console

      docker compose exec master bash
      cd jdav_web
      python3 manage.py createsuperuser

   This will prompt you for a username and a password for the initial admin user. Use a strong password
   and don't use the same password as the one for the MySQL user above! With this account you
   sign in to Kompass under ``/kompass`` on your domain.

   The frontend will be available on ``localhost`` on port ``3000`` (see `The frontend and the
   old administration`_). To expose it to the outer world, we need to setup a web server, such
   as ``apache2``.

4. Install a webserver: This is standard and not Kompass specific, but we still include the
   steps here for completeness. First, we need to install ``apache2``:

   .. code-block:: console

      apt install apache2
      a2enmod md ssl proxy proxy_http headers

   To allow the ``md`` module to automatically request a Let's Encrypt certificate for our domain,
   you need to accept the `certificate agreement`_. If you do, add the following line

   .. code-block::

      MDCertificateAgreement accepted

   to ``/etc/apache2/apache2.conf``.

   Then create a new file ``/etc/apache2/sites-available/kompass.conf`` with

   .. code-block::

      MDomain jdav-town.de

      <VirtualHost *:443>
          ServerName jdav-town.de
          ServerAdmin digital@jdav-town.de

          SSLEngine on
          SSLOptions      StrictRequire

          ErrorLog   /var/log/apache2/error.log
          LogLevel warn

          CustomLog /var/log/apache2/access.log vhost_combined
          SSLProxyEngine on

          ProxyPreserveHost On
          ProxyPass / http://127.0.0.1:3000/
          ProxyPassReverse / http://127.0.0.1:3000/
          RequestHeader set X-Forwarded-Proto "https"
          RequestHeader set X-Forwarded-Ssl on
          RequestHeader set X-Forwarded-Port 443

      </VirtualHost>

   Replace the ``jdav-town.de`` domain by a domain pointing to your server. This serves the
   frontend, and with it everything there is to Kompass; see `The frontend and the old
   administration`_. Now activate the site and restart apache:

   .. code-block:: console

      a2ensite kompass.conf
      systemctl restart apache2

   The ``md`` module should now request an SSL certificate from Let's Encrypt, while this is still
   pending you will receive a *connection not secure* error when visiting your domain. Check
   ``/var/log/apache2/error.log`` for any possible errors. If everything worked, you will find there a
   message similar to:

   .. code-block::

      [Mon Feb 10 ...] ... : The Managed Domain ... has been setup and changes will be activated on next (graceful) server restart.

   In this case run

   .. code-block:: console

      systemctl restart apache2

   again. You should now see the Kompass application at your domain!

5. Update settings: Adapt ``/opt/kompass/config/settings.toml`` to your needs. If you followed the guide
   as above, there should be no need to change anything in the ``[database]`` section.

   .. note::
      ``conn_max_age`` (default ``60``) is how many seconds a database connection is kept
      open and reused across requests; ``0`` opens a new one for every request.
      ``conn_health_checks`` (default ``true``) makes Django check a reused connection before
      a request uses it and reconnect if the server dropped it. Django holds one connection
      per thread: each uwsgi worker thread and each celery worker process keeps one open,
      about two dozen in a default deployment, far below MariaDB's default
      ``max_connections`` of 151. With ``0``, idle threads hold no connection at all.

   .. note::
      Instead of MySQL/MariaDB, Kompass can use a PostgreSQL database. Create the user and the
      database there, then set ``engine`` in the ``[database]`` section:

      .. code-block:: toml

         [database]
         engine = 'django.db.backends.postgresql'
         host = 'host'
         port = 5432
         database = 'kompass'
         user = 'kompass'
         password = 'kompass-db-user-password'

      ``port`` defaults to ``3306`` for MySQL and ``5432`` for PostgreSQL, so it can be left out.
      The default ``engine`` is ``django.db.backends.mysql``. Further options for the database
      driver go in a ``[database.options]`` table, which is passed on as it is and therefore
      depends on the engine, e.g. ``sslmode = 'require'`` for PostgreSQL or
      ``charset = 'utf8mb4'`` for MySQL.

   .. note::
      Kompass runs on Django 5.2 LTS, which supports MariaDB 10.5 or later, MySQL 8.0.11 or
      later and PostgreSQL 14 or later. Debian Bookworm ships MariaDB 10.11. Django connects to
      MySQL and MariaDB with the ``utf8mb4`` character set unless ``charset`` says otherwise.

   .. note::
      The tables themselves must use ``utf8mb4`` as well. A database created under an older
      server default (``latin1``, or the three-byte ``utf8``) has tables that refuse arrows,
      emoji and other characters outside their set, and saving a message or a piece of
      feedback with one fails with a server error. ``migrate`` and
      ``manage.py check --database default`` warn about such tables (``mailer.W002``) and name
      them, also when only some of a table's columns are in another character set. A
      database created as in step 2 has none.

      Convert every table the warning names, after a backup. Use the ``utf8mb4`` collation the
      other tables already have, so that comparisons between tables do not fail with "Illegal
      mix of collations"; MariaDB 10.11 defaults to ``utf8mb4_general_ci``. This lists the
      collations in use:

      .. code-block:: console

         mysql kompass -e "SELECT table_collation, COUNT(*) FROM information_schema.tables
           WHERE table_schema = DATABASE() GROUP BY table_collation"

      With ``COLLATION`` set to that collation, this generates one ``ALTER TABLE`` per affected
      table (the same ones ``mailer.W002`` names) and runs them:

      .. code-block:: console

         COLLATION=utf8mb4_general_ci
         mysql -N kompass -e "
           SELECT DISTINCT CONCAT('ALTER TABLE \`', t.table_name, '\` CONVERT TO CHARACTER SET utf8mb4 COLLATE $COLLATION;')
           FROM information_schema.tables t
           LEFT JOIN information_schema.columns c
             ON c.table_schema = t.table_schema AND c.table_name = t.table_name
           WHERE t.table_schema = DATABASE() AND t.table_type = 'BASE TABLE'
             AND (t.table_collation NOT LIKE 'utf8mb4%'
                  OR (c.character_set_name IS NOT NULL AND c.character_set_name <> 'utf8mb4'))" \
           > convert.sql
         (echo 'SET foreign_key_checks = 0;'; cat convert.sql) | mysql kompass

      Check ``convert.sql`` before running it; it typically contains ``mailer_message``,
      ``feedback_feedback`` and further tables. ``foreign_key_checks`` is turned off for the
      session only, so that text columns referenced by a foreign key can be converted along
      with the others. Then set the database's default for tables created later:

      .. code-block:: console

         mysql -e "ALTER DATABASE kompass CHARACTER SET utf8mb4 COLLATE $COLLATION"

      ``manage.py check --database default`` no longer shows ``mailer.W002`` afterwards.

   .. note::
      We recommend to initialize a ``git`` repository in the ``config`` folder to version control any changes
      to the local configuration.

   .. note::
      To keep passwords and keys out of the ``config`` folder (and thus out of version control),
      put them in a separate TOML file and point ``KOMPASS_SECRETS_FILE`` at it. Its tables are merged
      over ``settings.toml`` key by key, so it only needs the values it overrides:

      .. code-block:: toml

         [django]
         secret_key = '...'

         [database]
         password = '...'

         [mail]
         password = '...'

      The same goes for ``[oidc] rp_client_secret`` and ``[oauth] oidc_rsa_private_key``. A relative
      path is taken relative to ``KOMPASS_CONFIG_DIR_PATH``. Unlike ``settings.toml``, a secrets file
      that is configured but missing stops Kompass from starting, rather than letting it run with
      the default secret key. With docker secrets, add to every kompass service in
      ``docker-compose.yaml`` (the ``x-kompass`` block covers all of them):

      .. code-block:: yaml

         x-kompass:
             &kompass
             environment:
               - DJANGO_SETTINGS_MODULE=jdav_web.settings
               - KOMPASS_CONFIG_DIR_PATH=/app/config/
               - KOMPASS_SECRETS_FILE=/run/secrets/kompass_secrets
             secrets:
               - kompass_secrets

         secrets:
           kompass_secrets:
             file: ./secrets.toml

   .. note::
      Kompass refuses to start with ``debug = false`` unless ``secret_key`` is a key of its own:
      a string of at least 50 characters, with at least 5 different ones, that is not one of the
      example values shipped with Kompass or shown in this documentation (such as ``'...'``) and
      does not start with ``django-insecure-``. This holds whether or not ``deployed`` is set, and
      also when ``secret_key`` is left out, since it then defaults to ``secret``. Only
      ``compilemessages`` and ``makemessages``, which sign nothing, run without one.
      ``deployed = true`` in the ``[django]`` section marks a production instance, which in
      addition refuses to start with ``debug = true``. The error says what is wrong. Generate a
      key with

      .. code-block:: console

         python3 -c 'import secrets; print(secrets.token_urlsafe(50))'

      ``debug`` and ``allowed_hosts`` default to ``false`` and to no host at all, so list every
      domain Kompass is reached under in ``allowed_hosts``.

      A deployed instance also hardens the connection to the browser:

      - Its session and CSRF cookies are marked ``Secure``, so browsers send them over HTTPS only.
        Set ``secure_cookies = false`` only if the instance is served over plain HTTP.
      - It sends ``Strict-Transport-Security`` for one year (``hsts_seconds = 31536000``;
        ``0`` sends nothing, ``hsts_include_subdomains = true`` extends it to every subdomain;
        ``hsts_seconds`` must be a whole number of seconds).
        Django only adds the header to responses it knows went out over HTTPS, which behind the
        TLS proxy are those for the hosts in ``trust_forwarded_proto_hosts``. For the other
        domains, let the TLS proxy send it, e.g. with Apache's
        ``Header always set Strict-Transport-Security "max-age=31536000"``.

      Django takes the domain a request was made for from the ``Host`` header, and trusts
      ``X-Forwarded-Host`` only with ``use_x_forwarded_host = true``. The Apache configuration
      above passes ``Host`` on unchanged (``ProxyPreserveHost On``). A TLS proxy that replaces
      ``Host`` with the address it connects to (``127.0.0.1:3000``) makes every request fail with
      ``400 Bad Request``: either have it keep ``Host`` (preferred), or set
      ``use_x_forwarded_host = true``.

   .. note::
      A test or staging instance can say so on every page: with ``instance_label = 'TEST'`` in
      the ``[django]`` section, the frontend shows a banner reading
      ``TEST · Kompass <version>`` in ``instance_color``, a CSS colour such as ``'#b3261e'``
      (the default) or ``'darkorange'``; any other value stops Kompass with an error. The
      text is white, so pick a dark enough colour. Production leaves ``instance_label`` empty,
      the default, and shows no banner. The version is the one the image was built with (see
      :ref:`development_manual/releases`); it is also at the bottom of every page of the frontend.

   .. note::
      Kompass limits how often a client may call the public API (registration and echo
      passwords, links from mails, the waiting list) and how many wrong passwords the sign-in
      form accepts. Both count per client address, so Django has to know the visitor's address
      behind the TLS proxy, and must not take one the visitor made up.

      The shipped nginx sees to the first part: it takes the address the TLS proxy appended to
      ``X-Forwarded-For``, but only if the proxy connects from the docker network, the host or
      another private address, and passes Django exactly that one address. So the default

      .. code-block:: toml

         [django]
         num_proxies = 1

      is right for this setup. ``num_proxies`` is the number of proxies in front of Django whose
      ``X-Forwarded-For`` entries are trusted; set it to ``0`` only if Django is reached without
      any proxy. A number larger than the real one lets anyone choose their address and so evade
      every limit.

      If your TLS proxy connects from a public address, add it to the ``set_real_ip_from`` lines
      of the nginx configuration; otherwise all visitors share its address, and with it the
      limits. The shipped compose files publish port ``3000`` (and ``3001``) on ``127.0.0.1``
      only, which is where the TLS proxy on the same host connects. Keep it that way: nginx
      trusts ``X-Forwarded-For`` from every private address, and a client reaching the port
      directly can arrive from one, e.g. over IPv6 through Docker's port forwarding, which
      hands the connection on from the docker network's gateway. If the TLS proxy runs on
      another host, publish the port only on an interface that host alone can reach.

      An IPv6 client is counted by the ``/64`` network its address is in, as a single host
      may use any address of it. Visitors behind one NAT (e.g. a shared office, school or
      mobile network) reach Django from the same address and therefore share the limits;
      raise them if many of your users sign in from such a network. The limits themselves are
      set in the ``[api]`` section and by ``login_failure_limit``, ``login_failure_ip_limit`` and
      ``login_lockout_seconds`` in ``[django]``; ``deploy/config/settings.toml`` lists them with
      their defaults.

6. Run the container in background mode: If everything is working, you can cancel the
   ``docker compose up`` command from above and run

   .. code-block:: console

     docker compose up -d

   Whenever you change your configuration, run this command again. To update to a new version,
   read its upgrade notes in ``CHANGELOG.md`` first, change the image tags in
   ``docker-compose.yaml`` if you pinned a release, and run

   .. code-block:: console

     docker compose pull
     docker compose up -d

   The MariaDB, memcached and Redis images are pinned by version tag and digest, so
   ``docker compose pull`` keeps them as they are. Take their ``image:`` lines over from the
   compose file of the release you upgrade to: that is how their security updates arrive.

7. Setup mail configuration: The Kompass application needs a working mailserver for forwarding incoming
   mails on personal mail accounts and on configured forward mail addresses. You can either setup
   a mailserver on your own or use the docker-based `Kompass-tailored mailserver`_.

   For receiving mails, no further changes to the ``settings.toml`` are needed. For sending mails,
   the ``[mail]`` sections needs to be updated with authentication details for an SMTP server.

   If you are using (and have already installed) the docker-based mailserver, proceed as follows:
   In Kompass, create a new user account under *Verwaltung* > *Benutzer\*innen*
   (``/kompass/users``) with a strong password and without Kompass access (``is_staff``). Then update the ``[mail]`` section
   in the ``settings.toml`` accordingly with the created user name and password.
   The ``host = 'host'`` setting is correct in this case and points to the underlying host.

   That covers sending. Receiving is handled by the ``lmtp`` service, which the mailserver
   delivers incoming mail to over LMTP; it decides who each message goes to and forwards it.
   The mailserver itself holds no forwarding rules. See
   :ref:`development_manual/mail_routing` for what has to be configured on both sides and
   how to verify it.

   Incoming mail is limited so that an open list cannot be used to make Kompass send mail in
   bulk: ``[mail] max_list_message_size`` (default 10 MiB) caps messages to addresses with more
   than one target, and ``sender_copies_per_hour`` (default 1000) and ``address_copies_per_hour``
   (default 2000) cap the forwarded copies per envelope sender and per address. Mail beyond the
   hourly limits is deferred, not lost: the mailserver delivers it later. The counts need the
   cache (memcached). Raise the limits if your lists are larger; ``0`` disables one. See
   :ref:`development_manual/mail_routing` (*Limits*).


.. _development_manual/deployment/frontend:

The frontend and the old administration
=======================================

The main domain is served by the frontend: the ``spa`` service, published on
port ``3000``. It serves the frontend's static files and proxies ``/api/``,
``/o/``, ``/accounts/`` (or ``/oidc/``) and ``/media/`` through to Django, so
everything runs on one origin. That is what keeps the setup simple — there is no
CORS to configure and no cross-site cookie to get right. Every other address is
the frontend's: the public website, every self-service page and the event
submission form. The addresses of the pages Django used to render
(``/members/...``, ``/newsletter/...``, ``/login/register``,
``/LBAlpin/Programm``, the old website's) and of the old administration
(``/de/kompass/members/freizeit/<id>/change/`` and the like, ``/admin`` and
``/jet/``) are forwarded to their new pages by its router.

The frontend proxies to ``spa_master``, a uwsgi of its own running the same
application image. The ``master`` container runs the migrations on start.

The old Django administration was removed in 3.0. In 2.2 it had moved to a
hostname of its own (e.g. ``admin.jdav-town.de``, see `Making the SPA the
default`_), served by the ``master`` container through the ``nginx`` service on
port ``3001``. There is nothing left to serve there: every address on that
hostname that Django used to answer with a page, the administration's included
(``/de/kompass/members/freizeit/<id>/change/``, ``/admin``, ``/jet/``), is
forwarded to the same address at ``frontend_base_url``, whose router leads to
the matching page. The ``nginx`` service and the port stay in the compose files
for 3.0 only so that bookmarks of the old administration keep working; both are
deprecated. Once nobody uses that hostname any more, take its virtual host out
of the TLS proxy and its name out of ``allowed_hosts`` and
``csrf_trusted_origins``, and delete the ``nginx`` service from your
``docker-compose.yaml``, or point the hostname's virtual host straight at the
main domain:

.. code-block::

   <VirtualHost *:443>
       ServerName admin.jdav-town.de
       # ... TLS as for jdav-town.de, then:
       Redirect permanent / https://jdav-town.de/
   </VirtualHost>

``frontend_base_url`` has to be the main domain, as before. Django answers every
request for another host than ``frontend_base_url``'s with ``X-Robots-Tag:
noindex``, so nothing on the old hostname is indexed beside the frontend's public
site.

The settings, for an installation without the old hostname (while it is still
served, add it to ``allowed_hosts`` and ``csrf_trusted_origins``, e.g.
``'admin.jdav-town.de'`` and ``'https://admin.jdav-town.de'``):

.. code-block:: toml

   [django]
   host = 'jdav-town.de'
   allowed_hosts = ['jdav-town.de']
   csrf_trusted_origins = ['https://jdav-town.de']
   trust_forwarded_proto_hosts = ['jdav-town.de']
   # The default: <protocol>://<base_url>.
   # frontend_base_url = 'https://jdav-town.de'

``csrf_trusted_origins`` lists every hostname the sign-in form is served on
(the frontend proxies ``/accounts/`` onto its domain) and posted back from.
``trust_forwarded_proto_hosts`` makes Django believe the ``X-Forwarded-Proto``
header from the TLS proxy for the frontend's domain: Django then knows the
requests there came over HTTPS, and sends ``Strict-Transport-Security``
(see ``hsts_seconds``). The setting is per host on purpose: Django's
``SECURE_PROXY_SSL_HEADER`` would apply to every domain this one process
serves, and turning it on for the old hostname, which has always run without it,
also turns on stricter CSRF ``Referer`` checking there — which can start
refusing POSTs that used to be accepted. Only list hosts that cannot reach the
container except through the TLS proxy.

Every link Kompass mails goes to the new frontend, at ``[django]
frontend_base_url``, which defaults to the main domain. It must not be empty:
with ``frontend_base_url = ''``, ``manage.py check``, ``migrate`` and every
other management command stop with ``mailer.E001``. That covers the
self-service links for members (registration, waiting list, mail
confirmation, …), the ``List-Unsubscribe`` header of every mail, which leads to
the unsubscribe page (``/abmelden``, where the recipient asks for a link by
address), the group page in an invitation, and the links for youth leaders to
a new registration, an excursion or the material management, which open those
pages in the new frontend. Links sent earlier keep working on the main domain:
the frontend forwards the old self-service and website addresses
(``/de/members/echo?key=…``, ``/de/newsletter/unsubscribe``,
``/de/gruppen/<name>``, ``/LBAlpin/Programm`` and the like) and those of the
old administration (``/de/kompass/members/freizeit/<id>/change/``, ``/admin``,
``/jet/``) to the matching page, keeping the key. Django renders none of
those pages any more: on the old administration's hostname, it forwards their
addresses to the same address at ``frontend_base_url`` itself.

The frontend signs in with Authorization Code + PKCE, through an OAuth2
application whose redirect URI is ``https://<main domain>/callback``. The
``master`` container registers it on every start from
``FRONTEND_OAUTH_REDIRECT_URIS`` in the ``.env`` file next to
``docker-compose.yaml``, separated by spaces:

.. code-block:: console

   echo "FRONTEND_OAUTH_REDIRECT_URIS=https://jdav-town.de/callback" >> .env

The entrypoint then resets the application on every start: its redirect URIs
become exactly the ones listed (``--replace``), so one taken out of the list, or
added by hand under ``/o/applications/``, is unregistered at the next restart.
Its client type, grant type, secret and consent setting are set back to what
the frontend needs as well. A malformed URI is reported in the container log
without changing anything.

An unset or blank variable registers the main domain's redirect URI:
``<frontend_base_url>/callback``, which by default is
``<protocol>://<base_url>/callback`` (``ensure_frontend_oauth_app
--deployment-default``). That is added to the URIs already registered, so
nothing registered by hand is lost; to drop a URI, list the ones to keep in
``FRONTEND_OAUTH_REDIRECT_URIS``. To register one by hand:

.. code-block:: console

   docker compose exec master python jdav_web/manage.py ensure_frontend_oauth_app \
       --redirect-uri https://jdav-town.de/callback

The command is idempotent — run it again to add another domain, or pass
``--replace`` to register exactly the URIs given and drop the others. It
registers the client ``[oauth] frontend_client_id`` names in ``settings.toml``
(``kompass-frontend-dev`` unless set); if the frontend image was built with a
different ``VITE_OAUTH_CLIENT_ID``, set that setting to the same value.

Security keys and passkeys (WebAuthn) are bound to the relying party ID, by
default the host part of ``[django] host``, and accepted on the origins in
``[two_factor] webauthn_origins``, by default ``<protocol>://<host>``,
``frontend_base_url`` and ``csrf_trusted_origins`` (see
:ref:`development_manual/authentication`). The sign-in form on the main domain
is served on the same origin as before, so keys registered there keep working,
as do keys registered on a subdomain such as the former pilot domain, as long
as ``webauthn_rp_id`` does not change. **Never change ``webauthn_rp_id`` of a
running installation**: that invalidates every registered key. An installation
that sets ``webauthn_origins`` itself has to list every origin the sign-in
form is served on: the main domain, the old administration's hostname as long as
it is still served, and any other domain proxying ``/accounts/``. For example, an installation that serves
Kompass on both ``jdav-ludwigsburg.de`` and ``wiki.jdav-ludwigsburg.de``:

.. code-block:: toml

   [two_factor]
   webauthn_rp_id = 'jdav-ludwigsburg.de'
   webauthn_origins = ['https://jdav-ludwigsburg.de', 'https://wiki.jdav-ludwigsburg.de']

``manage.py check`` warns about an origin outside the relying party ID
(``logindata.W001``).

.. note::

   CI starts ``deploy/complete/docker-compose.yaml`` with the images of each
   build, once on an empty database and once on one the previously published
   image created, and checks the routing described here
   (``.github/scripts/compose-smoke-test.sh``). Run it locally the same way
   after building the three images.

.. _development_manual/deployment/spa-default:

Making the SPA the default
--------------------------

Up to 2.1 the compose files published the old Django site on port ``3000`` and
the frontend on ``3001``, for a pilot on a second domain (e.g.
``neu.jdav-town.de``). Since 2.2 the two ports are swapped: the frontend is
the main domain's, the old administration moves to a hostname of its own. An
installation that pulls the new compose file and changes nothing else serves
the frontend on its main domain after the next ``docker compose up -d``, so
make the following changes together.

.. note::

   Since 3.0 the old administration is gone, and its hostname only forwards
   to the frontend (see `The frontend and the old administration`_). An
   installation upgrading from 2.1 straight to 3.0 makes the same changes;
   it can leave the old administration's hostname out, unless bookmarks of
   the old administration are to keep working for a while.

Before you start, note the relying party ID and the origins security keys and
passkeys are checked against:

.. code-block:: console

   docker compose exec master python jdav_web/manage.py shell -c \
       "from django.conf import settings; print(settings.WEBAUTHN_RP_ID, settings.WEBAUTHN_ORIGINS)"

The relying party ID has to be the same afterwards: keys are bound to it, and
changing it invalidates every registered key.

Recommended: swap the two hostnames
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

An installation that ran the frontend's pilot on a hostname of its own reuses
that hostname for the old administration: the main domain
(``jdav-town.de``) gets the frontend, the former pilot hostname
(``neu.jdav-town.de``) the old administration. No new hostname, DNS entry or
certificate is needed.

1. **The TLS proxy** stays as it is. The main domain's virtual host points at
   ``127.0.0.1:3000`` and the pilot's at ``127.0.0.1:3001``; the new compose
   file swaps what is published on these ports. If you keep your own
   ``docker-compose.yaml``, swap the published ports of ``nginx`` (now
   ``3001``) and ``spa`` (now ``3000``) yourself.

2. **Update** ``config/settings.toml``:

   .. code-block:: toml

      [django]
      host = 'jdav-town.de'
      allowed_hosts = ['jdav-town.de', 'neu.jdav-town.de']
      csrf_trusted_origins = ['https://jdav-town.de', 'https://neu.jdav-town.de']
      trust_forwarded_proto_hosts = ['jdav-town.de']
      # frontend_base_url = 'https://jdav-town.de'

   * ``host`` stays the main domain. Do not change it to the administration's
     hostname: the relying party ID of security keys and passkeys defaults to
     its host part.
   * ``allowed_hosts`` and ``csrf_trusted_origins`` already list both hostnames
     for the pilot and do not change: both serve the sign-in form.
   * ``trust_forwarded_proto_hosts`` lists the main domain, which the frontend
     now serves. Take the former pilot hostname out: the old site has always
     run without it (see above).
   * ``frontend_base_url``: if the pilot set it to the pilot's hostname
     (``'https://neu.jdav-town.de'``) or to ``''``, remove it or set it to the
     main domain. Otherwise the mails link to the old administration's
     hostname, or (``''``) Kompass does not start (``mailer.E001``).

3. **The frontend's redirect URI** is now the main domain's. Set it in
   ``.env`` instead of the pilot's:

   .. code-block:: console

      FRONTEND_OAUTH_REDIRECT_URIS=https://jdav-town.de/callback

   This registers exactly this URI on the next start (``--replace``) and drops
   ``https://neu.jdav-town.de/callback``, which no longer serves the frontend.
   Without the variable, the main domain's URI is added and the pilot's stays
   registered. If you put the variable into the ``environment`` list of
   ``docker-compose.yaml`` before, take it out there: the new compose file
   passes it on from ``.env``.

4. **Security keys and passkeys**: leave ``[two_factor] webauthn_rp_id`` as it
   is. Keys registered on the main domain or on the pilot stay valid as long
   as the relying party ID stays the parent domain of both (``jdav-town.de``,
   by default the host part of ``host``), and they keep working on both
   hostnames. Check:

   * the relying party ID printed afterwards (see above) is the one printed
     before, and is ``jdav-town.de``, not ``neu.jdav-town.de``. An installation
     that set ``webauthn_rp_id`` to the pilot's hostname has keys that only
     work there, i.e. now on the old administration; its users register their
     keys again on the main domain.
   * if you set ``webauthn_origins``, it lists both ``https://jdav-town.de`` and
     ``https://neu.jdav-town.de``.
   * ``manage.py check`` reports no ``logindata.W001`` (an origin outside the
     relying party ID).

5. **Single sign-on (OIDC)**: the identity provider has to allow the callback
   on both hostnames, ``https://jdav-town.de/de/oidc/callback/`` for the
   frontend and ``https://neu.jdav-town.de/de/oidc/callback/`` for the old
   administration. Both were in use before (the pilot proxied ``/oidc/`` too),
   but check that the pilot's is registered.

6. **Start** the new release and check the result:

   .. code-block:: console

      docker compose pull
      docker compose up -d
      docker compose exec master python jdav_web/manage.py check
      curl -sI https://jdav-town.de/de/kompass/   # 200, the frontend forwards it
      curl -sI https://neu.jdav-town.de/de/kompass/   # since 3.0: 302 to https://jdav-town.de/kompass/

   Sign in on the main domain with a passkey or security key if one is
   registered, and open an old bookmark of the administration.

To go back, point the main domain at ``3001`` and the pilot's hostname at
``3000`` (or swap the ports in ``docker-compose.yaml`` back), and restore the
previous ``FRONTEND_OAUTH_REDIRECT_URIS``. Set ``frontend_base_url`` to the
hostname that serves the frontend then (it cannot be empty, see above).

Alternatively: a new hostname for the administration
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

An installation without a pilot, or one that wants to keep the pilot's
hostname for the frontend for a while, gives the administration a new hostname:

1. **Pick the administration's hostname** (e.g. ``admin.jdav-town.de``), point
   its DNS at the server and add it to the TLS proxy, pointing at
   ``127.0.0.1:3001`` (see above). The main domain stays at ``127.0.0.1:3000``.
   The former pilot domain, which pointed at ``3001``, now has to point at
   ``3000`` too, or better redirect to the main domain, e.g. with Apache's
   ``Redirect permanent / https://jdav-town.de/`` in its virtual host.

2. **Update** ``config/settings.toml``:

   .. code-block:: toml

      [django]
      allowed_hosts = ['jdav-town.de', 'admin.jdav-town.de', 'neu.jdav-town.de']
      csrf_trusted_origins = ['https://jdav-town.de', 'https://admin.jdav-town.de',
                              'https://neu.jdav-town.de']
      trust_forwarded_proto_hosts = ['jdav-town.de', 'neu.jdav-town.de']

   Keep the former pilot domain in all three only while it is still served
   (not redirected), and leave ``host`` at the main domain. A
   ``frontend_base_url`` of ``''`` or one set to the pilot's hostname
   (``'https://neu.jdav-town.de'``) has to go too: remove it or set it to the
   main domain, so that the mails link to the frontend there; old links keep
   working, as the frontend forwards them. Leave ``[two_factor]
   webauthn_rp_id`` as it is (see step 4 above). If you set
   ``webauthn_origins``, add ``https://admin.jdav-town.de`` and keep the main
   domain.

3. **Register the main domain's redirect URI** in ``.env``, together with any
   other domain still serving the frontend:

   .. code-block:: console

      echo "FRONTEND_OAUTH_REDIRECT_URIS=https://jdav-town.de/callback https://neu.jdav-town.de/callback" >> .env

   If you put the variable into the ``environment`` list of
   ``docker-compose.yaml`` before, take it out there: the new compose file
   passes it on from ``.env``. With OIDC, register
   ``https://admin.jdav-town.de/de/oidc/callback/`` with the identity provider.

4. **Replace** ``docker-compose.yaml`` with the one of the new release. If you
   keep your own, swap the published ports of ``nginx`` (now ``3001``) and
   ``spa`` (now ``3000``) yourself.

5. **Start** the new release and check it as in step 6 above, with
   ``admin.jdav-town.de`` as the administration's hostname.

To go back, point the main domain at ``3001`` and the administration's hostname
at ``3000`` (or swap the ports in ``docker-compose.yaml`` back), and set
``frontend_base_url`` to the administration's hostname, which then serves the
frontend (it cannot be empty, see above).

Kubernetes
^^^^^^^^^^

A Kubernetes deployment (with its manifests kept outside this repository) makes
the same change in its ``Ingress``. Swapping the hostnames, the two rules swap
their backends, and the hosts and certificates stay:

* The main domain's rule (path ``/``, ``pathType: Prefix``) goes to the
  ``Service`` of the frontend's pods (the ``kompass-spa`` image, port 80, with
  the ``spa_master`` uwsgi sharing its socket), instead of to the old nginx.
* The former pilot hostname's rule goes to the ``Service`` of the old nginx
  instead of to the frontend's.

With a new hostname for the administration instead, add a rule for it to the
``Service`` of the old nginx, with a certificate for it (e.g. another host in
the ``tls`` section), and remove the pilot's rule, keep it pointing at the
frontend, or replace it by a redirect (with ingress-nginx, the annotation
``nginx.ingress.kubernetes.io/permanent-redirect: https://jdav-town.de``).

The settings, ``FRONTEND_OAUTH_REDIRECT_URIS`` (in the environment of the
``master`` pods), security keys and OIDC change as described above. The
frontend's nginx takes the client's address from ``X-Forwarded-For`` only from
private addresses, as the old nginx does, which covers an ingress controller
inside the cluster. A ``NetworkPolicy`` admitting only the ingress controller
to the old nginx has to admit it to the frontend's pods too.

Local configuration
===================

If you followed the steps outlined in :ref:`user_manual/initial_installation`, you have a folder
``/opt/kompass/config`` currently containing only a ``settings.toml``.

While the ``settings.toml`` configures the most important options,
in practice you might want to have more control over texts on the website, used logos
or texts used in automatically generated emails. Here we will explain how to configure these.

- Mail texts: To modify the standard email texts, create a file ``texts.toml`` in your config
  directory. This could then for example look like this:

  .. code-block::

     confirm_mail = """
     Hello {name},

     please confirm your email address! For this use the cool link at {link}.

     ..."""

     new_unconfirmed_registration = """
     Hi {name},

     your group {group} has a new registration! ..."""

- Templates: To override ``.html`` of the Kompass application, create a directory ``templates`` inside
  your config directory. This is loaded as a regular templates directory by ``django``, hence
  you can override anything that lives in one of the many ``templates`` directories in the main repository.

  For example, to fill the impressum page with content, you need to create a file
  ``templates/startpage/impressum_content.html``. In this file you can put any ``.html`` document and this
  will be placed in the impressum page of the frontend (served by ``/api/startpage/public/content``,
  and sanitised there as a post is).

  Typical templates to override here are (with their respective paths):

  - ``templates/startpage/impressum_content``: impressum page
  - ``templates/startpage/faq_content``: group registration FAQ
  - ``templates/startpage/group_introduction``: introductory text placed above the group listing

- Registration form: New members download a registration form pre-filled with their data during the
  :ref:`registration <registration>`, sign it and upload the scan. The form is the section's own,
  so Kompass only ships a placeholder that asks for one. Write it as a LaTeX document in
  ``templates/members/registration_form.tex`` in your config directory, which takes precedence over
  the placeholder. It is a Django template rendered with

  - ``member``: the new member, e.g. ``{{ member.prename }}``, ``{{ member.lastname }}``,
    ``{{ member.birth_date_str }}``, ``{{ member.email }}``, ``{{ member.phone_number }}``,
    ``{{ member.street }}``, ``{{ member.plz }}``, ``{{ member.town }}``, ``{{ member.address }}``
    and ``{{ member.legal_guardians }}``; the groups are ``member.group.all``, the emergency
    contacts ``member.emergencycontact_set.all``;
  - ``settings``: the Django settings, e.g. ``{{ settings.SEKTION }}``, ``{{ settings.SEKTION_STREET }}``
    and ``{{ settings.SEKTION_TOWN }}`` from the ``[section]`` table of the ``settings.toml``;
  - ``creation_date``: today's date (``DD.MM.YYYY``).

  Every ``{{ value }}`` is escaped for LaTeX, so a value cannot break the document or run LaTeX
  code. ``pdflatex`` runs sandboxed: it cannot read files by an absolute path, only files relative
  to the render directory and to the static files shipped with Kompass, and nothing in your config
  directory. Include images by a path relative to the static directory, e.g.
  ``\includegraphics{general/img/dav_logo_sektion.png}``. The easiest start is to extend
  ``members/tex_base.tex``, the base of Kompass's other documents, which sets up the page and the
  section's letterhead:

  .. code-block:: latex

     {% extends "members/tex_base.tex" %}
     {% block title %}Anmeldung zur Jugendgruppe{% endblock title %}
     {% block content %}
     \begin{tabular}{ll}
       Name: & {{ member.prename }} {{ member.lastname }} \\
       Geburtsdatum: & {{ member.birth_date_str }} \\
       Anschrift: & {{ member.address }} \\
     \end{tabular}

     \vspace{3cm}
     Ort, Datum, Unterschrift (bei Minderjährigen der Erziehungsberechtigten)
     {% endblock content %}

  Restart the containers after adding or changing the file (``docker compose up -d``, or
  ``docker compose restart``): templates are read once and cached. To check the result, register
  a test member through the waiting list or with a group's registration password, and download the
  form on the upload page (``/anmeldebogen``) the registration leads to. A form that does not compile is reported in the
  log of the ``spa_master`` container; ``pdflatex`` stops at the first error.

  The image carries the TeX Live packages Kompass's own documents need, not all of TeX Live:
  Debian's ``texlive-latex-base``, ``texlive-latex-recommended`` and
  ``texlive-fonts-recommended``, plus ``cmbright``, ``ltablex``, ``makebarcode``, ``pbox``,
  ``pgf`` (which ``tikz`` is part of), ``textpos`` and ``titlesec`` (see
  ``docker/production/Dockerfile``). A form that loads a package from elsewhere stops with
  ``File `<package>.sty' not found`` in that log. Either do without it, or run an image built on
  Kompass's with the package added, e.g.

  .. code-block:: docker

     FROM ghcr.io/chrisflav/kompass:latest
     USER root
     RUN apt-get update \
         && apt-get install -y --no-install-recommends texlive-latex-extra \
         && rm -rf /var/lib/apt/lists/*
     USER app

  The image keeps its own copies of those packages in ``/usr/local/share/texmf`` (TEXMFLOCAL),
  and TeX finds a package there before it looks in the distribution's tree. So with
  ``texlive-latex-extra`` installed as above, ``ltablex``, ``makebarcode``, ``pbox``, ``textpos``
  and ``titlesec`` still come from the image's copies, whatever version the Debian package
  brings. For the distribution's versions instead, remove the copies and rebuild TeX's file
  index in the same step:

  .. code-block:: docker

     RUN apt-get update \
         && apt-get install -y --no-install-recommends texlive-latex-extra \
         && rm -rf /var/lib/apt/lists/* \
         && rm -rf /usr/local/share/texmf/tex/latex/ltablex \
                   /usr/local/share/texmf/tex/latex/makebarcode \
                   /usr/local/share/texmf/tex/latex/pbox \
                   /usr/local/share/texmf/tex/latex/textpos \
                   /usr/local/share/texmf/tex/latex/titlesec \
         && mktexlsr

  ``cmbright`` and ``hfbright`` come from ``texlive-fonts-extra`` and ``pgf`` from
  ``texlive-pictures``; neither is affected by installing ``texlive-latex-extra``.

- Finance rules: How the section settles a statement — what an allowance is, who gets it, what the
  participants contribute, who has to sign — is a Python package in the config directory, named
  from the ``settings.toml``:

  .. code-block:: toml

     [finance]
     ruleset = "rules"   # a package directory under KOMPASS_CONFIG_DIR_PATH

  ``manage.py importruleset`` runs when the ``master`` container starts — the only one of the five
  containers whose entrypoint imports — so a rule change needs neither a Kompass release nor a
  rebuild. A package that fails its checks or its cases is stored as a draft,
  the previous version stays active, the command says so loudly and the container keeps serving.

  ``deploy/config-template/`` in this repository is the directory to copy, and
  :ref:`development_manual/finance_rules` is the reference for writing the rules themselves.

  .. warning::
     With ``[finance] ruleset`` unset, the **reference Heidelberg ruleset** that ships in the image
     applies. For any section that is not Heidelberg that is the wrong answer, and a silent one:
     the statements resolve, the books add up, and the figures are somebody else's. A section that
     deploys without a ruleset settles its statements under Heidelberg's rules.

.. _development_manual/deployment/error-reports:

DAV membership numbers
======================

A DAV membership number has the form ``NNN/NN/NNNNNN``: the section, the local group and the
member, e.g. ``114/00/123456``. Every new or changed number must have that form, in every form
that takes it (the echo, the old echo page, the member's page, the API and the old
administration). A number a member already has is not checked, so members imported earlier keep
saving whatever their number looks like. A new number is stored without surrounding blanks and
without blanks around ``/``.

With ``dav_number_prefix`` set, the member forms also prefill that start for a member without a
number, and refuse a new or changed number that does not begin with it. A guest from another
section is marked with "DAV-Mitglied einer anderen Sektion" (``dav_other_section``) on the
member's page, which whoever may change the organisational fields
(``members.may_change_organizationals``) may set: their number need not begin with the prefix,
still has to have the form, and is not sent to the office.

``dav_confirmation_mail`` is the office that confirms the numbers, the section's
"Geschäftsstelle". It is a setting of its own, empty and so off by default; it is not one of the
addresses Kompass otherwise mails. With it set, the office gets **one mail a day** (07:00, the
beat entry "members: DAV membership confirmation digest") listing every number that is set,
not confirmed, not a guest's, and not listed before, each with its own link to a page on which
the office confirms that the number is a membership of the section. Every number is listed once;
a new number is listed again. Numbers members had when this was installed count as listed, so the
first mail does not ask about the whole section. The link carries a random key that names
neither the member nor the number; it expires after ``dav_confirmation_days``, and a changed
number invalidates it. The mail's text is ``dav_confirmation_digest`` in ``texts.toml``
(placeholders ``{members}``, the list of names, numbers and links, ``{count}`` and ``{days}``).
Without ``dav_confirmation_mail`` nothing is sent and nothing is noted, so the numbers entered
meanwhile are in the first mail after it is set.

The holders of the permission ``members.confirm_dav_membership`` ("Darf DAV-Mitgliedschaften
bestätigen"; it is not part of editing a member) can confirm it on the member's page too, with
"DAV-Mitgliedschaft bestätigen" (``POST /api/members/{id}/dav-confirmation``), and take the
confirmation back with "DAV-Bestätigung zurücknehmen" (``DELETE``); taking it back does not ask
the office again. The **four-eyes rule**: nobody confirms or unconfirms their own membership,
even with the permission, unless they are a superuser. Grant it to the office's group; the
office's link from the daily mail needs no permission. The member's page shows the date of the confirmation; a changed number clears
it, wherever it is changed.

.. code-block:: toml

   [section]
   dav_number_prefix = "114/"
   dav_confirmation_mail = "geschaeftsstelle@dav-town.de"
   dav_confirmation_days = 30

Error reports to the admins
===========================

With ``[logging] email_admins = true``, Kompass mails errors to the addresses in ``[section]
admins``: errors in requests, failed Celery tasks (the ``celery_worker`` container, which sends
all mail) and errors of the LMTP mail router (the ``lmtp`` container, ``manage.py run_lmtp``).
With ``admins`` empty, nobody is mailed.

.. code-block:: toml

   [section]
   admins = [['Admin', 'admin@jdav-town.de']]

   [logging]
   email_admins = true
   # Failed tasks and LMTP errors; on unless set to false.
   email_worker_errors = true
   # The same error is mailed at most once in this many seconds; 0 mails every occurrence.
   error_email_interval = 3600

A report of a failed task names the task, its id, its arguments (shortened; lists and dicts inside
them show as ``[...]`` and ``{...}``) and the traceback. One of the LMTP router names the recipient
address it was delivering to; the message itself is not included.

Reports of tasks and the LMTP router are sent directly through the mail relay (``[mail] host``),
not through Celery, so that a failing mail task does not report itself through another one. A
relay that is down therefore gets no report through either; the errors are still in the logs of
the containers. Each step of talking to the relay (connecting, logging in, sending) is given up
after 10 seconds without an answer. Each kind of error (task and type of exception, or the place
in the code) is mailed once per ``error_email_interval``, however often it occurs; the logs have
every occurrence. ``error_email_interval = 0`` mails every occurrence. While memcached is
unreachable, each process mails each kind of error once per interval.

.. _development_manual/deployment/oauth-tokens:

OAuth2 tokens
=============

Kompass is the OAuth2 provider of its own frontend and can be one for other applications (see
:ref:`development_manual/authentication`). What its tokens may do and how long they last:

- **The REST API takes only tokens meant for it:** those of the frontend (``[oauth]
  frontend_client_id``), personal access tokens, and those of another application that asked for
  the ``kompass-api`` scope and whose user agreed to it. The API is not reserved to the frontend:
  an application with that scope acts with all its user's rights. A token another application
  obtained to sign its user in (``openid profile email``) is refused with ``401``, so that
  application cannot act in Kompass as that user. An application that asks for no scope gets
  ``openid profile email``, never ``kompass-api``.
- **The user's consent is the gate**, so register other applications without *skip
  authorization*: an application with it gets every scope it asks for, ``kompass-api`` included,
  without the user being shown the consent page. Only the frontend has it
  (``ensure_frontend_oauth_app``). A user who agreed once is not asked again for the same scopes.
- **Refresh tokens expire** after ``[oauth] refresh_token_expire_days`` (default ``14``) without
  being used. Each use issues a new one, so an application in use stays signed in. Using a refresh
  token a second time ends every token descended from the same sign-in. One of a deactivated
  account is refused.
- **A new password ends the account's OAuth2 tokens**, however it is set: the password reset link,
  the user administration of the frontend, or code saving the user (a signal on the user model compares the stored hash). Refresh tokens
  whose access token was revoked (``/o/revoke_token/``) end too. Django rehashing a password at
  sign-in ends nothing.
- **A reset ends the personal access tokens too**: the reset link, and someone setting another
  user's password. Whoever took the account over may have created one. Someone setting their own
  password from the frontend keeps their personal access tokens and the sign-in it is done from.
- **Second factors:** adding the first one, and an administrator resetting someone's, end the
  account's OAuth2 tokens as well; personal access tokens stay.
- **No password grant:** ``/o/token/`` answers ``grant_type=password`` with
  ``unsupported_grant_type``, whatever the application is registered for. It would swap a password
  for a token past the second factor, the sign-in throttle and the OIDC identity provider.
  Applications sign their users in with the authorization code grant (with PKCE where they cannot
  keep a secret).
- **The API's schema and docs** (``/api/openapi.json``, ``/api/docs``) are not served where
  ``[django] deployed = true``, unless ``[api] docs = true``.
- **Expired tokens are deleted every night** (03:30) by the ``celery_beat`` container, as
  ``manage.py cleartokens`` would. The periodic task ``logindata: clear expired tokens`` is created
  by a migration.

.. code-block:: toml

   [oauth]
   refresh_token_expire_days = 14

Hiding fields
=============

A section that does not use some fields of members, excursions or groups can hide them in
Kompass. List them, by their model field names, in the ``[fields]`` table of the
``settings.toml``:

.. code-block:: toml

   [fields]
   member_exclude = ["dav_badge_no", "ticket_no", "has_free_ticket_gym"]
   excursion_exclude = ["postcode"]
   group_exclude = ["contact_email"]

A hidden field is left out of the forms, the detail pages and the list columns and filters of the
internal Kompass frontend, and a tab whose every field is hidden is left out too. A value derived
from a hidden field goes with it, such as the age with ``birth_date`` or a group's time with
``start_time`` or ``end_time``. Hiding loses nothing: the field stays in the database, the API
still reads and writes it, and saving a form leaves its value as it is. Remove the name and
restart to show it again.

Hiding is not complete. It does not reach:

- the public pages: the registration forms still ask for every field they asked for before, and
  the data update (Echo) still asks for ``phone_number`` and requires ``dav_badge_no``. Hiding
  them there needs the setting on the public API and is left for a follow-up;
- the exports: the Excel and PDF files (member lists, excursion participant lists, crisis
  intervention list, notifications, SJR application, group checklist and the like) still carry
  the hidden fields' values.

Some hideable fields drive behaviour, which goes on with their stored value or the model's
default once they are hidden, and nobody can change it in the frontend any more:

- a member's ``active`` decides whether the member counts as active; ``confirmed`` whether the
  member is confirmed rather than a registration; ``user`` the account the member signs in with;
- a group's ``leiters`` are its youth leaders, who may see and edit its members and excursions;
  ``show_website`` and the other ``show_website_*`` fields decide what the public website shows;
- a group's ``year_from`` and ``year_to`` decide which members' birth years belong to it. Hidden,
  a new group keeps the model default, 2010 for both;
- an excursion's ``approved`` and ``no_costs`` decide the approval status and whether its
  leaders are reminded of a missing statement.

``manage.py check``, ``migrate`` and the ``master`` container stop with an error naming the
setting when it is not a list of names (``members.E001``), names a field that does not exist or
can't be hidden (``members.E002``, which lists the ones that can), or names a required field
(``members.E003``), or when ``[fields]`` has a key other than these three, such as a misspelt
``members_exclude`` (``members.E004``). Required are the fields every record needs: a member's ``prename``,
``lastname``, ``email``, ``gender`` and ``group``; an excursion's ``name``, ``date``, ``end``,
``groups``, ``jugendleiter``, ``difficulty`` and ``tour_type``; a group's ``name``.

.. _statement-reminders:

Statement reminders
===================

The leaders of an excursion are mailed a reminder when its statement is missing:
``statement_reminder_days`` days after the excursion's end there is still no statement, or only
one in preparation. The reminder repeats every as many days until the statement is submitted,
at most ``statement_reminder_count`` times. It links to the frontend's page that creates the
statement for the excursion, or to the draft. Rejected excursions, excursions without leaders and
excursions marked *No costs, no statement needed* are left out, and only excursions that ended within ``statement_reminder_days`` ×
``statement_reminder_count`` days are looked at, so turning the reminders on does not mail about
every old excursion. ``statement_reminder_days = 0`` turns them off.

An excursion's end is the later of its begin and its end: the end is optional and defaults to the
moment the excursion was created, so an excursion planned ahead may store an end before its begin.

The reminders are counted from the last one sent, not from the end, and they stop once the
window is over. An excursion that is first reminded about late in its window, e.g. because the
reminders were just turned on, its statement was taken back into preparation, or the end was
moved, therefore gets fewer than ``statement_reminder_count`` reminders. A reminder for an
excursion none of whose leaders has an e-mail address is not recorded.

*No costs, no statement needed* (``no_costs`` in the API) is a checkbox on the excursion, editable
by everyone who may edit the excursion. Nothing else in the data says that an excursion had no
costs: a statement in preparation without bills or allowances may just not have been filled in
yet, so it does not count, and the kilometres or the means of transport say nothing about
whether anything is claimed.

Each reminder is recorded before its mails go out, in a transaction that locks the excursion's
reminder record and checks again that the reminder is due. Two runs at once therefore never mail
a leader the same reminder twice, and a run that crashes while mailing uses the reminder up
rather than repeating it the next morning.

.. code-block:: toml

   [finance]
   statement_reminder_days = 14
   statement_reminder_count = 3

The ``celery_beat`` container runs them every morning at 07:00; the periodic task ``finance:
remind leaders of missing statements`` is created by a migration. The mail text is
``statement_reminder`` in ``texts.toml``, with the placeholders ``{name}``, ``{excursion}``,
``{time_period}``, ``{end}``, ``{status}``, ``{link}`` and ``{finance_mail}``.

Waiting list and crisis intervention lists
==========================================

Three periodic tasks of the ``celery_beat`` container used to be set up by hand in the old
administration's periodic-task pages. Since 3.0, ``migrate`` (which the master container runs on
every start) creates their entries and sets their times from ``settings.toml``:

- ``members: ask waiters to confirm`` asks everybody on the waiting list whose last confirmation
  is older than ``[waitinglist] confirmation_frequency`` days to confirm again (at most
  ``max_reminder_count`` reminders, ``confirmation_reminder_frequency`` days apart);
- ``members: notify leaders of crisis intervention lists`` tells the leaders of every excursion
  that starts within 48 hours which participants the list will have;
- ``members: send crisis intervention lists`` sends the list of every excursion that starts within
  24 hours to ``[section] crisis_intervention_mail``. It always runs at midnight, the time the
  leaders' heads-up names;
- ``members: take anonymised snapshots`` takes the stored tables of the anonymised access tokens
  and deletes expired ones (see :ref:`development_manual/anonymised_tokens`). It runs daily, also
  while ``[api] anonymised_enabled`` is off, when it only deletes expired snapshots. This entry
  is new in the version after 3.0; the others were set up by hand before.

.. code-block:: toml

   [schedules]
   # Times of day, "HH:MM" in German time (Europe/Berlin); "" switches the task off.
   waiting_confirmation = "10:00"
   crisis_intervention_notification = "10:00"
   anonymised_snapshots = "00:00"

A changed time takes effect on the next start. An entry an installation created by hand for one of
these tasks is taken over (renamed and rescheduled) instead of duplicated; if there were several,
delete the others. Without the administration, ``manage.py shell`` is the way to look at the
entries: ``PeriodicTask.objects.values("name", "task", "enabled", "crontab")`` from
``django_celery_beat.models``.

Youth leader group
==================

Kompass knows who the youth leaders are by membership in one group. Only its members are offered
as leaders of a group, an excursion or a Klettertreff. The group is called
``Jugendleiter`` unless the ``settings.toml`` names another one:

.. code-block:: toml

   [misc]
   youth_leader_group = 'Jugendleiter'

Kompass creates the group during ``migrate`` (which the ``master`` container runs when it starts),
so it always exists. It can't be deleted or renamed, neither in Kompass nor through the API,
and no other group can be created with or renamed to its name.
To use a different group, change ``youth_leader_group`` and restart. If no group of that name
exists yet, an empty one is created, and you need to add the youth leaders to it. The old group is
then an ordinary group that can be deleted.

.. _development_manual/deployment/upgrading-from-2.2:

Upgrading from 2.2
==================

Release 3.0 removes the Django admin: everything is done in the frontend under ``/kompass``. The
*Upgrade notes* of 3.0 in ``CHANGELOG.md`` are the checklist; in short:

- **Back up the database**, and ``django_admin_log`` in particular if you want its raw rows:
  ``migrate`` imports the admin's history into the audit trail and then drops
  ``django_admin_log``, ``jet_bookmark`` and ``jet_pinnedapplication``.
- **The old administration's hostname** (``nginx`` service, port ``3001``) only forwards to
  ``frontend_base_url`` now. Keep it while old bookmarks should keep working, then remove it
  (see `The frontend and the old administration`_).
- **Remove** ``[sidebar]`` from ``settings.toml`` (ignored), and make sure ``[django]
  frontend_base_url`` is not empty.
- **Run** ``python jdav_web/manage.py collectstatic --clear --noinput`` once in the master
  container to drop the admin's and django-jet's static files.
- **Grant the new permissions** to the right permission groups: ``mailer.manage_mailtemplate``
  (shared mail templates), ``notify.manage_notificationrule`` (notification rules),
  ``members.confirm_dav_membership`` (DAV membership confirmation) and ``audit.view_auditentry``
  (the "Protokoll" page). No default group has any of them.
- **Check the new settings**: ``[schedules]`` (see `Waiting list and crisis intervention
  lists`_), ``[fields]`` (see `Hiding fields`_), ``[section] dav_number_prefix``,
  ``dav_confirmation_mail`` and ``dav_confirmation_days`` (see `DAV membership numbers`_),
  ``[finance] statement_reminder_days`` and ``statement_reminder_count`` (see
  `Statement reminders`_), ``[django] instance_label`` and ``instance_color``, ``[audit]``,
  ``[notify] max_per_rule_per_hour``, ``[api] invitation_throttle_rate`` and ``[logging]
  email_worker_errors`` and ``error_email_interval``.
- **Celery worker and beat must run**: messages are now sent by the worker, and migrations
  create new beat schedules (audit pruning, notification digests and pruning, DAV confirmation
  digest, statement reminders, stale-message check, excursion registration key cleanup).

.. _development_manual/deployment/upgrading-from-2.1:

Upgrading from 2.1
==================

Release 2.2 makes the frontend the default interface: it serves the main domain, and the old
administration moves, unchanged, to a hostname of its own until it is removed in 3.0. The
recommended way is to swap the hostnames of the frontend's pilot and of the main site; see
:ref:`development_manual/deployment/spa-default`.

2.2 also contains changes that need an operator's action before the upgrade, among them a secret
key of at least 50 characters whenever debug mode is off, ``REDIS_PASSWORD`` in ``.env`` for the
compose files, the ``kompass-api`` scope for third-party OAuth2 applications, and linking OIDC
accounts by ``sub``. The *Upgrade notes* of version 2.2.0 in ``CHANGELOG.md`` (see
:ref:`development_manual/releases`) are an ordered checklist of everything to do before, during
and after the upgrade. Work through it from the top.

.. _development_manual/deployment/upgrading-from-2.0:

Upgrading from 2.0
==================

Release 2.1 replaces the finance calculations of 2.0 with the section's finance rules (see
*Finance rules* under `Local configuration`_). For the stock configuration the figures stay the
same, but check this against your own data **before** you upgrade the production instance:

1. Make a backup of the production database.
2. Restore it into a staging instance that runs the new release, and let its ``master``
   container run ``migrate`` as usual.
3. In the staging instance, run

   .. code-block:: console

      docker compose exec master python jdav_web/manage.py finance_upgrade_check

   The command changes nothing. For every submitted and every paid statement it computes the
   allowance, the subsidies, the organisation fee, the LJP contribution and the total twice: the
   way 2.0 did, and the way the new release does. It also checks that at least one member holds
   the permission to process submitted statements (``finance.process_statementsubmitted``). It
   prints every difference it finds and exits with an error if there is any.

4. Upgrade the production instance only if the command reports no problem. If you cannot use a
   staging instance, run the command right after the upgrade, before anybody works with
   Kompass, and restore the backup if it reports a problem.

The release notes in ``CHANGELOG.md`` list everything else to check when upgrading to 2.1, such
as new settings and the Kompass access (``is_staff``) the frontend and the API now require.

Who may confirm a statement
---------------------------

Since 2.1, confirming a submitted statement records a signature, and the finance rules decide
whose signature counts. The reference rules ask for one signature from a **member** who holds
``finance.process_statementsubmitted``, directly, through a group, or as a superuser. An
account without a linked member counts as a signature only if at least one member holds the
permission. If no member holds it, for example because the treasurers use administrator
accounts without a member record, nobody can confirm a statement, and Kompass says so when
somebody tries. ``finance_upgrade_check`` reports this case. To fix it, link a member to the
treasurers' accounts, or give the permission to a member's account. The account that
``ensuresuperuser`` creates on a new installation already has a member.

Kompass does not count an administrator without a member record as a signer on its own. The
rules name the people who may sign, and a step with nobody left to sign stays closed. Otherwise
a rule that excludes everyone, for example "nobody who is paid by this statement", would let
anybody sign instead.

Migrating old material data
===========================

Kompass has two material managements. The old one (the ``material`` app: categories, material
parts and their owners) was only reachable through the Django admin, which 3.0 removed. Its
tables are still there in 3.0, but nothing shows them any more, and the app will be removed in
a later release. The new one (the ``equipment`` app) is what the frontend shows. Upgrading does
not touch either: the old data stays where it is, and the new material management starts empty.

To carry the old data over, run ``migrate_material_to_equipment``. This is optional, and nothing
runs it on its own. Run it **before upgrading to the release that removes the** ``material``
**app**, since that release no longer has the old tables; running it now is simplest.
Without ``--apply`` the command only prints what it would create, and the warnings below:

.. code-block:: console

   docker compose exec master python jdav_web/manage.py migrate_material_to_equipment
   docker compose exec master python jdav_web/manage.py migrate_material_to_equipment --apply

``--apply`` writes everything in one transaction. Every created row remembers the id of the old
row it came from (``legacy_category_id`` on tags, ``legacy_material_id`` on product types and
pieces), so a second run skips what it migrated before and only adds material parts created
since. A material part is migrated once: later changes to it are not carried over. If the new
material management already has tags, product types, pieces, sizes or locations that did not come
from the old one, ``--apply`` refuses, so the same rope does not end up there twice. Pass
``--allow-existing`` to migrate anyway.

The old data maps as follows:

.. list-table::
   :header-rows: 1

   * - Old (``material``)
     - New (``equipment``)
   * - Material category, its name
     - Tag, its name
   * - Material part: name, description, photo
     - Product type: name, description, photo (the same file)
   * - Material part: lifetime (years)
     - Product type: usage period (years); a lifetime of 0 gives none
   * - Material part: categories
     - Product type: tags
   * - Material part: quantity
     - That many pieces of the product type, each with the part's purchase date
   * - Ownership: member and count
     - ``count`` of these pieces get the member as holder, each recorded as a transfer to the
       member in the piece's custody history. The remaining pieces have no holder.

The old material management has no PSA marking, serial numbers, inspections, retirement, owner
groups, locations, loans or reservations, so these stay empty in the new one: the pieces are
active, not personal protective equipment, and belong to the whole section. No old field is
dropped. The command warns about, and handles, rows that do not map cleanly:

- An ownership of a member that no longer exists (possible only where the database did not
  delete it along with the member): its pieces get no holder.
- An ownership with a count of 0 or less: skipped.
- Ownerships that add up to more than the part's quantity: one piece per owned piece is created.
- A material part without any pieces: the product type is created without pieces.
- A lifetime of 0 years: the product type gets no usage period.

Startpage texts
===============

The text of a startpage post or section is markdown and nothing else. Up to 2.1 it was also
rendered as a Django template, with the request of the visitor in its context, so that anybody
allowed to edit a page could read the session cookies of the people visiting it. Template syntax
in a text (``{{ … }}``, ``{% … %}``, for example ``{% static 'img/map.png' %}``) is now shown as
written. Before upgrading, look for such texts, for example with

.. code-block:: console

   docker compose exec master python jdav_web/manage.py shell -c "from startpage.models import Post, Section; [print(type(o).__name__, o.urlname) for m in (Post, Section) for o in m.objects.all() if '{{' in o.website_text or '{%' in o.website_text]"

and replace the template tags by plain URLs, such as ``/static/img/map.png``.

Signing in through an OIDC provider
===================================

Where Kompass signs users in through an external OpenID Connect provider (``[oidc] enabled``),
logins are matched to accounts by the provider's ``sub`` claim, not by the username claim, and
every login sets Kompass access and superuser status to the ``groups`` claim. Accounts from
before this change are not linked to a subject yet, and their next login is refused. Before
upgrading, read :ref:`development_manual/oidc_accounts` and either link the accounts with
``manage.py link_oidc_account`` or set ``link_existing_by_username`` for the transition.

Forwarding addresses and usernames
==================================

Mail to ``<name>@<domain>`` reaches either a forwarding address or the login with that
username, compared without regard to case. Kompass refuses a forwarding address named like an
existing login and a login named like an existing forwarding address. Installations from before
that check may still hold such a pair, and there only the forwarding address receives the mail.
To list them:

.. code-block:: bash

   docker compose exec master python jdav_web/manage.py check_address_collisions

The command changes nothing and exits with an error while any pair remains. Rename one side of
each pair it reports.

.. _development_manual/deployment/access-report:

Reporting who holds which permission
====================================

Kompass is getting a new permission model (roles of capabilities, see the permission redesign
proposal, PR #493). Before anything is migrated, ``manage.py access_report`` lists today's grants,
so the merges the new model needs can be decided on the section's real data:

* the permission groups, their accounts and their permissions;
* every account's own permissions, and where the ``auth`` and ``logindata`` copies of the
  account permissions disagree (only the ``logindata`` copy counts);
* the member access lists (the "Berechtigungen" of members and groups): rows per field, a few
  examples, and whether the lists by member (``*_members``) are used at all;
* group leaders, excursion leaders and the finance role assignments with their dates;
* codenames that the new model merges into one capability, and every holder that has only
  part of them (the import would refuse these), in particular for
  ``may_invite_as_user``/``may_set_auth_user`` and the website, category, mail delivery and
  transaction rights;
* granted codenames the new model doesn't know, and those it drops on purpose;
* superusers, and accounts with Kompass access with and without any permission that matters.

.. code-block:: bash

   docker compose exec -T master python jdav_web/manage.py access_report > access-report.txt
   docker compose exec -T master python jdav_web/manage.py access_report --json > access-report.json

The command only reads the database. Accounts appear by id and members by id (with the id of
their account), never with names or contact data; ``--names`` adds usernames, and nothing shows
more. Permission groups, member groups and finance roles appear by name. ``--examples N`` sets
how many example rows to show per access-list field (default 5). Send the report to the
maintainers as it is, or with ``--names`` only if they need to know who an account is.

Who sees uploaded files
=======================

Uploaded files live in ``media/`` and are served under ``/media/`` only after Django has
decided who may see them; nginx hands them out from its internal ``/protected`` location, so
never point a web server directly at ``media/``.

* Registration forms, extra documents, training certificates, receipts (``bill_images/``) and
  mail attachments go to whoever may see the member, statement or message they belong to, the
  same permission the API checks before it lists the file. Anyone else, staff included, gets
  ``404``; visitors who are not signed in are sent to the login.
* Member photos (``people/``) are public only for the people the public website shows: the
  youth leaders of groups shown on the website, the members of groups a post is about and the
  people credited on a post. Every other photo is treated like a registration form.
* Post and material images (``images/``) are public. Equipment photos and manuals
  (``equipment/``), link icons (``icons/``) and images that earlier versions uploaded into
  markdown texts (``markdownx/``) need Kompass access. Any other directory in ``media/`` is not served at all.
* ``memberlists/`` is never served. Generated lists and forms are written there into a
  directory of their own for each request and deleted once they have been sent to the browser
  or by mail, or when generating them fails. Earlier versions wrote lists, forms, proofs and
  exports straight into ``memberlists/`` and left them there. ``manage.py discard_old_renders``
  deletes every file directly in ``memberlists/``, and render directories older than a day,
  which only a worker killed in the middle of a render leaves behind. The master container runs
  it on every start; without the Docker images, run it once after upgrading (``--dry-run``
  lists what it would delete):

  .. code-block:: bash

     python jdav_web/manage.py discard_old_renders

Memory and worker processes
===========================

Most of a Kompass installation's memory goes to its Python processes, each a full copy of
Django: the two uwsgi pools (``spa_master`` and ``master``), the Celery worker, beat and the
LMTP router. What they settle at, measured with a section of 1500 members and a mix of the
frontend's API calls, PDFs and messages to groups:

.. list-table::
   :header-rows: 1

   * - Container
     - Processes
     - Memory under load
   * - ``spa_master``
     - uwsgi master + 4 workers × 4 threads
     - ~750 MB
   * - ``master``
     - uwsgi master + 1 worker × 2 threads
     - ~190 MB
   * - ``celery_worker``
     - main process + 2 children
     - ~225 MB
   * - ``celery_beat``
     - 1 (none with ``CELERY_BEAT_EMBEDDED=true``)
     - ~135 MB
   * - ``lmtp``
     - 1
     - ~120 MB
   * - ``redis``, ``cache``, ``nginx``, ``spa``
     -
     - a few MB each

uwsgi and Celery load the application once and fork their workers from it, so the workers
share what was loaded until they write to it (``jdav_web/preload.py``). The memory of a
single process (``RSS``, what ``top`` shows) therefore counts the shared part in every worker
again; ``docker stats`` shows what a container really uses. The image runs every process with
jemalloc as its memory allocator, which hands memory back to the system sooner than glibc's.

Each of these can be changed in the container's environment, without editing the image:

``UWSGI_PROCESSES``, ``UWSGI_THREADS``, ``UWSGI_RELOAD_ON_RSS``
   The uwsgi pool of the container they are set in (``spa_master``: ``4``, ``4``, ``400``;
   ``master``: ``1``, ``2``, none). One process per CPU of the host is what keeps a page's
   five or six parallel API calls from queuing; fewer save ~150 MB each. ``reload-on-rss``
   replaces a worker whose RSS, the shared part included, grows past this many MB.
``CELERY_CONCURRENCY`` (``2``), ``CELERY_PREFETCH_MULTIPLIER`` (``16``)
   The Celery worker's children and how many tasks it reserves per child. Tasks are rare and
   short, so two children are plenty; each one more costs ~20 MB. The worker has to reserve
   enough tasks to get past the mail chunks waiting for their rate limit, or every other task
   queues behind them: keep the product of the two at 32 or more.
``CELERY_MAX_TASKS_PER_CHILD`` (``200``), ``CELERY_MAX_MEMORY_PER_CHILD`` (``300000``, KiB)
   When a child is replaced by a fresh one.
``CELERY_BEAT_EMBEDDED`` (``false``)
   ``true`` runs beat inside the Celery worker, as a process forked from it, which costs
   ~25 MB instead of the ``celery_beat`` container's ~135 MB. That container then only waits;
   delete it from your ``docker-compose.yaml``. The compose files pass this variable to every
   Kompass container, so set it in ``.env``. Set only for ``celery_worker`` (or with a second
   worker), two beats run, but only one of them sends the periodic jobs (reminders, crisis
   intervention lists): every beat takes a lock in Redis before it sends anything and renews
   it every few seconds. The other one stands by and logs ``Another Celery beat runs (…),
   this one stands by``, naming the container and process that holds the lock. When the
   holder stops, the other takes over within about a minute, once the lock is released or has
   expired. The memory of the second beat is still spent, so set the variable where the beat
   container sees it as well.
``LD_PRELOAD``
   Empty switches jemalloc off and Python back to glibc's allocator.

Set them per service in a ``docker-compose.override.yaml`` beside your
``docker-compose.yaml``, which ``docker compose`` reads as well and merges with it (an
``environment`` list in the service itself would replace the shared one):

.. code-block:: yaml

   services:
     spa_master:
       environment:
         - UWSGI_PROCESSES=2

redis and memcached are left as they come. redis holds the task queue and nothing else, a
few MB; an eviction policy (``maxmemory-policy``) would drop queued tasks, mail among them.
memcached is capped at 64 MB, its default.

Networks and internal services
==============================

Besides the containers serving Kompass, the compose files run redis (the task queue) and
memcached (the cache), and the ``lmtp`` container accepts incoming mail. None of these may be
reachable by anything but Kompass itself:

* Whoever can write to **memcached** runs code in the web workers: Django unpickles what it
  reads from the cache, and memcached has no authentication.
* Whoever can write to **redis** can queue tasks, sending mail among them.
* Whoever can reach **LMTP** can have mail forwarded under the section's name.

The compose files therefore use three networks:

``backend``
   An ``internal`` network (no route out, no published ports) with redis and memcached, and in
   ``deploy/complete`` the database. Only the Kompass containers (``master``, ``spa_master``,
   ``celery_worker``, ``celery_beat`` and ``lmtp``) join it.
``main`` (``default`` in ``deploy/complete``)
   The Kompass containers, which reach the database and the mail relay on the host through it.
``web``
   nginx and the SPA container, only to publish their ports. They talk to uwsgi through a socket
   on a shared volume and reach no other container.

redis in addition requires a password (``requirepass``). The compose files take it from
``REDIS_PASSWORD`` in the ``.env`` file and refuse to start without one. Kompass reads the same
variable and puts the password into the broker URL. Where redis is not started by these compose
files, set it in the settings (or the secrets file) instead:

.. code-block:: toml

   [django]
   broker_url = 'redis://redis:6379/0'
   # Overrides the REDIS_PASSWORD environment variable. Empty: no password.
   redis_password = '...'

memcached has no password to set, so keeping it off every network but ``backend`` is the only
protection it has.

The port of the ``lmtp`` service, 8024, is not published. The MTA reaches it over a network
both share, see "Reaching the router" in the :ref:`mail routing docs
<development_manual/mail_routing>`. nginx and the SPA container are published on
``127.0.0.1`` only, for the TLS proxy on the same host.

nginx runs its worker processes, which handle the requests, as the unprivileged ``nginx`` user
(uid 101) of its image; only the master process is root, to bind port 80. The workers have to
be able to read the static files, the uwsgi socket and the uploaded files under ``media/``.
Kompass creates all of them readable for others (files ``0644``, directories ``0755``, the
socket ``0666``), but a ``media`` directory created by hand on the host may not be. If uploaded
files answer ``403``, run ``chmod -R o+rX media``.

Kubernetes
----------

The same separation applies to a deployment on Kubernetes, where it is expressed as
``NetworkPolicy`` objects (the cluster's network plugin has to enforce them):

* Give redis and memcached an ingress policy that admits only the pods of the Kompass image
  (web, SPA backend, celery worker and beat, LMTP), selected by their labels, on ports 6379 and
  11211, and no egress at all.
* Admit traffic to the LMTP pod on port 8024 only from the MTA's pods (or the MTA's address,
  with an ``ipBlock``), and do not expose it through a ``Service`` of type ``NodePort`` or
  ``LoadBalancer``.
* Admit traffic to the nginx pods only from the ingress controller.
* Set ``REDIS_PASSWORD`` from a ``Secret`` for both the redis pod (``--requirepass``) and the
  Kompass pods.

.. rubric:: Footnotes

.. [#ip-address] The choice of the subnet ``10.26.42.0/24`` is arbitrarily chosen
   from the `list of private IPv4 addresses`_. If by coincidence this specific subnet
   is already used on your system, you can replace this by any other subnet from the linked
   list. Note that in this case you need to replace all references to ``10.26.42.0/24``
   and ``10.26.42.1`` by your choice, including in the ``networks`` section
   of the ``docker-compose.yaml``.

.. _official instructions: https://docs.docker.com/engine/install/debian/
.. _Kompass repository: https://github.com/chrisflav/kompass
.. _list of private IPv4 addresses: https://en.wikipedia.org/wiki/Private_network#Private_IPv4_addresses
.. _certificate agreement: https://letsencrypt.org/documents/LE-SA-v1.4-April-3-2024.pdf
.. _Kompass-tailored mailserver: https://git.jdav-hd.merten.dev/digitales/kompass-mailserver
