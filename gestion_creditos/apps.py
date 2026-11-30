from django.apps import AppConfig


class GestionCreditosConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'gestion_creditos'

    def ready(self):
        from . import checks  # noqa: F401
        from .services import breb_contencion  # noqa: F401 (connection protocol)
