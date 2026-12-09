import secrets
from decimal import Decimal

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import models
from django.utils import timezone

_fernet = None


def fernet():
    global _fernet
    if _fernet is None:
        _fernet = Fernet(settings.FIELD_KEY.encode())
    return _fernet


class SiteConfig(models.Model):
    """تنظیمات سایت (فقط یک ردیف)."""
    shop_name = models.CharField('نام فروشگاه', max_length=60, default='کارتک')
    shop_name_en = models.CharField(max_length=60, blank=True)
    shop_name_ps = models.CharField(max_length=60, blank=True)
    whatsapp = models.CharField('شمارهٔ واتساپ پشتیبانی', max_length=20, blank=True, default='0793708179', help_text='مثلاً 0791234567')
    support_text = models.CharField('پیام پشتیبانی', max_length=200, blank=True, default='برای هر مشکل با ما تماس بگیرید.')
    support_text_en = models.CharField(max_length=200, blank=True)
    support_text_ps = models.CharField(max_length=200, blank=True)
    notice = models.CharField('اطلاعیه روی صفحهٔ اول', max_length=200, blank=True)
    notice_en = models.CharField(max_length=200, blank=True)
    notice_ps = models.CharField(max_length=200, blank=True)
    low_stock = models.PositiveIntegerField('هشدار کمبود موجودی (عدد)', default=10)
    fmfb_min_afn = models.PositiveIntegerField('FMFB minimum order (AFN)', default=100)
    offer_momo = models.BooleanField('Offer manual ATOMA Pay orders', default=False)
    gateway_fee_percent = models.DecimalField('کارمزد درگاه (٪)', max_digits=5, decimal_places=2, default=0,
                                              help_text='برای محاسبهٔ سود خالص. از حساب‌پی بپرسید.')

    class Meta:
        verbose_name = 'تنظیمات'
        verbose_name_plural = 'تنظیمات'

    def __str__(self):
        return 'تنظیمات'

    def save(self, *a, **k):
        self.pk = 1
        super().save(*a, **k)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Package(models.Model):
    name = models.CharField('نام', max_length=60)
    name_en = models.CharField(max_length=60, blank=True)
    name_ps = models.CharField(max_length=60, blank=True)
    data_gb = models.DecimalField('حجم (گیگابایت)', max_digits=6, decimal_places=1)
    is_active = models.BooleanField('فعال', default=True)
    sort_order = models.PositiveSmallIntegerField('ترتیب', default=0)

    class Meta:
        ordering = ['sort_order', 'data_gb']
        verbose_name = 'بسته'
        verbose_name_plural = 'بسته‌ها'

    def __str__(self):
        return self.name

    def localized_name(self, language):
        if language == 'en' and self.name_en:
            return self.name_en
        if language == 'ps' and self.name_ps:
            return self.name_ps
        return self.name

    def available_count(self):
        return self.cards.filter(status=Card.AVAILABLE).count()


