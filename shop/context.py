from .models import SiteConfig


def site(request):
    from django.conf import settings
    is_management = request.path.startswith('/manage/')
    lang = 'en' if is_management else request.session.get('ui_lang', 'fa')
    if lang not in ('fa', 'ps', 'en'):
        lang = 'fa'
    cfg = SiteConfig.get()
    def localized(base, language):
        if language == 'en':
            return getattr(cfg, base + '_en', '') or getattr(cfg, base)
        if language == 'ps':
            return getattr(cfg, base + '_ps', '') or getattr(cfg, base)
        return getattr(cfg, base)
    return {'cfg': cfg, 'ADMIN_PATH': settings.ADMIN_PATH,
            'ui_lang': lang, 'text_dir': 'ltr' if lang == 'en' else 'rtl',
            'is_management': is_management,
            'shop_name': ('CartYar' if is_management and not cfg.shop_name_en else localized('shop_name', lang)),
            'shop_support_text': localized('support_text', lang),
            'shop_notice': localized('notice', lang)}
