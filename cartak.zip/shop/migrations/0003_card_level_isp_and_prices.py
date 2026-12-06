from django.db import migrations, models


def copy_legacy_prices(apps, schema_editor):
    Card = apps.get_model('shop', 'Card')
    Package = apps.get_model('shop', 'Package')
    database = schema_editor.connection.alias
    for package in Package.objects.using(database).only('pk', 'price_afn', 'cost_afn').iterator():
        Card.objects.using(database).filter(package_id=package.pk).update(
            price_afn=package.price_afn,
            cost_afn=package.cost_afn,
        )


class Migration(migrations.Migration):
    dependencies = [('shop', '0002_package_translated_names')]

    operations = [
        migrations.AddField('card', 'isp', models.CharField(db_index=True, default='Other / Unknown', max_length=80, verbose_name='شرکت مخابراتی')),
        migrations.AddField('card', 'price_afn', models.PositiveIntegerField(default=0, verbose_name='قیمت فروش کارت (افغانی)')),
        migrations.AddField('card', 'cost_afn', models.PositiveIntegerField(default=0, verbose_name='قیمت خرید کارت (افغانی)')),
        migrations.AddField('order', 'isp', models.CharField(default='Other / Unknown', max_length=80, verbose_name='شرکت مخابراتی')),
        migrations.RunPython(copy_legacy_prices, migrations.RunPython.noop),
        migrations.AddIndex('card', models.Index(fields=['isp', 'package', 'status'], name='shop_card_isp_pack_status')),
        migrations.RemoveField('package', 'price_afn'),
        migrations.RemoveField('package', 'cost_afn'),
    ]
