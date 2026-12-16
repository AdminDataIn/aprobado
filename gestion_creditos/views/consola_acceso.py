from functools import wraps
from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from .indicadores_v1 import puede_consultar

BASE = settings.STATIC_URL.rstrip('/') + '/consola_v2/r13/'
API = '/gestion/api/v1/indicadores/'

def operaciones_habilitadas():
    return settings.ADMIN_CONSOLA_V2 and settings.ADMIN_CONSOLA_V2_OPERACIONES


def private(fn):
    @never_cache
    @require_GET
    @wraps(fn)
    def checked(request, *args, **kwargs):
        if not settings.ADMIN_CONSOLA_V2:
            raise Http404
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), '/admin/login/')
        if not puede_consultar(request.user):
            raise PermissionDenied
        return fn(request, *args, **kwargs)
    return checked
