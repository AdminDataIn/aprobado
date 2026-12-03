"""Exercise Core transitions with explicit synthetic receipts; no network or public route."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from hmac import compare_digest
from uuid import uuid4

from django.conf import settings
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import connection, transaction
from django.db.models import Q
from django.db.models.functions import Trim
from django.utils import timezone

from contractors.models import (ConfiguracionSimuladorPrestador, EnsayoFirmaMutuoV2,
                               EvidenciaDesembolsoMutuoV2, ExpedienteMutuoV2, FormalizacionCreditoPrestador)
from contractors.services.horizonte_simulacion import horizonte_para_solicitud
from contractors.services.aprobacion_pagador import validar_aprobacion_pagador_vigente
from contractors.services.documento_mutuo import validar_oferta_documental
from contractors.services.custodia_mutuo_v2 import (
    METODO_FACIAL, _hash_archivo, _huella, _proyectar_cuotas_mutuo, _solo_homologacion,
    _validar_datos_abono, _validar_integridad, comparar_calendario_mutuo, conciliar_desembolso_mutuo,
)
from contractors.services.formalizacion import (
    _hash_secreto, _reconciliar_envio_confirmado, _registrar_resultado_validacion_identidad, _validar_origen_formalizable,
    hash_documento_proveedor, procesar_callback_formalizacion_prestador,
)
from contractors.services.mutuo_pdf_directo import _lector
from contractors.services.postfirma import (
    PERMISO_CONFIRMAR_DESEMBOLSO, _confirmar_desembolso_credito_prestador, _exigir_actor,
    _validar_cierre_formalizacion, _preparar_transferencia_credito_prestador,
)
from gestion_creditos.models import Credito
from gestion_creditos.storage import private_document_storage


PERMISO_FIRMA = 'contractors.can_retry_contractor_signature'
ABONO_DIFIERE = 'MUTUO_V2_ABONO_DIFIERE_DE_LIQUIDACION'


@dataclass(frozen=True)
class ReferenciaFirmaSimulada:
    expediente_id: str
    documento: str
    firmante: str
    pdf_original: str
    metodo: str


@dataclass(frozen=True)
class CallbackFirmaSimulado:
    referencia: ReferenciaFirmaSimulada
    evento: str
    estado_documento: str
    estado_firmante: str
    ocurrido_en: datetime
    veredicto_facial: str = ''
    documento_coincide: bool = False
    pdf_firmado: bytes = b''


def _expediente_local(expediente):
    bd = connection.settings_dict
    if (connection.vendor != 'postgresql' or bd.get('HOST') not in ('127.0.0.1', '::1', 'localhost')
            or not bd.get('NAME', '').startswith('test_')
            or getattr(settings, 'PRESTADORES_MUTUO_V2_BASE_SINTETICA', None) != bd['NAME']):
        raise PermissionDenied('MUTUO_V2_TRANSPORTE_SOLO_BASE_POSTGRESQL_DE_PRUEBAS_LOCAL')
    expediente = ExpedienteMutuoV2.objects.select_for_update().get(pk=expediente.pk)
    _solo_homologacion(expediente.formalizacion.credito_id)
    _validar_integridad(expediente)
    return expediente


def _titular_activo(usuario, titular_id):
    if not (getattr(usuario, 'is_authenticated', False) and usuario.is_active and usuario.pk == titular_id):
        raise PermissionDenied('MUTUO_V2_ACTO_RESERVADO_AL_TITULAR')


def _vinculo(expediente, ref):
    if (ref.expediente_id != str(expediente.pk) or ref.pdf_original != expediente.sha256_pdf
            or ref.metodo != METODO_FACIAL or any(not isinstance(x, str) or not x.startswith('sintetico-')
                                                 or len(x) > 100 for x in (ref.documento, ref.firmante))):
        raise ValidationError('MUTUO_V2_REFERENCIA_DE_FIRMA_NO_COINCIDE')
    return _hash_secreto('mutuo-v2-ensayo-firma', _huella([ref.expediente_id, ref.documento, ref.firmante,
                                                          ref.pdf_original, ref.metodo]))


@transaction.atomic
def registrar_envio_mutuo_simulado(expediente, ref, *, titular, actor):
    """Link the one authorized synthetic invitation to its simulated transport response."""
    _exigir_actor(actor, PERMISO_FIRMA)
    exp = _expediente_local(expediente)
    _titular_activo(titular, exp.manifest['titular_id'])
    vinculo = _vinculo(exp, ref)
    previo = EnsayoFirmaMutuoV2.objects.filter(expediente=exp).first()
    if previo:
        if not compare_digest(previo.vinculo_huella, vinculo):
            raise ValidationError('MUTUO_V2_ENVIO_NO_SE_REPITE')
        return previo
    formal = FormalizacionCreditoPrestador.objects.select_for_update().get(pk=exp.formalizacion_id)
    _validar_origen_formalizable(formal.origen_credito_prestador)
    documento_hash = hash_documento_proveedor(ref.documento)
    if (formal.estado != formal.Estado.PENDIENTE_VALIDACION_IDENTIDAD or formal.proveedor_document_id_hash
            or formal.intentos_firma or FormalizacionCreditoPrestador.objects.filter(
                proveedor_document_id_hash=documento_hash).exists()):
        raise ValidationError('MUTUO_V2_FORMALIZACION_NO_ADMITE_ENVIO')
    formal.proveedor_document_id_hash = documento_hash
    ensayo = EnsayoFirmaMutuoV2.objects.create(expediente=exp, titular=titular, operador=actor,
                                               vinculo_huella=vinculo)
    _reconciliar_envio_confirmado(formal, actor=actor)
    return ensayo


def _validar_pdf_firmado(exp, datos):
    from pypdf.errors import PyPdfError

    if not isinstance(datos, bytes) or not datos or len(datos) > 16 * 1024 * 1024:
        raise ValidationError('MUTUO_V2_PDF_FIRMADO_INVALIDO')
    huella = sha256(datos).hexdigest()
    try:
        firmado = _lector(datos)
        with exp.pdf.open('rb') as original:
            originales = [p.extract_text() for p in _lector(original.read()).pages]
        if (huella == exp.sha256_pdf or not originales
                or [p.extract_text() for p in firmado.pages] != originales):
            raise ValueError('PDF distinto o sin envoltura de firma simulada')
    except (ValueError, OSError, PyPdfError):
        raise ValidationError('MUTUO_V2_PDF_FIRMADO_INVALIDO') from None
    return huella


def _huella_comprobante(comprobante):
    if not comprobante or not getattr(comprobante, 'size', 0):
        raise ValidationError('MUTUO_V2_COMPROBANTE_REQUERIDO')
    digest = sha256()
    for chunk in comprobante.chunks():
        digest.update(chunk)
    comprobante.seek(0)
    return digest.hexdigest()


def recibir_callback_mutuo_simulado(expediente, callback, *, actor):
    _exigir_actor(actor, PERMISO_FIRMA)
    archivo = None
    try:
        with transaction.atomic(durable=True):
            exp = _expediente_local(expediente)
            ensayo = EnsayoFirmaMutuoV2.objects.select_related('titular').get(expediente=exp)
            ref = callback.referencia
            if not compare_digest(ensayo.vinculo_huella, _vinculo(exp, ref)):
                raise ValidationError('MUTUO_V2_FIRMANTE_O_DOCUMENTO_NO_COINCIDE')
            estados = {'doc_signed': 'signed', 'doc_refused': 'refused'}
            estado = estados.get(callback.evento)
            if not estado or estado != callback.estado_documento or estado != callback.estado_firmante:
                raise ValidationError('MUTUO_V2_EVENTO_CONTRADICTORIO')
            fecha = callback.ocurrido_en
            if not (isinstance(fecha, datetime) and timezone.is_aware(fecha)
                    and ensayo.autorizada_en <= fecha <= timezone.now()):
                raise ValidationError('MUTUO_V2_FECHA_FIRMA_INVALIDA')
            if estado == 'signed' and (callback.veredicto_facial != 'verificado' or callback.documento_coincide is not True):
                raise ValidationError('MUTUO_V2_AUTENTICACION_FACIAL_NO_ACREDITADA')
            if estado == 'refused' and (callback.pdf_firmado or callback.veredicto_facial == 'verificado'):
                raise ValidationError('MUTUO_V2_EVENTO_CONTRADICTORIO')
            pdf_sha = _validar_pdf_firmado(exp, callback.pdf_firmado) if estado == 'signed' else ''
            evidencia = {'fuente': 'transporte_sintetico_local', 'metodo': METODO_FACIAL, 'estado': estado,
                         'fecha': fecha.isoformat(), 'vinculo': ensayo.vinculo_huella, 'pdf_sha256': pdf_sha,
                         'veredicto_facial': callback.veredicto_facial, 'operador_id': actor.pk}
            if ensayo.evidencia:
                if {k: v for k, v in ensayo.evidencia.items() if k != 'operador_id'} == {
                        k: v for k, v in evidencia.items() if k != 'operador_id'}:
                    if pdf_sha:
                        _verificar_custodia_firmada(ensayo)
                    return 'already_processed'
                raise ValidationError('MUTUO_V2_EVENTO_TERMINAL_NO_SE_SOBRESCRIBE')
            formal = FormalizacionCreditoPrestador.objects.select_for_update().get(pk=exp.formalizacion_id)
            if (formal.estado != formal.Estado.PENDIENTE_FIRMA
                    or formal.proveedor_document_id_hash != hash_documento_proveedor(ref.documento)):
                raise ValidationError('MUTUO_V2_FORMALIZACION_NO_ADMITE_CALLBACK')
            if pdf_sha:
                _registrar_resultado_validacion_identidad(
                    formal, usuario=ensayo.titular, referencia_proveedor=ensayo.vinculo_huella,
                    expira_en=timezone.now() + timedelta(minutes=15), desde_firma=True,
                )
                ensayo.pdf_firmado.save(f'{exp.pk.hex}.pdf', ContentFile(callback.pdf_firmado), save=False)
                archivo = ensayo.pdf_firmado
            resultado = procesar_callback_formalizacion_prestador(
                documento_id=ref.documento, accion=estado, estado_proveedor=estado, actor=actor,
            )
            if not resultado or resultado['estado'] not in {'ok', 'refused_recorded'}:
                raise ValidationError('MUTUO_V2_TRANSICION_NO_CONFIRMADA')
            ensayo.evidencia = evidencia
            ensayo.save(update_fields=['evidencia', 'pdf_firmado'])
            return resultado['estado']
    except Exception:
        if archivo:
            archivo.delete(save=False)
        raise


def _verificar_custodia_firmada(ensayo):
    ev = ensayo.evidencia
    if (ev.get('estado') != 'signed' or ev.get('veredicto_facial') != 'verificado'
            or ev.get('metodo') != METODO_FACIAL
            or ensayo.titular_id != ensayo.expediente.manifest['titular_id']
            or ev.get('vinculo') != ensayo.vinculo_huella or ev.get('fuente') != 'transporte_sintetico_local'
            or not compare_digest(ev.get('pdf_sha256', ''), _hash_archivo(ensayo.pdf_firmado,
                                                                       'MUTUO_V2_CUSTODIA_INCOMPLETA'))):
        raise ValidationError('MUTUO_V2_CUSTODIA_INCOMPLETA')


@transaction.atomic
def registrar_nueva_aceptacion_mutuo_simulada(expediente, *, titular, huella_confirmada, fecha_activacion):
    exp = _expediente_local(expediente)
    _titular_activo(titular, exp.manifest['titular_id'])
    ensayo = EnsayoFirmaMutuoV2.objects.get(expediente=exp)
    _verificar_custodia_firmada(ensayo)
    cuotas = _proyectar_cuotas_mutuo(exp, fecha_activacion)
    huella = _huella([exp.huella_manifest, cuotas])
    if exp.manifest['cuotas'] == cuotas or not compare_digest(huella, huella_confirmada):
        raise ValidationError('MUTUO_V2_ACEPTACION_NO_COINCIDE_CON_PROPUESTA')
    if exp.formalizacion.credito.estado not in (Credito.EstadoCredito.FIRMADO, Credito.EstadoCredito.PENDIENTE_TRANSFERENCIA):
        raise ValidationError('MUTUO_V2_ACEPTACION_FUERA_DE_ESTADO')
    if not any(a['huella'] == huella for a in ensayo.aceptaciones_calendario):
        ensayo.aceptaciones_calendario.append({'huella': huella, 'titular_id': titular.pk,
                                              'fecha': timezone.now().isoformat(), 'simulada': True})
        ensayo.save(update_fields=['aceptaciones_calendario'])
    return huella


@transaction.atomic
def preparar_transferencia_mutuo_simulada(expediente, *, actor):
    exp = _expediente_local(expediente)
    _verificar_custodia_firmada(EnsayoFirmaMutuoV2.objects.get(expediente=exp))
    if actor.pk == exp.formalizacion.credito.usuario_id:
        raise PermissionDenied('MUTUO_V2_OPERADOR_ES_TITULAR')
    return _preparar_transferencia_credito_prestador(exp.formalizacion.credito, actor=actor)


def confirmar_abono_mutuo_simulado(expediente, *, actor, comprobante, **abono):
    archivos = []
    try:
        with transaction.atomic(durable=True):
            return _activar_abono(expediente, actor, comprobante, abono, archivos)
    except Exception as exc:
        for nombre in archivos:
            private_document_storage.delete(nombre)
        if isinstance(exc, ValidationError) and getattr(exc, 'code', None) == ABONO_DIFIERE:
            LogEntry.objects.create(user=actor, content_type=ContentType.objects.get_for_model(ExpedienteMutuoV2),
                object_id=str(expediente.pk), object_repr=str(expediente.pk), action_flag=CHANGE,
                change_message=ABONO_DIFIERE)
        raise


def _activar_abono(expediente, actor, comprobante, abono, archivos):
    _exigir_actor(actor, PERMISO_CONFIRMAR_DESEMBOLSO)
    exp = _expediente_local(expediente)
    ensayo = EnsayoFirmaMutuoV2.objects.get(expediente=exp)
    _verificar_custodia_firmada(ensayo)
    credito = Credito.objects.select_for_update().get(pk=exp.formalizacion.credito_id)
    if actor.pk == credito.usuario_id:
        raise PermissionDenied('MUTUO_V2_OPERADOR_ES_TITULAR')
    _validar_datos_abono(exp, exp.manifest, fecha_limite=timezone.localdate(), **abono)
    if abono['importe_abonado'] != Decimal(exp.manifest['neto_previsto']):
        raise ValidationError(ABONO_DIFIERE, code=ABONO_DIFIERE)
    soporte = _huella_comprobante(comprobante)
    if hasattr(exp, 'evidencia_desembolso'):
        anterior = exp.evidencia_desembolso
        if not compare_digest(soporte, anterior.soporte_sha256):
            raise ValidationError('MUTUO_V2_COMPROBANTE_NO_COINCIDE')
        return conciliar_desembolso_mutuo(exp, anterior.historial, actor=actor, **abono)
    if credito.estado != Credito.EstadoCredito.PENDIENTE_TRANSFERENCIA:
        raise ValidationError('MUTUO_V2_ESTADO_INCOMPATIBLE')
    _validar_cierre_formalizacion(credito)
    preparado = credito.historial_estados.filter(clave_idempotencia=f'prestador:{credito.pk}:pendiente-transferencia:v1').first()
    if not preparado or not preparado.usuario_modificacion_id or preparado.usuario_modificacion_id == actor.pk:
        raise PermissionDenied('MUTUO_V2_CONFIRMACION_REQUIERE_SEGUNDO_OPERADOR')
    gate = validar_oferta_documental(exp.formalizacion, credito.origen_prestador.componentes_financieros(validar_hash=True))
    validar_aprobacion_pagador_vigente(gate)
    fecha_core = abono['fecha_valor']
    if fecha_core != timezone.localdate():
        raise ValidationError('MUTUO_V2_FECHA_VALOR_REQUIERE_CONCILIACION')
    _reservar_datos_abono(abono['referencia_bancaria'], soporte)
    comparacion = comparar_calendario_mutuo(exp, fecha_core, actor=actor)
    if comparacion.requiere_nueva_aceptacion and not any(
            a['huella'] == comparacion.huella_propuesta and a['titular_id'] == ensayo.titular_id
            for a in ensayo.aceptaciones_calendario):
        raise ValidationError('MUTUO_V2_REQUIERE_NUEVA_ACEPTACION')
    cuotas = _proyectar_cuotas_mutuo(exp, fecha_core)
    configuracion = ConfiguracionSimuladorPrestador.objects.get(version=gate.version_configuracion_financiera)
    horizonte = horizonte_para_solicitud(gate.solicitud, configuracion, corte=fecha_core)
    if (not horizonte or not horizonte.disponible or not horizonte.fecha_ultimo_flujo_contractual
            or date.fromisoformat(cuotas[-1][1]) > horizonte.fecha_ultimo_flujo_contractual):
        raise ValidationError('MUTUO_V2_HORIZONTE_CONTRACTUAL_INSUFICIENTE')
    nombre = private_document_storage.save(f'mutuo_v2_abonos/{uuid4().hex}', comprobante)
    archivos.append(nombre)
    resultado = _confirmar_desembolso_credito_prestador(credito, actor=actor, comprobante=nombre,
                                                         fecha_calendario=fecha_core)
    if timezone.localdate(resultado.credito.fecha_desembolso) != fecha_core:
        raise ValidationError('MUTUO_V2_FECHA_VALOR_REQUIERE_CONCILIACION')
    reales = [[n, fecha.isoformat(), str(c), str(i), str(v), str(s)] for n, fecha, c, i, v, s in
              credito.tabla_amortizacion.order_by('numero_cuota').values_list('numero_cuota', 'fecha_vencimiento',
                  'capital_a_pagar', 'interes_a_pagar', 'valor_cuota', 'saldo_capital_pendiente')]
    if reales != cuotas:
        raise ValidationError('MUTUO_V2_CALENDARIO_CORE_NO_COINCIDE')
    return conciliar_desembolso_mutuo(exp, resultado.historial, actor=actor, **abono)


def _reservar_datos_abono(referencia, soporte):
    # Different credits have different row locks. Serialize contenders before writing the Core event.
    claves = ['mutuo:ref:' + referencia.strip().upper(), 'mutuo:soporte:' + soporte]
    with connection.cursor() as cursor:
        for clave in claves:
            cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [clave])
    if EvidenciaDesembolsoMutuoV2.objects.annotate(ref_limpia=Trim('referencia_bancaria')).filter(
            Q(ref_limpia__iexact=referencia.strip()) | Q(soporte_sha256=soporte)).exists():
        raise ValidationError('MUTUO_V2_REFERENCIA_O_SOPORTE_YA_CONCILIADO')
