#!/usr/bin/env bash

cd /app/jdav_web

# exec: the router is PID 1 then, and gets docker stop's SIGTERM.
exec python manage.py run_lmtp
