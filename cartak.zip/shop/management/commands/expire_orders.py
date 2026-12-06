from django.core.management.base import BaseCommand

from shop import services


class Command(BaseCommand):
    help = 'سفارش‌های پرداخت‌نشدهٔ منقضی را می‌بندد و کارت رزروشده را آزاد می‌کند (با cron هر ۵ دقیقه).'

    def handle(self, *a, **o):
        self.stdout.write('منقضی‌شده: %d' % services.expire_stale_orders())
