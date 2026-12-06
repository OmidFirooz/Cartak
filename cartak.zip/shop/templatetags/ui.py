from django import template
from django.utils import timezone
from .fa import jdate, jtime, money as fa_money, gb as fa_gb, fa as fa_digits

register = template.Library()

_TEXT = {
    'en': {
        'کارت انترنت · تحویل فوری': 'Internet cards · instant delivery',
        'تغییر حالت شب/روز': 'Toggle dark mode',
        'کارت انترنت، همین حالا': 'Internet access, right away',
        'بسته را انتخاب کنید، با حساب‌پی پرداخت کنید؛ نام کاربری و رمز کارت فوراً روی همین صفحه می‌آید.': 'Choose a package and pay with HesabPay. Your card username and password will appear here as soon as payment is confirmed.',
        'انتخاب بسته': 'Choose a package', 'پرداخت حساب‌پی': 'Pay with HesabPay', 'دریافت کارت': 'Get your card',
        'بسته را انتخاب کنید': 'Choose a package', 'گیگ': 'GB', 'افغانی': 'AFN',
        'فیلتر بسته': 'Filter by package', 'همه بسته‌ها': 'All packages',
        'فیلتر شرکت مخابراتی': 'Filter by ISP', 'همه شرکت‌ها': 'All ISPs',
        'تعداد موجود:': 'In stock:',
        'شرکت مخابراتی': 'ISP / provider',
        'تمام شد': 'Sold out', 'فقط': 'Only', 'عدد مانده': 'left', 'موجود': 'Available',
        'فعلاً بسته‌ای برای فروش نیست.': 'No packages are available right now.',
        'شمارهٔ موبایل شما (برای پیگیری)': 'Your mobile number (for order updates)',
        'پرداخت با حساب‌پی': 'Pay with HesabPay',
        'پرداخت روی صفحهٔ امن حساب‌پی انجام می‌شود؛ ما اطلاعات حساب شما را نمی‌بینیم.': 'Payment takes place on HesabPay’s secure page. We never see your account details.',
        'واتساپ پشتیبانی:': 'WhatsApp support:',
        'پرداخت تأیید شد': 'Payment confirmed',
        'کارت شما آماده است. این صفحه را ذخیره کنید یا اطلاعات را جایی بنویسید.': 'Your card is ready. Save this page or write down the details.',
        'نام کاربری': 'Username', 'رمز': 'Password', 'کپی': 'Copy', 'کپی شد ✓': 'Copied ✓',
        'بسته': 'Package', 'مبلغ': 'Amount', 'تاریخ': 'Date', 'شمارهٔ سفارش': 'Order number',
        'با نام کاربری و رمز بالا، در شبکهٔ وای‌فای شرکت وارد شوید. اگر کارت کار نکرد به ما خبر بدهید تا کارت دیگری بدهیم.': 'Sign in to the provider’s Wi-Fi with the username and password above. Contact us if the card does not work.',
        'مشکل دارم · واتساپ': 'I need help · WhatsApp', 'خرید کارت دیگر': 'Buy another card',
        'پرداخت انجام نشد. اگر پول از حساب شما کم شده، چند دقیقه صبر کنید؛ این صفحه خودکار به‌روز می‌شود.': 'Payment did not complete. If money was deducted, wait a few minutes; this page will update automatically.',
        'در انتظار تأیید پرداخت…': 'Waiting for payment confirmation…',
        'همین‌که حساب‌پی پرداخت را تأیید کند، کارت اینجا نشان داده می‌شود. این صفحه را نبندید.': 'Your card will appear here as soon as HesabPay confirms payment. Keep this page open.',
        'رفتن دوباره به صفحهٔ پرداخت': 'Return to payment', 'کارت شما تا': 'Your card is reserved for', 'ثانیهٔ دیگر برایتان رزرو است.': 'more seconds.',
        'مهلت پرداخت تمام شد. اگر پول کم شده، با پشتیبانی تماس بگیرید.': 'The payment window expired. Contact support if money was deducted.',
        'پرداخت شما دریافت شد': 'Payment received', 'کارت در حال بررسی است و به‌زودی تحویل می‌شود. شمارهٔ سفارش:': 'Your card is being checked and will be delivered soon. Order number:',
        'این سفارش بسته شده است': 'This order is closed', 'اگر پرداختی انجام داده‌اید و کارتی نگرفته‌اید، شمارهٔ سفارش': 'If you paid but did not receive a card, give support the order number', 'را به پشتیبانی بگویید.': '.',
        'خرید تازه': 'Start a new purchase',
        '⚠ صفحهٔ آزمایشی (HESAB_MODE=mock). این‌جا هیچ پولی جابه‌جا نمی‌شود.': '⚠ Test page (HESAB_MODE=mock). No money is transferred here.',
        'حساب‌پی (شبیه‌ساز)': 'HesabPay (simulation)', 'پرداخت موفق': 'Successful payment', 'پرداخت ناموفق': 'Failed payment',
        'فارسی': 'Dari', 'پښتو': 'Pashto', 'English': 'English',
        'شما دو سفارش در انتظار پرداخت دارید. ابتدا آن‌ها را کامل کنید یا چند دقیقه صبر کنید.': 'You already have two pending orders. Complete them or wait a few minutes before trying again.',
        'تعداد سفارش‌های در انتظار از این اتصال زیاد است. چند دقیقه بعد دوباره تلاش کنید.': 'There are too many pending orders from this connection. Please try again in a few minutes.',
        'درخواست‌های زیاد. چند دقیقه بعد دوباره تلاش کنید.': 'Too many requests. Please try again in a few minutes.',
        'شمارهٔ موبایل درست نیست. مثال: 0791234567': 'That mobile number is not valid. Example: 0791234567',
        'این بسته موجود نیست.': 'This package is unavailable.',
        'این سفارش دیگر قابل پرداخت نیست. سفارش تازه ثبت کنید.': 'This order can no longer be paid. Please start a new order.',
        'ارتباط با درگاه برقرار نشد.': 'Could not connect to the payment gateway.',
        'درگاه پرداخت درخواست را نپذیرفت (%s).': 'The payment gateway rejected the request (%s).',
        'پاسخ درگاه نامعتبر بود.': 'The payment gateway returned an invalid response.',
    },
    'ps': {
        'کارت انترنت · تحویل فوری': 'د انټرنېټ کارتونه · سمدستي سپارل',
        'تغییر حالت شب/روز': 'د شپې/ورځې بڼه بدله کړئ',
        'کارت انترنت، همین حالا': 'همدا اوس انټرنېټ کارت واخلئ',
        'بسته را انتخاب کنید، با حساب‌پی پرداخت کنید؛ نام کاربری و رمز کارت فوراً روی همین صفحه می‌آید.': 'بسته وټاکئ او د حساب‌پې له لارې پیسې ورکړئ؛ د کارت کارن‌نوم او پټنوم به دلته ښکاره شي.',
        'انتخاب بسته': 'بسته وټاکئ', 'پرداخت حساب‌پی': 'د حساب‌پې تادیه', 'دریافت کارت': 'کارت ترلاسه کړئ',
        'بسته را انتخاب کنید': 'بسته وټاکئ', 'گیگ': 'GB', 'افغانی': 'افغانۍ',
        'فیلتر بسته': 'د بستې له مخې فلټر', 'همه بسته‌ها': 'ټولې بستې',
        'فیلتر شرکت مخابراتی': 'د مخابراتي شرکت له مخې فلټر', 'همه شرکت‌ها': 'ټول شرکتونه',
        'تعداد موجود:': 'شته:',
        'شرکت مخابراتی': 'مخابراتي شرکت',
        'تمام شد': 'خلاص شو', 'فقط': 'یوازې', 'عدد مانده': 'پاتې دي', 'موجود': 'شته',
        'فعلاً بسته‌ای برای فروش نیست.': 'اوس مهال د پلور لپاره بسته نشته.',
        'شمارهٔ موبایل شما (برای پیگیری)': 'ستاسو د موبایل شمېره (د تعقیب لپاره)',
        'پرداخت با حساب‌پی': 'د حساب‌پې له لارې پیسې ورکړئ',
        'پرداخت روی صفحهٔ امن حساب‌پی انجام می‌شود؛ ما اطلاعات حساب شما را نمی‌بینیم.': 'تادیه د حساب‌پې په خوندي پاڼه کې کېږي؛ موږ ستاسو د حساب معلومات نه وینو.',
        'واتساپ پشتیبانی:': 'د واټس‌اپ ملاتړ:',
        'پرداخت تأیید شد': 'تادیه تایید شوه',
        'کارت شما آماده است. این صفحه را ذخیره کنید یا اطلاعات را جایی بنویسید.': 'ستاسو کارت چمتو دی. دا پاڼه وساتئ یا معلومات ولیکئ.',
        'نام کاربری': 'کارن‌نوم', 'رمز': 'پټنوم', 'کپی': 'کاپي', 'کپی شد ✓': 'کاپي شو ✓',
        'بسته': 'بسته', 'مبلغ': 'اندازه', 'تاریخ': 'نېټه', 'شمارهٔ سفارش': 'د فرمایش شمېره',
        'با نام کاربری و رمز بالا، در شبکهٔ وای‌فای شرکت وارد شوید. اگر کارت کار نکرد به ما خبر بدهید تا کارت دیگری بدهیم.': 'د پورته کارن‌نوم او پټنوم په وسیله د شرکت وای‌فای ته ننوځئ. که کارت کار نه کوي، له موږ سره اړیکه ونیسئ.',
        'مشکل دارم · واتساپ': 'مرستې ته اړتیا لرم · واټس‌اپ', 'خرید کارت دیگر': 'بل کارت واخلئ',
        'پرداخت انجام نشد. اگر پول از حساب شما کم شده، چند دقیقه صبر کنید؛ این صفحه خودکار به‌روز می‌شود.': 'تادیه بشپړه نه شوه. که پیسې کمې شوې وي، څو دقیقې انتظار وکړئ؛ دا پاڼه به تازه شي.',
        'در انتظار تأیید پرداخت…': 'د تادیې تایید ته انتظار…',
        'همین‌که حساب‌پی پرداخت را تأیید کند، کارت اینجا نشان داده می‌شود. این صفحه را نبندید.': 'کله چې حساب‌پې تادیه تایید کړي، کارت به دلته ښکاره شي. دا پاڼه مه بندوئ.',
        'رفتن دوباره به صفحهٔ پرداخت': 'بېرته د تادیې پاڼې ته لاړ شئ', 'کارت شما تا': 'ستاسو کارت د', 'ثانیهٔ دیگر برایتان رزرو است.': 'ثانیو لپاره ساتل شوی دی.',
        'مهلت پرداخت تمام شد. اگر پول کم شده، با پشتیبانی تماس بگیرید.': 'د تادیې وخت پای ته ورسېد. که پیسې کمې شوې وي، له ملاتړ سره اړیکه ونیسئ.',
        'پرداخت شما دریافت شد': 'ستاسو تادیه ترلاسه شوه', 'کارت در حال بررسی است و به‌زودی تحویل می‌شود. شمارهٔ سفارش:': 'کارت مو تر کتنې لاندې دی او ژر به درکړل شي. د فرمایش شمېره:',
        'این سفارش بسته شده است': 'دا فرمایش تړل شوی', 'اگر پرداختی انجام داده‌اید و کارتی نگرفته‌اید، شمارهٔ سفارش': 'که پیسې مو ورکړې وي خو کارت مو نه وي ترلاسه کړی، د فرمایش شمېره', 'را به پشتیبانی بگویید.': 'له ملاتړ سره شریکه کړئ.',
        'خرید تازه': 'نوی پېرود',
        '⚠ صفحهٔ آزمایشی (HESAB_MODE=mock). این‌جا هیچ پولی جابه‌جا نمی‌شود.': '⚠ د ازموینې پاڼه (HESAB_MODE=mock). دلته پیسې نه لېږدول کېږي.',
        'حساب‌پی (شبیه‌ساز)': 'حساب‌پې (ازموینه)', 'پرداخت موفق': 'بریالۍ تادیه', 'پرداخت ناموفق': 'ناکامه تادیه',
        'فارسی': 'دري', 'پښتو': 'پښتو', 'English': 'English',
        'شما دو سفارش در انتظار پرداخت دارید. ابتدا آن‌ها را کامل کنید یا چند دقیقه صبر کنید.': 'تاسو لا دمخه دوه ناتادیه فرمایشونه لرئ. لومړی یې بشپړ کړئ یا څو دقیقې انتظار وکړئ.',
        'تعداد سفارش‌های در انتظار از این اتصال زیاد است. چند دقیقه بعد دوباره تلاش کنید.': 'له دې اړیکې څخه ډېر ناتادیه فرمایشونه دي. څو دقیقې وروسته بیا هڅه وکړئ.',
        'درخواست‌های زیاد. چند دقیقه بعد دوباره تلاش کنید.': 'ډېرې غوښتنې شوې دي. څو دقیقې وروسته بیا هڅه وکړئ.',
        'شمارهٔ موبایل درست نیست. مثال: 0791234567': 'د موبایل شمېره سمه نه ده. بېلګه: 0791234567',
        'این بسته موجود نیست.': 'دا بسته شتون نه لري.',
        'این سفارش دیگر قابل پرداخت نیست. سفارش تازه ثبت کنید.': 'د دې فرمایش تادیه نور ممکنه نه ده. نوی فرمایش وکړئ.',
        'ارتباط با درگاه برقرار نشد.': 'د تادیې دروازې سره اړیکه ونه نیول شوه.',
        'درگاه پرداخت درخواست را نپذیرفت (%s).': 'د تادیې دروازې غوښتنه ونه منله (%s).',
        'پاسخ درگاه نامعتبر بود.': 'د تادیې دروازې ناسم ځواب ورکړ.',
    },
}


