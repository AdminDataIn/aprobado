"""
Cliente para integración con ZapSign API.
Maneja el envío de documentos para firma electrónica.
"""

import base64
import json
import re
import requests
import logging
from typing import Dict, Optional
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from gestion_creditos.models import Credito, Pagare

logger = logging.getLogger('zapsign')


class ZapSignAPIError(Exception):
    """Excepción base para errores de la API de ZapSign"""
    pass


def _to_bool(value, default=False):
    """
    Convierte valores de settings/.env a bool de forma robusta.
    Acepta bools reales, strings ("true"/"false"), 1/0, etc.
    """
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "t", "yes", "y", "si", "sí", "on"}:
            return True
        if normalized in {"0", "false", "f", "no", "n", "off"}:
            return False
    return default


class ZapSignClient:
    """Cliente para interactuar con la API de ZapSign"""

    def __init__(self):
        self.api_token = settings.ZAPSIGN_API_TOKEN
        self.base_url = "https://api.zapsign.com.br/api/v1"
        self.environment = getattr(settings, 'ZAPSIGN_ENVIRONMENT', 'sandbox')

        if self.environment == 'sandbox':
            self.base_url = "https://sandbox.api.zapsign.com.br/api/v1"

        if not self.api_token:
            raise ZapSignAPIError("ZAPSIGN_API_TOKEN no está configurado en settings")

    def _get_headers(self) -> Dict[str, str]:
        """Retorna los headers necesarios para las peticiones a la API"""
        return {
            'Authorization': f'Bearer {self.api_token}',
            'Content-Type': 'application/json'
        }

    def crear_documento(
        self,
        nombre: str,
        url_pdf: str,
        email_firmante: str,
        nombre_firmante: str,
        brand_name: str = "Aprobado",
        external_id: Optional[str] = None,
        require_identity_validation: Optional[bool] = None,
        require_document_validation: bool = False,
        prestadores_facial_ref: Optional[str] = None,
        pdf_ensayo_sandbox: Optional[bytes] = None,
    ) -> Dict:
        """
        Crea un documento en ZapSign para firma.

        Args:
            nombre: Nombre del documento (ej: "Pagaré CR-2026-00123")
            url_pdf: URL pública del PDF a firmar
            email_firmante: Email del cliente que va a firmar
            nombre_firmante: Nombre completo del firmante
            brand_name: Nombre de la marca/empresa

        Returns:
            Dict con la respuesta de ZapSign:
            {
                "token": "d7fa9b7f-...",
                "signers": [{
                    "sign_url": "https://app.zapsign.com.br/verificar/..."
                }]
            }

        Raises:
            ZapSignAPIError: Si la API retorna un error
        """
        endpoint = f"{self.base_url}/docs/"

        # Importante: si la variable existe pero viene vacía/None,
        # forzamos el modo seguro por defecto para evitar bloqueos en firma.
        auth_mode = (getattr(settings, 'ZAPSIGN_AUTH_MODE', None) or 'assinaturaTela').strip()
        send_automatic_email = _to_bool(
            getattr(settings, 'ZAPSIGN_SEND_AUTOMATIC_EMAIL', True),
            default=True
        )

        # Validacion obligatoria de identidad por selfie:
        # - require_selfie_photo = true fuerza al firmante a tomarse la selfie.
        # - selfie_validation_type = identity-verification aplica la validacion
        #   de identidad soportada por ZapSign en el flujo del firmante.
        # Se puede ajustar por settings, pero por defecto queda activa.
        enable_selfie_validation = (
            _to_bool(
                getattr(settings, 'ZAPSIGN_ENABLE_SELFIE_VALIDATION', True),
                default=True,
            )
            if require_identity_validation is None
            else bool(require_identity_validation)
        )
        selfie_validation_type = getattr(
            settings,
            'ZAPSIGN_SELFIE_VALIDATION_TYPE',
            'identity-verification'
        )

        signer_payload = {
            "email": email_firmante,
            "name": nombre_firmante,
            "auth_mode": auth_mode,
            "send_automatic_email": send_automatic_email,
            "send_automatic_whatsapp": False,
        }
        if enable_selfie_validation:
            signer_payload["require_selfie_photo"] = True
        if require_document_validation:
            signer_payload["require_document_photo"] = True
            signer_payload["require_document_validation"] = True
        if enable_selfie_validation and selfie_validation_type:
            signer_payload["selfie_validation_type"] = selfie_validation_type

        payload = {
            "name": nombre,
            "url_pdf": url_pdf,
            "signers": [signer_payload],
            "brand_name": brand_name,
            "lang": "es"
        }
        if external_id:
            payload["external_id"] = str(external_id)[:255]

        facial = prestadores_facial_ref is not None or pdf_ensayo_sandbox is not None
        if facial:
            from contractors.services.firma_facial import METODO
            if (self.base_url != "https://sandbox.api.zapsign.com.br/api/v1" or self.environment != 'sandbox'
                    or url_pdf or not external_id or not enable_selfie_validation or not require_document_validation
                    or not isinstance(prestadores_facial_ref, str) or not re.fullmatch(r'[0-9a-f]{64}', prestadores_facial_ref)
                    or not isinstance(pdf_ensayo_sandbox, bytes) or len(pdf_ensayo_sandbox) > 1024 * 1024
                    or not pdf_ensayo_sandbox.startswith(b'%PDF-')):
                raise ZapSignAPIError('Parametros de firma facial Sandbox no admitidos')
            del payload['url_pdf']
            payload['base64_pdf'] = base64.b64encode(pdf_ensayo_sandbox).decode('ascii')
            payload['allow_refuse_signature'] = True
            payload['disable_signer_emails'] = True
            signer_payload.update(selfie_validation_type=METODO, lock_name=True, lock_email=True,
                                  external_id=prestadores_facial_ref, send_automatic_email=False)
            # Do not let the legacy document-validation option choose a different method.
            signer_payload.pop('require_document_validation', None)

        try:
            logger.info(f"Enviando documento a ZapSign: {nombre}")
            logger.info(
                "ZapSign signer config -> auth_mode=%s, selfie_validation=%s, send_automatic_email=%s",
                auth_mode,
                enable_selfie_validation,
                send_automatic_email
            )
            response = requests.post(
                endpoint,
                json=payload,
                headers=self._get_headers(),
                timeout=30,
                **({'allow_redirects': False} if facial else {}),
            )

            if facial and response.status_code not in (200, 201):
                raise ZapSignAPIError('Creacion facial no confirmada')
            response.raise_for_status()
            data = response.json()

            logger.info("Documento creado exitosamente en ZapSign")
            return data

        except requests.exceptions.HTTPError as e:
            error_msg = f"Error HTTP {e.response.status_code} al crear documento"
            logger.error("Error HTTP al crear documento en ZapSign: %s", e.response.status_code)
            raise ZapSignAPIError(error_msg)

        except requests.exceptions.RequestException:
            error_msg = "Error de conexion con ZapSign al crear documento"
            logger.error(error_msg)
            raise ZapSignAPIError(error_msg)

        except Exception as e:
            error_msg = "Respuesta facial no confirmada" if facial else f"Error inesperado: {str(e)}"
            logger.error(error_msg)
            raise ZapSignAPIError(error_msg)

    def consultar_historial_facial(self, doc_token):
        if (self.environment != 'sandbox' or self.base_url != 'https://sandbox.api.zapsign.com.br/api/v1'
                or not isinstance(doc_token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', doc_token)):
            raise ZapSignAPIError('Contexto del historial facial invalido')
        try:
            with requests.get(f'{self.base_url}/docs/signer-log/{doc_token}', params={'download_pdf': 'false'},
                              headers=self._get_headers(), timeout=10, allow_redirects=False,
                              stream=True) as respuesta:
                if respuesta.status_code != 200:
                    raise ZapSignAPIError('Historial facial no disponible')
                data = bytearray()
                for bloque in respuesta.iter_content(chunk_size=8192):
                    data.extend(bloque)
                    if len(data) > 262144:
                        raise ZapSignAPIError('Historial facial supera limite')
                filas = json.loads(data)
                if not isinstance(filas, list):
                    raise ZapSignAPIError('Historial facial no reconocido')
                return filas
        except (requests.RequestException, ValueError):
            raise ZapSignAPIError('Historial facial no disponible') from None

    def consultar_documento(self, doc_token: str) -> Dict:
        """
        Consulta el estado de un documento en ZapSign.

        Args:
            doc_token: Token del documento en ZapSign

        Returns:
            Dict con el estado del documento:
            {
                "token": "d7fa9b7f-...",
                "status": "pending" | "signed" | "refused",
                "signed_at": "2026-01-12T16:45:22Z",
                "signers": [...]
            }

        Raises:
            ZapSignAPIError: Si la API retorna un error
        """
        endpoint = f"{self.base_url}/docs/{doc_token}/"

        try:
            logger.info("Consultando estado de documento en ZapSign")

            response = requests.get(
                endpoint,
                headers=self._get_headers(),
                timeout=10,
                allow_redirects=False,
            )

            response.raise_for_status()
            if response.status_code != 200:
                raise ZapSignAPIError('Respuesta no exitosa al verificar documento')
            data = response.json()
            if not isinstance(data, dict):
                raise ZapSignAPIError('Respuesta invalida al verificar documento')

            logger.info("Verificacion de documento ZapSign recibida")
            return data

        except requests.exceptions.HTTPError as e:
            error_msg = f"Error HTTP {e.response.status_code} al consultar documento"
            logger.error("Error HTTP al consultar documento ZapSign: %s", e.response.status_code)
            raise ZapSignAPIError(error_msg)

        except requests.exceptions.RequestException:
            error_msg = "Error de conexion con ZapSign al consultar documento"
            logger.error(error_msg)
            raise ZapSignAPIError(error_msg)

    def descargar_pdf_firmado(self, doc_token: str) -> bytes:
        """
        Descarga el PDF firmado desde ZapSign.

        Args:
            doc_token: Token del documento en ZapSign

        Returns:
            bytes: Contenido del PDF firmado

        Raises:
            ZapSignAPIError: Si la API retorna un error
        """
        endpoint = f"{self.base_url}/docs/{doc_token}/download-signed/"

        try:
            logger.info("Descargando PDF firmado desde ZapSign")

            response = requests.get(
                endpoint,
                headers=self._get_headers(),
                timeout=30
            )

            response.raise_for_status()

            logger.info(f"PDF firmado descargado exitosamente ({len(response.content)} bytes)")
            return response.content

        except requests.exceptions.HTTPError as e:
            error_msg = f"Error HTTP {e.response.status_code} al descargar PDF firmado"
            logger.error("Error HTTP al descargar PDF firmado: %s", e.response.status_code)
            raise ZapSignAPIError(error_msg)

        except requests.exceptions.RequestException:
            error_msg = "Error de conexion con ZapSign al descargar PDF firmado"
            logger.error(error_msg)
            raise ZapSignAPIError(error_msg)


def _limpiar_email(email: Optional[str]) -> str:
    return (email or '').strip().lower()


def _obtener_datos_firmante(credito, detalle, usuario):
    """
    Determina el firmante principal y correos de copia para notificaciones de firma.
    Regla de negocio:
    - Principal: correo ingresado en la solicitud (si existe), de lo contrario el del usuario.
    - Copias: correo del usuario + correo social (Google) cuando sea distinto al principal.
    """
    if credito.linea == credito.LineaCredito.LIBRANZA:
        nombre_firmante = detalle.nombre_completo or f"{usuario.first_name} {usuario.last_name}".strip() or usuario.username
        correo_solicitud = _limpiar_email(getattr(detalle, 'correo_electronico', ''))
    else:
        nombre_firmante = detalle.nombre or f"{usuario.first_name} {usuario.last_name}".strip() or usuario.username
        correo_solicitud = ''

    email_usuario = _limpiar_email(getattr(usuario, 'email', ''))
    email_firmante = correo_solicitud or email_usuario

    correos_copia = set()
    if email_usuario:
        correos_copia.add(email_usuario)
    if correo_solicitud:
        correos_copia.add(correo_solicitud)

    # Correo social (Google) como copia adicional si existe.
    try:
        from allauth.socialaccount.models import SocialAccount
        for account in SocialAccount.objects.filter(user=usuario):
            extra_data = account.extra_data or {}
            email_social = _limpiar_email(extra_data.get('email'))
            if email_social:
                correos_copia.add(email_social)
    except Exception:
        pass

    if email_firmante:
        correos_copia.discard(email_firmante)

    return nombre_firmante, email_firmante, sorted(correos_copia)


@transaction.atomic
def enviar_pagare_a_zapsign(pagare: Pagare, url_pdf_publica: str) -> Pagare:
    """
    Envía un pagaré a ZapSign para firma electrónica.

    Args:
        pagare: Instancia del modelo Pagare
        url_pdf_publica: URL pública del PDF (debe ser accesible desde internet)

    Returns:
        Pagare: Instancia actualizada con los datos de ZapSign

    Raises:
        ZapSignAPIError: Si hay un error en la integración con ZapSign
        ValueError: Si el pagaré no está en estado válido
    """

    if not getattr(pagare, 'pk', None):
        raise ValueError("El pagaré debe existir antes de enviarlo a ZapSign")


    try:
        with transaction.atomic():
            referencia_pagare = Pagare.objects.only('pk', 'credito_id').get(pk=pagare.pk)
            credito = (
                Credito.objects
                .select_for_update(of=('self',))
                .get(pk=referencia_pagare.credito_id)
            )
            pagare = Pagare.objects.select_for_update().get(pk=referencia_pagare.pk)

            if credito.estado == Credito.EstadoCredito.ANULADO:
                raise ValueError("No se puede enviar un pagaré de un crédito ANULADO")
            if pagare.estado != Pagare.EstadoPagare.CREATED:
                raise ValueError(
                    f"El pagaré debe estar en estado CREATED, actual: {pagare.estado}"
                )

            detalle = credito.detalle
            usuario = credito.usuario
            if not detalle:
                raise ValueError("El credito no tiene detalle asociado")

            nombre_firmante, email_firmante, emails_copia = _obtener_datos_firmante(
                credito,
                detalle,
                usuario,
            )
            if not nombre_firmante:
                raise ValueError("No se puede determinar el nombre del firmante")
            if not email_firmante:
                raise ValueError("El usuario no tiene email configurado")

            client = ZapSignClient()

            # Enviar documento a ZapSign mientras se conservan los bloqueos.
            logger.info(f"Enviando pagaré {pagare.numero_pagare} a ZapSign")

            response_data = client.crear_documento(
                nombre=f"Pagaré {credito.numero_credito}",
                url_pdf=url_pdf_publica,
                email_firmante=email_firmante,
                nombre_firmante=nombre_firmante,
                brand_name="Aprobado"
            )

            sign_url = response_data['signers'][0].get('sign_url')

            # Persistir la referencia externa antes de liberar los bloqueos.
            pagare.zapsign_doc_token = response_data['token']
            pagare.zapsign_sign_url = sign_url
            pagare.estado = Pagare.EstadoPagare.SENT
            pagare.fecha_envio = timezone.now()
            pagare.save()

        enviar_email_local = getattr(settings, 'ZAPSIGN_SEND_LOCAL_EMAIL', False)
        enviar_copias_firma = getattr(settings, 'ZAPSIGN_SEND_COPY_EMAILS', False)
        send_automatic_email = _to_bool(
            getattr(settings, 'ZAPSIGN_SEND_AUTOMATIC_EMAIL', True),
            default=True
        )
        enviar_principal_por_email_local = bool(enviar_email_local and not send_automatic_email)
        if sign_url and (enviar_principal_por_email_local or enviar_copias_firma):
            try:
                from gestion_creditos.email_service import enviar_email_simple
                asunto = f"Firma de pagar? {pagare.numero_pagare}"
                mensaje = (
                    f"Hola {nombre_firmante},\n\n"
                    f"Ya puedes firmar tu pagar? desde este enlace:\n{sign_url}\n\n"
                    "Si no solicitaste este cr?dito, por favor ignora este mensaje."
                )
                # El correo principal solo se envia por canal local cuando ZapSign automatico
                # esta desactivado y el fallback local fue habilitado explicitamente.
                if enviar_principal_por_email_local:
                    enviar_email_simple(email_firmante, asunto, mensaje)

                # Copias opcionales al correo de usuario y/o correo social, sin duplicados.
                if enviar_copias_firma:
                    for email_copia in emails_copia:
                        enviar_email_simple(email_copia, asunto, mensaje)
            except Exception as e:
                logger.error(f"Error al enviar email local de firma para pagar? {pagare.numero_pagare}: {e}")

        logger.info("Pagare %s enviado exitosamente a ZapSign", pagare.numero_pagare)

        return pagare

    except ValueError:
        raise

    except ZapSignAPIError as e:
        logger.error(f"Error al enviar pagaré {pagare.numero_pagare} a ZapSign: {str(e)}")
        raise

    except Exception as e:
        error_msg = f"Error inesperado al enviar pagaré a ZapSign: {str(e)}"
        logger.error(error_msg)
        raise ZapSignAPIError(error_msg)


def consultar_estado_pagare(pagare: Pagare) -> Dict:
    """
    Consulta el estado actual de un pagaré en ZapSign.

    Args:
        pagare: Instancia del modelo Pagare

    Returns:
        Dict: Estado del documento en ZapSign

    Raises:
        ValueError: Si el pagaré no tiene doc_token
        ZapSignAPIError: Si hay un error en la API
    """
    if not pagare.zapsign_doc_token:
        raise ValueError("El pagaré no tiene doc_token de ZapSign")

    client = ZapSignClient()
    return client.consultar_documento(pagare.zapsign_doc_token)


def descargar_pdf_firmado_pagare(pagare: Pagare) -> bytes:
    """
    Descarga el PDF firmado de un pagaré desde ZapSign.

    Args:
        pagare: Instancia del modelo Pagare

    Returns:
        bytes: Contenido del PDF firmado

    Raises:
        ValueError: Si el pagaré no está firmado o no tiene doc_token
        ZapSignAPIError: Si hay un error en la API
    """
    if not pagare.zapsign_doc_token:
        raise ValueError("El pagaré no tiene doc_token de ZapSign")

    if pagare.estado != Pagare.EstadoPagare.SIGNED:
        raise ValueError(f"El pagaré debe estar SIGNED, actual: {pagare.estado}")

    client = ZapSignClient()
    return client.descargar_pdf_firmado(pagare.zapsign_doc_token)
