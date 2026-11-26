from datetime import date, datetime

from django import template
from django.utils import timezone

register = template.Library()
_TO_FA = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')
MONTHS = ['حمل', 'ثور', 'جوزا', 'سرطان', 'اسد', 'سنبله', 'میزان', 'عقرب', 'قوس', 'جدی', 'دلو', 'حوت']


@register.filter
def fa(v):
    return str(v).translate(_TO_FA)


@register.filter
def money(v):
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        return ''
    return '{:,}'.format(n).replace(',', '٬').translate(_TO_FA)


@register.filter
def gb(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return ''
    return (str(int(f)) if f == int(f) else str(f)).translate(_TO_FA)


def to_jalali(gy, gm, gd):
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = 355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400 + gd + g_d_m[gm - 1]
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm, jd = 1 + days // 31, 1 + days % 31
    else:
        jm, jd = 7 + (days - 186) // 30, 1 + (days - 186) % 30
    return jy, jm, jd


@register.filter
def jdate(v):
    if not v:
        return ''
    if isinstance(v, datetime):
        v = timezone.localtime(v)
    jy, jm, jd = to_jalali(v.year, v.month, v.day)
    return ('%d %s %d' % (jd, MONTHS[jm - 1], jy)).translate(_TO_FA)


@register.filter
def jtime(v):
    if not v:
        return ''
    return timezone.localtime(v).strftime('%H:%M').translate(_TO_FA)
