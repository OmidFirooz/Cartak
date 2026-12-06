from django.db import migrations, models
import django.db.models.deletion


def attach_legacy_records(apps, schema_editor):
    ISP = apps.get_model('shop', 'ISP')
    Card = apps.get_model('shop', 'Card')
    Order = apps.get_model('shop', 'Order')
    ProviderPayment = apps.get_model('shop', 'ProviderPayment')
    database = schema_editor.connection.alias
    names = set(Card.objects.using(database).values_list('isp', flat=True).distinct())
    names.update(Order.objects.using(database).values_list('isp', flat=True).distinct())
    names.add('Other / Unknown')
    ids = {}
    for raw_name in names:
        name = (raw_name or '').strip()[:80] or 'Other / Unknown'
        provider, _ = ISP.objects.using(database).get_or_create(
            name=name, defaults={'is_active': name != 'Other / Unknown'})
        ids[raw_name] = provider.pk
    for old_name, provider_id in ids.items():
        Card.objects.using(database).filter(isp=old_name).update(isp_fk_id=provider_id)
        Order.objects.using(database).filter(isp=old_name).update(isp_fk_id=provider_id)
    fallback_id = ISP.objects.using(database).get(name='Other / Unknown').pk
    ProviderPayment.objects.using(database).all().update(isp_fk_id=fallback_id)


class Migration(migrations.Migration):
    dependencies = [('shop', '0003_card_level_isp_and_prices')]

    operations = [
        migrations.CreateModel(
            name='ISP',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=80, unique=True, verbose_name='نام شرکت مخابراتی')),
                ('contact_name', models.CharField(blank=True, max_length=100, verbose_name='نام مسئول ارتباط')),
                ('phone', models.CharField(blank=True, max_length=30, verbose_name='شماره تماس')),
                ('notes', models.CharField(blank=True, max_length=250, verbose_name='یادداشت')),
                ('is_active', models.BooleanField(default=True, verbose_name='فعال')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={'verbose_name': 'شرکت مخابراتی', 'verbose_name_plural': 'شرکت‌های مخابراتی', 'ordering': ['name']},
        ),
        migrations.AddField(
            model_name='card', name='isp_fk',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to='shop.isp'),
        ),
        migrations.AddField(
            model_name='order', name='isp_fk',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to='shop.isp'),
        ),
        migrations.AddField(
            model_name='providerpayment', name='isp_fk',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to='shop.isp'),
        ),
        migrations.RunPython(attach_legacy_records, migrations.RunPython.noop),
        migrations.RemoveIndex(model_name='card', name='shop_card_isp_pack_status'),
        migrations.RemoveField(model_name='card', name='isp'),
        migrations.RemoveField(model_name='order', name='isp'),
        migrations.RenameField(model_name='card', old_name='isp_fk', new_name='isp'),
        migrations.RenameField(model_name='order', old_name='isp_fk', new_name='isp'),
        migrations.RenameField(model_name='providerpayment', old_name='isp_fk', new_name='isp'),
        migrations.AlterField(
            model_name='card', name='isp',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='cards', to='shop.isp', verbose_name='شرکت مخابراتی'),
        ),
        migrations.AlterField(
            model_name='order', name='isp',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='orders', to='shop.isp', verbose_name='شرکت مخابراتی'),
        ),
        migrations.AlterField(
            model_name='providerpayment', name='isp',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='payments', to='shop.isp', verbose_name='شرکت مخابراتی'),
        ),
        migrations.AddIndex(
            model_name='card', index=models.Index(fields=['isp', 'package', 'status'], name='shop_card_isp_pack_status'),
        ),
    ]
