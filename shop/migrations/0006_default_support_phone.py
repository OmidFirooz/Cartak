from django.db import migrations, models


def set_default_support_phone(apps, schema_editor):
    SiteConfig = apps.get_model('shop', 'SiteConfig')
    SiteConfig.objects.using(schema_editor.connection.alias).filter(whatsapp='').update(whatsapp='0793708179')


class Migration(migrations.Migration):
    dependencies = [('shop', '0005_cartak_branding')]

    operations = [
        migrations.AlterField(
            model_name='siteconfig',
            name='whatsapp',
            field=models.CharField(blank=True, default='0793708179', help_text='مثلاً 0791234567', max_length=20, verbose_name='شمارهٔ واتساپ پشتیبانی'),
        ),
        migrations.RunPython(set_default_support_phone, migrations.RunPython.noop),
    ]