class ISP(models.Model):
    name = models.CharField('نام شرکت مخابراتی', max_length=80, unique=True)
    contact_name = models.CharField('نام مسئول ارتباط', max_length=100, blank=True)
    phone = models.CharField('شماره تماس', max_length=30, blank=True)
    notes = models.CharField('یادداشت', max_length=250, blank=True)
    is_active = models.BooleanField('فعال', default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'شرکت مخابراتی'
        verbose_name_plural = 'شرکت‌های مخابراتی'

    def __str__(self):
        return self.name


class Batch(models.Model):
    received_date = models.DateField(default=timezone.localdate)

    label = models.CharField('نام دسته', max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)
    note = models.CharField('یادداشت', max_length=200, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'دستهٔ کارت'
        verbose_name_plural = 'دسته‌های کارت'

    def __str__(self):
        return self.label


class Card(models.Model):
    AVAILABLE, RESERVED, SOLD, BAD = 'available', 'reserved', 'sold', 'bad'
    DISABLED = 'disabled'
    STATUS = [(AVAILABLE, 'موجود'), (RESERVED, 'رزرو'), (SOLD, 'فروخته'), (BAD, 'خراب'), (DISABLED, 'غیرفعال')]
    package = models.ForeignKey(Package, on_delete=models.PROTECT, related_name='cards', verbose_name='بسته')
    isp = models.ForeignKey(ISP, on_delete=models.PROTECT, related_name='cards', verbose_name='شرکت مخابراتی')
    price_afn = models.PositiveIntegerField('قیمت فروش کارت (افغانی)', default=0)
    cost_afn = models.PositiveIntegerField('قیمت خرید کارت (افغانی)', default=0)
    batch = models.ForeignKey(Batch, on_delete=models.SET_NULL, null=True, blank=True, related_name='cards', verbose_name='دسته')
    username = models.CharField('نام کاربری', max_length=40, unique=True)
    serial_number = models.CharField('شماره سریال', max_length=40, blank=True, default='', db_index=True)
    password_enc = models.TextField(editable=False, default='')
    status = models.CharField('وضعیت', max_length=10, choices=STATUS, default=AVAILABLE, db_index=True)
    order = models.ForeignKey('Order', on_delete=models.SET_NULL, null=True, blank=True, related_name='cards')
    created_at = models.DateTimeField(auto_now_add=True)
    sold_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'کارت'
        verbose_name_plural = 'کارت‌ها'
        indexes = [
            models.Index(fields=['package', 'status']),
            models.Index(fields=['isp', 'package', 'status'], name='shop_card_isp_pack_status'),
        ]

    def __str__(self):
        return self.username

    # رمز کارت رمزگذاری‌شده ذخیره می‌شود؛ با افشای فایل دیتابیس به‌تنهایی خوانده نمی‌شود.
    @property
    def password(self):
        try:
            return fernet().decrypt(self.password_enc.encode()).decode()
        except (InvalidToken, ValueError):
            return ''

    @password.setter
    def password(self, value):
        self.password_enc = fernet().encrypt(str(value).encode()).decode()

    @property
    def masked_password(self):
        return '•' * 5

    @property
    def editable_stock(self):
        return self.order_id is None and self.sold_at is None and self.status in (self.AVAILABLE, self.DISABLED)

    @property
    def support_serial(self):
        return f'CT-{self.pk:08d}' if self.pk else ''

    @staticmethod
    def id_from_serial(value):
        prefix, _, digits = value.strip().upper().partition('-')
        if prefix == 'CT' and digits.isdecimal() and len(digits) <= 19:
            return int(digits)
        return None


def new_code():
    return secrets.token_urlsafe(16)   # ~۲۲ نویسه؛ برای مرجع حساب‌پی (حداکثر ۵۰) و لینک خصوصی رسید


class Order(models.Model):
    PENDING, PAID, EXPIRED, FAILED, ATTENTION = 'pending', 'paid', 'expired', 'failed', 'attention'
    STATUS = [(PENDING, 'در انتظار پرداخت'), (PAID, 'پرداخت‌شده'), (EXPIRED, 'منقضی'),
              (FAILED, 'ناموفق'), (ATTENTION, 'نیاز به بررسی')]
    code = models.CharField(max_length=40, unique=True, default=new_code, editable=False)
    package = models.ForeignKey(Package, on_delete=models.PROTECT, related_name='orders', verbose_name='بسته')
    isp = models.ForeignKey(ISP, on_delete=models.PROTECT, related_name='orders', verbose_name='شرکت مخابراتی')
    phone = models.CharField('موبایل', max_length=12)
    price_afn = models.PositiveIntegerField('قیمت')           # قیمت لحظهٔ سفارش
    cost_afn = models.PositiveIntegerField('قیمت خرید')
    status = models.CharField('وضعیت', max_length=10, choices=STATUS, default=PENDING, db_index=True)
    session_id = models.CharField(max_length=64, blank=True)
    pay_url = models.TextField(blank=True)
    transaction_id = models.CharField(max_length=64, null=True, blank=True, unique=True)
    sender_account = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    expires_at = models.DateTimeField()
    paid_at = models.DateTimeField(null=True, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'سفارش'
        verbose_name_plural = 'سفارش‌ها'

    def __str__(self):
        return '#%s' % self.number

    @property
    def number(self):
        return 1000 + (self.pk or 0)

    @property
    def card(self):
        return self.cards.filter(status__in=[Card.SOLD, Card.RESERVED]).order_by('-id').first()

    @property
    def profit(self):
        return self.price_afn - self.cost_afn


class PaymentEvent(models.Model):
    """ثبت خامِ هر اعلان حساب‌پی (برای پیگیری و رفع اختلاف)."""
    received_at = models.DateTimeField(auto_now_add=True)
    order = models.ForeignKey(Order, on_delete=models.SET_NULL, null=True, blank=True, related_name='events')
    transaction_id = models.CharField(max_length=64, blank=True)
    raw = models.TextField()
    verified = models.BooleanField(default=False)
    outcome = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ['-received_at']


class ProviderPayment(models.Model):
    isp = models.ForeignKey(ISP, on_delete=models.PROTECT, related_name='payments', verbose_name='شرکت مخابراتی')
    date = models.DateField('تاریخ', default=timezone.localdate)
    amount_afn = models.PositiveIntegerField('مبلغ')
    method = models.CharField('روش', max_length=30, default='نقدی')
    note = models.CharField('یادداشت', max_length=200, blank=True)

    class Meta:
        ordering = ['-date', '-id']
        verbose_name = 'پرداخت به شرکت'
        verbose_name_plural = 'پرداخت‌ها به شرکت'
