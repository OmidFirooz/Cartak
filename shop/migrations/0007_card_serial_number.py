from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('shop', '0006_default_support_phone')]

    operations = [
        migrations.AddField(
            model_name='card',
            name='serial_number',
            field=models.CharField(blank=True, db_index=True, default='', max_length=40, verbose_name='شماره سریال'),
        ),
    ]