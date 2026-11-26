from django.core.management.base import BaseCommand

from shop.models import Card, Package, SiteConfig

DEFAULTS = [  # نام، گیگ، قیمت فروش، قیمت خرید از شرکت
    ('۱ گیگابایت', 1, 40, 35), ('۲ گیگابایت', 2, 70, 60), ('۳ گیگابایت', 3, 100, 80),
    ('۵ گیگابایت', 5, 150, 120), ('۱۰ گیگابایت', 10, 240, 200),
]


class Command(BaseCommand):
    help = 'بسته‌های پیش‌فرض را می‌سازد (اگر نباشند). با --demo کارت‌های آزمایشی هم اضافه می‌کند.'

    def add_arguments(self, p):
        p.add_argument('--demo', action='store_true')

    def handle(self, *a, **o):
        SiteConfig.get()
        for i, (n, g, price, cost) in enumerate(DEFAULTS):
            p, made = Package.objects.get_or_create(data_gb=g, defaults=dict(name=n, price_afn=price, cost_afn=cost, sort_order=i))
            if o['demo']:
                u = 50000 + g * 100
                for k in range(8):
                    if not Card.objects.filter(username=str(u + k)).exists():
                        c = Card(package=p, username=str(u + k)); c.password = str(70000 + k * 13 + g); c.save()
        self.stdout.write('بسته‌ها آماده است.')
