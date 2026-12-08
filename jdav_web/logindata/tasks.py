from celery import shared_task
from oauth2_provider.models import clear_expired


@shared_task
def clear_expired_tokens():
    """Once a day: delete expired OAuth2 tokens, what ``manage.py cleartokens`` does.

    Refresh tokens past ``REFRESH_TOKEN_EXPIRE_SECONDS`` among them, which are
    refused from then on anyway (``logindata.oauth``).
    """
    clear_expired()