@register.filter
def t(value, language='fa'):
    text = str(value)
    if language != 'fa' and text.startswith('موجودی «') and 'تمام شد.' in text:
        package = text.split('«', 1)[1].split('»', 1)[0]
        if language == 'en':
            return 'Package %s is out of stock. Choose another package or check back later.' % package
        return 'د %s بسته خلاصه ده. بله بسته وټاکئ یا وروسته بیا راشئ.' % package
    return _TEXT.get(language, {}).get(text, value)


@register.filter
def package_name(package, language='fa'):
    return package.localized_name(language)


@register.filter
def money_lang(value, language='fa'):
    result = fa_money(value)
    if language == 'en':
        return str(result).translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٬', '0123456789,'))
    return result


@register.filter
def number_lang(value, language='fa'):
    result = fa_digits(value)
    if language == 'en':
        return str(result).translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹', '0123456789'))
    return result


@register.filter
def size_lang(value, language='fa'):
    result = fa_gb(value)
    if language == 'en':
        return str(result).translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹', '0123456789'))
    return result


@register.filter
def date_lang(value, language='fa'):
    if not value:
        return ''
    if language == 'en':
        if hasattr(value, 'hour'):
            value = timezone.localtime(value)
            return value.strftime('%Y-%m-%d %H:%M')
        return value.strftime('%Y-%m-%d')
    return (jdate(value) + ' ' + jtime(value)).strip()
