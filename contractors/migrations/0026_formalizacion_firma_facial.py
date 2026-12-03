from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('contractors', '0025_recibo_aviso_estado_prestador')]

    operations = [
        migrations.AddField(
            model_name='formalizacioncreditoprestador', name='firma_facial',
            field=models.JSONField(blank=True, default=dict, db_default={}, editable=False),
        ),
    ]
