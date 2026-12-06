from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('shop', '0004_isp_registry_and_accounts')]

    operations = [
        migrations.AlterField(
            model_name='siteconfig',
            name='shop_name',
            field=models.CharField(default='کارتک', max_length=60, verbose_name='نام فروشگاه'),
        ),
    ]
