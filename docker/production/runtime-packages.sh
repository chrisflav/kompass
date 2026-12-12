#!/bin/bash
# Prints the Debian packages that ship the shared libraries the compiled
# modules under /opt/venv (and its `uwsgi`) link against, one per line, for
# the `base` stage of docker/production/Dockerfile to install. Libraries a
# wheel bundles itself lie under /opt/venv and are skipped, as is Python's own
# under /usr/local.
#
# Fails, rather than leaving a library out of the list, when a binary cannot
# be read, a library is not found, or no package owns one. `base` runs it
# again, once the packages are installed, as the check that nothing is missing.
set -euo pipefail

# A library a wheel bundles (e.g. under `pillow.libs/`) finds its siblings
# through the RPATH of the module that loads it; read on its own, ldd reports
# them as not found. A name that lies under /opt/venv is such a sibling.
bundled=$(find /opt/venv -type f \( -name '*.so' -o -name '*.so.*' \) -printf '%f\n')

libs=$(
    find /opt/venv -type f \( -name '*.so' -o -name '*.so.*' -o -path /opt/venv/bin/uwsgi \) -print0 \
        | xargs -0 -r -n 1 ldd \
        | awk -v bundled="$bundled" '
            BEGIN { n = split(bundled, names, "\n"); for (i = 1; i <= n; i++) known[names[i]] = 1 }
            $2 == "=>" && $3 == "not" && !($1 in known) { print "missing: " $1 > "/dev/stderr"; bad = 1 }
            $2 == "=>" && $3 ~ /^\// { print $3 }
            END { exit bad }'
)

# The path dpkg recorded for a library may be the one ldd names or the file
# behind it, and on a merged-/usr system either with or without the /usr
# prefix (/lib/x86_64-linux-gnu is a link to /usr/lib/x86_64-linux-gnu).
candidates() {
    local path
    for path in "$1" "$(realpath "$1")"; do
        echo "$path"
        case "$path" in
            /usr/*) echo "${path#/usr}" ;;
            *) echo "/usr$path" ;;
        esac
    done
}

for lib in $(sort -u <<<"$libs"); do
    case "$(realpath "$lib")" in
        /opt/venv/* | /usr/local/*) continue ;;
    esac
    owners=""
    for path in $(candidates "$lib"); do
        # `dpkg-query -S` prints `pkgA, pkgB: /path`, and `diversion by …`
        # lines besides, which name no owner.
        owners=$(dpkg-query -S "$path" 2>/dev/null \
            | grep -v '^diversion ' \
            | sed -e 's/: [^ ]*$//' -e 's/, /\n/g' || true)
        [ -n "$owners" ] && break
    done
    if [ -z "$owners" ]; then
        echo "no package owns $lib" >&2
        exit 1
    fi
    echo "$owners"
done | sort -u
