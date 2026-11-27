from django.contrib import admin

from .models import Batch, Card, Order, Package, PaymentEvent, ProviderPayment, SiteConfig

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
    search_fields = ('username',)
    exclude = ('password_enc',)
    readonly_fields = ('order', 'sold_at')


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
admin.site.register(ProviderPayment)
admin.site.register(SiteConfig)
