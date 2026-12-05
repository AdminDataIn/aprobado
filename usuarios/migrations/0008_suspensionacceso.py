from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('usuarios','0007_perfilpagador_nivel_aprobacion_libranza'),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(name='SuspensionAcceso',fields=[
        ('usuario',models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,primary_key=True,serialize=False,to=settings.AUTH_USER_MODEL)),
        ('creada_en',models.DateTimeField(auto_now_add=True)),
    ])]
