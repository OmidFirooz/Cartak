from django.contrib import admin
from django.contrib.auth.models import Group

from .models import Card, ISP, Order, Package, SiteConfig

admin.site.site_header = 'Cartak administration'
admin.site.site_title = 'Cartak'
admin.site.index_title = 'Inventory and sales'
admin.site.unregister(Group)


@admin.register(SiteConfig)
class SiteConfigAdmin(admin.ModelAdmin):
    list_display = ('shop_name', 'whatsapp', 'low_stock', 'gateway_fee_percent')

    def has_add_permission(self, request):
        return not SiteConfig.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Package)
class PackageAdmin(admin.ModelAdmin):
    list_display = ('name', 'name_en', 'name_ps', 'data_gb', 'is_active', 'sort_order')
    search_fields = ('name', 'name_en', 'name_ps')
    list_editable = ('is_active', 'sort_order')


@admin.register(Card)
class CardAdmin(admin.ModelAdmin):
    list_display = ('username', 'serial_number', 'isp', 'package', 'price_afn', 'cost_afn', 'status', 'batch', 'sold_at')
    list_filter = ('status', 'isp', 'package', 'batch')
    search_fields = ('username', 'serial_number', 'isp__name')
    exclude = ('password_enc',)
    readonly_fields = ('password_display', 'order', 'sold_at')
    list_editable = ('isp', 'price_afn', 'cost_afn')

    @admin.display(description='Card password (staff only)')
    def password_display(self, obj):
        return obj.password or '(not available; check FIELD_KEY)'


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('code', 'package', 'isp', 'phone', 'price_afn', 'status', 'created_at')
    list_filter = ('status', 'isp', 'package')
    search_fields = ('phone', 'transaction_id', 'code')
    readonly_fields = [f.name for f in Order._meta.fields]

    def has_add_permission(self, request):
        return False


admin.site.register(ISP)