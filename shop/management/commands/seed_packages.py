from django.core.management.base import BaseCommand

from shop.models import Card, ISP, Package, SiteConfig

DEFAULTS = [  # Dari name, English name, Pashto name, GB
    ('۱ گیگابایت', '1 GB', '۱ ګیګابایټ', 1),
    ('۲ گیگابایت', '2 GB', '۲ ګیګابایټ', 2),
    ('۳ گیگابایت', '3 GB', '۳ ګیګابایټ', 3),
    ('۵ گیگابایت', '5 GB', '۵ ګیګابایټ', 5),
    ('۱۰ گیگابایت', '10 GB', '۱۰ ګیګابایټ', 10),
]


class Command(BaseCommand):
    help = 'بسته‌های پیش‌فرض را می‌سازد (اگر نباشند). با --demo کارت‌های آزمایشی هم اضافه می‌کند.'

    def add_arguments(self, p):
        p.add_argument('--demo', action='store_true')

    def handle(self, *a, **o):
        config = SiteConfig.get()
        config_changed = False
        if config.shop_name == 'کارت‌یار':
            config.shop_name = 'کارتک'
            config_changed = True
        if not config.shop_name_en or config.shop_name_en == 'CartYar':
            config.shop_name_en = 'Cartak'
            config_changed = True
        if not config.shop_name_ps or config.shop_name_ps == 'کارټ‌یار':
            config.shop_name_ps = 'کارتک'
            config_changed = True
        if not config.support_text_en:
            config.support_text_en = 'Contact us if you need help.'
            config_changed = True
        if not config.support_text_ps:
            config.support_text_ps = 'که مرستې ته اړتیا لرئ، له موږ سره اړیکه ونیسئ.'
            config_changed = True
        if config_changed:
            config.save()

        for i, (n, name_en, name_ps, g) in enumerate(DEFAULTS):
            p, _ = Package.objects.get_or_create(
                data_gb=g,
                defaults=dict(name=n, name_en=name_en, name_ps=name_ps, sort_order=i),
            )
            missing = []
            if not p.name_en:
                p.name_en = name_en
                missing.append('name_en')
            if not p.name_ps:
                p.name_ps = name_ps
                missing.append('name_ps')
            if missing:
                p.save(update_fields=missing)

            if o['demo']:
                isp, _ = ISP.objects.get_or_create(name='Demo ISP')
                u = 50000 + g * 100
                demo_price = max(g * 40, 45)
                for k in range(8):
                    if not Card.objects.filter(username=str(u + k)).exists():
                        c = Card(
                            package=p,
                            username=str(u + k),
                            serial_number=str(70200 + g * 10 + k),
                            isp=isp,
                            price_afn=demo_price,
                            cost_afn=0,
                        )
                        c.password = str(70000 + k * 13 + g)
                        c.save()
        self.stdout.write('بسته‌ها آماده است.')