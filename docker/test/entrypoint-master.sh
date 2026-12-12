#!/usr/bin/env bash

set -o errexit

HTMLCOV_DIR=/app/jdav_web/htmlcov

mysql_ready() {
cd /app/jdav_web
python << END
import sys

from django.db import connections
from django.db.utils import OperationalError

db_conn = connections['default']

try:
    c = db_conn.cursor()
except OperationalError:
    sys.exit(-1)
else:
    sys.exit(0)

END
}

until mysql_ready; do
    >&2 echo 'Waiting for MySQL to become available...'
    sleep 1
done
>&2 echo 'MySQL is available'

cd /app

# Unconditional: the source tree is bind-mounted, so a `.po` updated on the
# host leaves the compiled `.mo` behind and gettext falls back to the English
# msgid for every message added since the catalogue was last built.
# A subshell so the rest of the script keeps its own working directory;
# scoped to the project tree, which is where every catalogue lives.
(cd jdav_web && python manage.py compilemessages --locale de -v 0)

cd jdav_web

# Default verbosity to 2 if not set
VERBOSITY=${DJANGO_TEST_VERBOSITY:-2}

set +o errexit

# Run the tests in parallel worker processes, one per CPU by default. Django
# gives each worker a copy of the test database (cloned with `mysqldump`); the
# grant lets the `kompass` user create them, also on a database volume that was
# initialised before it was added to provision/mysql/init.
PARALLEL=${DJANGO_TEST_PARALLEL:-auto}
mariadb -h db -u root -p"$MYSQL_ROOT_PASSWORD" -e "GRANT ALL PRIVILEGES ON \`test_kompass%\`.* TO 'kompass'@'%';"

KEEPDB_ARG=""
if [[ "$DJANGO_TEST_KEEPDB" == 1 ]]; then
    KEEPDB_ARG="--keepdb"
fi

coverage erase
coverage run manage.py test startpage finance members contrib logindata mailer notify material equipment ludwigsburgalpin feedback audit access test_data jdav_web -v $VERBOSITY --noinput --parallel $PARALLEL $KEEPDB_ARG 2>&1 | tee "$HTMLCOV_DIR/test_output.txt"
TEST_EXIT_CODE=${PIPESTATUS[0]}

set -o errexit

# Each worker process wrote its own data file.
coverage combine
# Each report analyses every source file again, the HTML one for about 20 s.
# CI publishes none of it, so it skips the HTML (KOMPASS_TEST_HTML_REPORT=0)
# and reads the totals from the JSON and the text report.
if [[ "${KOMPASS_TEST_HTML_REPORT:-1}" == 1 ]]; then
    coverage html --show-contexts
fi
coverage json -o htmlcov/coverage.json
coverage report --show-missing | tee htmlcov/coverage_report.txt

echo "$TEST_EXIT_CODE" > "$HTMLCOV_DIR/test_exit_code.txt"
echo "ok" > "$HTMLCOV_DIR/run_status.txt"

echo "Saved coverage report in htmlcov/coverage_report.txt. Exiting."

exit $TEST_EXIT_CODE
