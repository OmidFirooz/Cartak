from django import forms
from django.contrib import admin
from django.contrib.auth.models import Group

from .models import Card, ISP, Order, Package, SiteConfig, Batch, ProviderPayment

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


class AdminCardForm(forms.ModelForm):
    password = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False),
                               help_text='Enter a password for a new card. Leave empty to keep the current password.')

    class Meta:
        model = Card
        exclude = ('password_enc',)

    def clean(self):
        data = super().clean()
        if not self.instance.pk and not data.get('password'):
            raise forms.ValidationError('A new card needs a password.')
        return data

    def save(self, commit=True):
        card = super().save(commit=False)
        if self.cleaned_data.get('password'):
            card.password = self.cleaned_data['password']
        if commit:
            card.save()
        return card


@admin.register(Card)
class CardAdmin(admin.ModelAdmin):
    form = AdminCardForm

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and (obj is None or obj.editable_stock)

    def has_delete_permission(self, request, obj=None):
        return obj is not None and obj.editable_stock and super().has_delete_permission(request, obj)

    list_display = ('username', 'support_serial', 'isp', 'package', 'price_afn', 'cost_afn', 'status', 'batch', 'sold_at')
    list_filter = ('status', 'isp', 'package', 'batch')
    search_fields = ('username', 'serial_number', 'isp__name')
    exclude = ('password_enc',)
    readonly_fields = ('support_serial', 'serial_number', 'password_display', 'order', 'sold_at', 'status')

    def get_search_results(self, request, queryset, search_term):
        matches, duplicates = super().get_search_results(request, queryset, search_term)
        card_id = Card.id_from_serial(search_term)
        if card_id is not None:
            matches |= queryset.filter(pk=card_id)
        return matches, duplicates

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
@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ('label', 'received_date', 'note')
    search_fields = ('label', 'note')
    date_hierarchy = 'received_date'

    def has_delete_permission(self, request, obj=None):
        return obj is not None and not obj.cards.exists() and super().has_delete_permission(request, obj)


@admin.register(ProviderPayment)
class ProviderPaymentAdmin(admin.ModelAdmin):
    list_display = ('isp', 'amount_afn', 'date', 'method', 'note')
    list_filter = ('isp', 'method')
