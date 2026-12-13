"""System checks for the mail routing (see ``mailer.routing``)."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import checks
from django.db import connections
from django.db import DatabaseError
from django.db.models import Q

from .addresses import reserved_local_parts


@checks.register()
def check_frontend_base_url(app_configs, **kwargs):
    """Refuse a deployment that does not say where its frontend is.

    Every link Kompass mails -- the self-service links, the administration's
    pages, the material management, ``List-Unsubscribe`` -- goes to the
    frontend, which serves all the pages there are; see
    ``mailutils.frontend_url``. Without its address those links are relative,
    and no mail client opens them.
    """
    if settings.FRONTEND_BASE_URL.strip():
        return []
    return [
        checks.Error(
            "[django] frontend_base_url is empty, so the links in mails lead nowhere.",
            hint="Set [django] frontend_base_url to the address the frontend is served "
            "from, e.g. 'https://jdav-town.de'.",
            id="mailer.E001",
        )
    ]


@checks.register(checks.Tags.database)
def check_reserved_usernames(app_configs, databases=None, **kwargs):
    """Warn about logins whose username is a reserved local part.

    New logins cannot take such a name, but one that got it earlier keeps it,
    and mail to its personal address is refused from now on. Runs with
    ``migrate`` and ``check --database default``.
    """
    if not databases:
        return []
    try:
        reserved = Q()
        for name in reserved_local_parts():
            reserved |= Q(username__iexact=name)
        usernames = list(
            get_user_model()
            .objects.filter(reserved)
            .order_by("username")
            .values_list("username", flat=True)
        )
    except DatabaseError:
        # before the first migration there are no logins to look at
        return []
    if not usernames:
        return []
    return [
        checks.Warning(
            "The logins {} have reserved usernames; mail to their personal addresses "
            "is refused.".format(", ".join(usernames)),
            hint="Rename the logins if their owners should receive mail, or create a "
            "forwarding address of that name to route the mail somewhere on purpose.",
            id="mailer.W001",
        )
    ]


@checks.register(checks.Tags.database)
def check_utf8mb4(app_configs, databases=None, **kwargs):
    """Warn about MySQL/MariaDB tables that cannot store every character.

    Django talks ``utf8mb4`` to the server, but a text column in ``latin1`` or
    the three-byte ``utf8`` refuses an arrow or an emoji, and saving a message
    or a piece of feedback with one fails with a server error. What counts is
    the character set of each column, not the table's default: changing the
    default without ``CONVERT TO`` leaves the columns as they were. A table
    whose default is not ``utf8mb4`` is named too, as columns added to it later
    get that default. A database created by an older server default may have
    such tables. Runs with ``migrate`` and ``check --database default``.
    """
    if not databases:
        return []
    connection = connections["default"]
    if connection.vendor != "mysql":
        return []
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT c.table_name FROM information_schema.columns c "
                "JOIN information_schema.tables t "
                "ON t.table_schema = c.table_schema AND t.table_name = c.table_name "
                "WHERE c.table_schema = DATABASE() AND t.table_type = 'BASE TABLE' "
                "AND c.character_set_name IS NOT NULL AND c.character_set_name <> %s "
                "UNION "
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' "
                "AND table_collation NOT LIKE %s "
                "ORDER BY 1",
                ["utf8mb4", "utf8mb4%"],
            )
            tables = [row[0] for row in cursor.fetchall()]
    except DatabaseError:
        return []
    if not tables:
        return []
    return [
        checks.Warning(
            "The tables {} have text columns that do not use the utf8mb4 character set; "
            "text with characters such as arrows or emoji cannot be saved in them.".format(
                ", ".join(tables)
            ),
            hint="After a backup, convert each table with ALTER TABLE <table> CONVERT TO "
            "CHARACTER SET utf8mb4 COLLATE <collation>, using the utf8mb4 collation the "
            "other tables have (e.g. utf8mb4_general_ci); see the deployment manual.",
            id="mailer.W002",
        )
    ]
