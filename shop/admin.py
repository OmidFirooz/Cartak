from django.contrib import admin

from .models import Batch, Card, ISP, Order, Package, PaymentEvent, ProviderPayment, SiteConfig

admin.site.site_header = 'CartYar administration'


@admin.register(Package)
class PackageAdmin(admin.ModelAdmin):
    list_display = ('name', 'name_en', 'name_ps', 'data_gb', 'is_active', 'sort_order')
    search_fields = ('name', 'name_en', 'name_ps')
    list_editable = ('is_active', 'sort_order')


@admin.register(Card)
class CardAdmin(admin.ModelAdmin):
    list_display = ('username', 'isp', 'package', 'price_afn', 'cost_afn', 'status', 'batch', 'sold_at')
    list_filter = ('status', 'isp', 'package', 'batch')
    search_fields = ('username', 'isp__name')
    exclude = ('password_enc',)
    readonly_fields = ('order', 'sold_at')
    list_editable = ('isp', 'price_afn', 'cost_afn')


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('code', 'package', 'isp', 'phone', 'price_afn', 'status', 'created_at')
    list_filter = ('status', 'isp', 'package')
    search_fields = ('phone', 'transaction_id')
    readonly_fields = [f.name for f in Order._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(PaymentEvent)
class PaymentEventAdmin(admin.ModelAdmin):
    list_display = ('received_at', 'transaction_id', 'verified', 'outcome', 'order')
    readonly_fields = [f.name for f in PaymentEvent._meta.fields]

    def has_add_permission(self, request):
        return False


admin.site.register(Batch)
admin.site.register(ISP)
@admin.register(ProviderPayment)
class ProviderPaymentAdmin(admin.ModelAdmin):
    list_display = ('date', 'isp', 'amount_afn', 'method', 'note')
    list_filter = ('isp', 'method', 'date')
admin.site.register(SiteConfig)
