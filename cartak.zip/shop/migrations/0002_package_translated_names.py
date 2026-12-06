from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('shop', '0001_initial')]
    operations = [
        migrations.AddField(
            model_name='package',
            name='name_en',
            field=models.CharField(blank=True, max_length=60),
        ),
        migrations.AddField(
            model_name='package',
            name='name_ps',
            field=models.CharField(blank=True, max_length=60),
        ),
        migrations.AddField(
            model_name='siteconfig',
            name='shop_name_en',
            field=models.CharField(blank=True, max_length=60),
        ),
        migrations.AddField(
            model_name='siteconfig',
            name='shop_name_ps',
            field=models.CharField(blank=True, max_length=60),
        ),
        migrations.AddField(
            model_name='siteconfig',
            name='support_text_en',
            field=models.CharField(blank=True, max_length=200),
        ),
        migrations.AddField(
            model_name='siteconfig',
            name='support_text_ps',
            field=models.CharField(blank=True, max_length=200),
        ),
        migrations.AddField(
            model_name='siteconfig',
            name='notice_en',
            field=models.CharField(blank=True, max_length=200),
        ),
        migrations.AddField(
            model_name='siteconfig',
            name='notice_ps',
            field=models.CharField(blank=True, max_length=200),
        ),
    ]
