from celery import shared_task
from django.core.management import call_command
from oauth2_provider.models import clear_expired


@shared_task
def clear_expired_tokens():
    """Once a day: delete expired OAuth2 tokens, what ``manage.py cleartokens`` does.

    Refresh tokens past ``REFRESH_TOKEN_EXPIRE_SECONDS`` among them, which are
    refused from then on anyway (``logindata.oauth``).
    """
    clear_expired()


@shared_task
def clear_expired_sessions():
    """Once a day: delete expired sessions, what ``manage.py clearsessions`` does.

    The database session backend keeps a row per sign-in until then.
    """
    call_command("clearsessions")
