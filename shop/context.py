from .models import SiteConfig


def site(request):
    from django.conf import settings
    return {'cfg': SiteConfig.get(), 'ADMIN_PATH': settings.ADMIN_PATH}
