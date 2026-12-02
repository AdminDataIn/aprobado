from urllib.parse import urlsplit

from django.urls import Resolver404, resolve
from django.utils.http import url_has_allowed_host_and_scheme


def destino_local_admitido(request, url):
    if not url or not url.startswith('/') or url.startswith('//') or not url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return False
    try:
        resolve(urlsplit(url).path, urlconf='aprobado_web.urls_contractors')
    except (Resolver404, ValueError):
        return False
    return True
