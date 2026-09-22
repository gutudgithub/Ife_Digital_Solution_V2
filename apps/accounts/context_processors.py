from django.conf import settings
from django.http import HttpRequest


def onboarding_configuration(request: HttpRequest) -> dict[str, object]:
    del request
    return {
        "self_service_signup_enabled": settings.SELF_SERVICE_SIGNUP_ENABLED,
    }
