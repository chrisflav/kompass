import os

from celery import Celery
from celery.signals import task_failure

from .error_reports import report_task_failure

# set the default Django settings module for the 'celery' program.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jdav_web.settings")

app = Celery()
app.config_from_object("django.conf:settings")
app.autodiscover_tasks()

# Mail the admins about failed tasks, see error_reports.py.
task_failure.connect(report_task_failure)

if __name__ == "__main__":
    app.start()  # pragma: no cover
