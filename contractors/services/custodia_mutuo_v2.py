"""Local review only. No acceptance, transfer or provider call is performed here."""
import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from contractors.models import EvidenciaDesembolsoMutuoV2, ExpedienteMutuoV2, FormalizacionCreditoPrestador
from contractors.services.anexo_mutuo import _anexo_y_oferta, proyectar_anexo_tecnico
from contractors.services.documento_mutuo import _campos_de_oferta
from contractors.services.expediente_mutuo_pdf import componer_expediente_mutuo, contexto_anexo_mutuo
from contractors.services.formalizacion import _exigir_permiso, _validar_origen_formalizable
from contractors.services.mutuo_revision_borrador import FUENTES_INSTITUCIONALES_BORRADOR
from contractors.services.mutuo_revision_texto import CONTACTO_ACREEDOR, VERSION_REVISION
from contractors.services.postfirma import PERMISO_CONFIRMAR_DESEMBOLSO, _exigir_actor
from gestion_creditos.models import Credito, HistorialEstado
from gestion_creditos.services.condiciones_financieras import generar_plan_financiero


RECAUDO_PAGADORES = 'Davivienda ahorros ****9317 (recaudo pagadores)'
RATIFICACION_FUNCIONAL = 'mutuo-v2-pm-2026-11-26'
METODO_FACIAL = 'liveness-document-match'


@dataclass(frozen=True)
class DatosCotejadosMutuo:
    titular_id: int
    municipio: str
    numero_contrato: str
    banco: str
    cuenta_desembolso: str


@dataclass(frozen=True)
class ArchivosComposicionMutuo:
    referencia: bytes
    fuentes: tuple[bytes, bytes, bytes]


@dataclass(frozen=True)
class ComparacionCalendario:
    activacion_prevista: date
    activacion_efectiva: date
    cambia_plan: bool
    requiere_nueva_aceptacion: bool
    huella_propuesta: str


@dataclass(frozen=True)
class ContratoFirmaMutuo:
    expediente_id: str
    sha256_pdf: str
    titular_id: int
    metodo: str = METODO_FACIAL


def _huella(valor):
    return sha256(json.dumps(valor, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def _solo_homologacion(credito_id):
    # No environment variable or runtime route enables this for product data.
    habilitados = getattr(settings, 'PRESTADORES_MUTUO_V2_CREDITOS_SINTETICOS', ())
    if not getattr(settings, 'PRESTADORES_MUTUO_V2_HOMOLOGACION', False) or credito_id not in habilitados:
        raise PermissionDenied('MUTUO_V2_SOLO_HOMOLOGACION_SINTETICA')


def _hash_archivo(archivo, codigo):
    if not archivo:
        raise ValidationError(codigo)
    try:
        digest = sha256()
        with archivo.open('rb') as fichero:
            for trozo in iter(lambda: fichero.read(65536), b''):
                digest.update(trozo)
    except (OSError, ValueError):
        raise ValidationError(codigo) from None
    if digest.digest() == sha256(b'').digest():
        raise ValidationError(codigo)
    return digest.hexdigest()


def _cuenta_huella(banco, numero):
    if (not isinstance(banco, str) or not banco.strip() or len(banco) > 80
            or not isinstance(numero, str) or not re.fullmatch(r'[0-9]{4,30}', numero)):
        raise ValidationError('MUTUO_V2_CUENTA_DESTINO_INCOMPLETA')
    valor = ' '.join(banco.upper().split()) + ':' + numero
    return salted_hmac('prestadores-mutuo-v2-destino', valor, algorithm='sha256').hexdigest()


def _cuotas(anexo):
    return [[f.cuota_core.numero, f.fecha_prevista.isoformat(), str(f.cuota_core.capital),
             str(f.cuota_core.interes), str(f.cuota_core.valor), str(f.cuota_core.saldo)] for f in anexo.filas]


def _validar_integridad(expediente):
    if not compare_digest(expediente.huella_manifest, _huella(expediente.manifest)):
        raise ValidationError('MUTUO_V2_MANIFEST_NO_COINCIDE')
    manifest = expediente.manifest
    formal = expediente.formalizacion
    if (manifest['formalizacion_id'] != expediente.formalizacion_id
            or manifest['pdf_sha256'] != expediente.sha256_pdf
            or manifest['version'] != expediente.version
            or manifest['origen_id'] != formal.origen_credito_prestador_id
            or manifest['version_origen'] != formal.version_origen
            or manifest['titular_id'] != formal.credito.usuario_id):
        raise ValidationError('MUTUO_V2_VINCULO_NO_COINCIDE')
    if not compare_digest(expediente.sha256_pdf, _hash_archivo(expediente.pdf, 'MUTUO_V2_PDF_NO_DISPONIBLE')):
        raise ValidationError('MUTUO_V2_PDF_NO_COINCIDE')
    return manifest


def preparar_expediente_mutuo_v2(formalizacion, *, actor, datos, fecha_activacion_prevista, activos):
    """Called after Core preparation, without replacing the legacy financial document."""
    _exigir_permiso(actor, 'contractors.can_prepare_contractor_formalization')
    if not actor.is_active:
        raise PermissionDenied
    _solo_homologacion(formalizacion.credito_id)
    if (not isinstance(activos.referencia, bytes) or len(activos.fuentes) != 3
            or not all(isinstance(f, bytes) and f for f in activos.fuentes)):
        raise ValidationError('MUTUO_V2_ACTIVOS_INCOMPLETOS')
    nuevo = None
    try:
        # Commit the private file and row here, not inside a caller's rollback scope.
        with transaction.atomic(durable=True):
            formal = FormalizacionCreditoPrestador.objects.select_for_update(of=('self',)).select_related(
                'credito', 'credito_libranza__empresa', 'origen_credito_prestador',
            ).get(pk=formalizacion.pk)
            _solo_homologacion(formal.credito_id)
            _validar_origen_formalizable(formal.origen_credito_prestador)
            if (not formal.pagare_id or formal.proveedor_document_id_hash or formal.intentos_firma
                    or formal.estado != FormalizacionCreditoPrestador.Estado.PENDIENTE_VALIDACION_IDENTIDAD):
                raise ValidationError('MUTUO_V2_REQUIERE_FORMALIZACION_PREPARADA_SIN_ENVIO')
            if (datos.titular_id != formal.credito.usuario_id or not isinstance(datos.municipio, str)
                    or not datos.municipio.strip() or not isinstance(datos.numero_contrato, str)
                    or not datos.numero_contrato.strip()):
                raise ValidationError('MUTUO_V2_FUENTES_COTEJADAS_INCOMPLETAS')
            detalle = formal.credito_libranza
            anexo, gate = _anexo_y_oferta(formal, fecha_activacion_prevista=fecha_activacion_prevista)
            # The financial detail stores the original name, not PDF-4F's storage backend.
            certificado = gate.solicitud.documentos.select_for_update().filter(
                tipo_documento='CERTIFICADO_BANCARIO', archivo=detalle.certificado_bancario.name,
                solicitud__usuario_id=formal.credito.usuario_id,
            ).first()
            if certificado is None:
                raise ValidationError('MUTUO_V2_CERTIFICADO_REQUERIDO')
            certificado_sha = _hash_archivo(certificado.archivo, 'MUTUO_V2_CERTIFICADO_REQUERIDO')
            version = certificado.versiones_bancarias.filter(ruta_original=certificado.archivo.name).first()
            if version is None or not compare_digest(version.hash_original, certificado_sha):
                raise ValidationError('MUTUO_V2_CERTIFICADO_NO_ACREDITADO')
            soportes = {
                'contrato_sha256': _hash_archivo(detalle.contrato_prestacion_servicios, 'MUTUO_V2_CONTRATO_REQUERIDO'),
                'certificado_sha256': certificado_sha,
            }
            cuenta = _cuenta_huella(datos.banco, datos.cuenta_desembolso)
            neto = anexo.componentes.neto_previsto_prestador()
            origen = _campos_de_oferta(formal, anexo.componentes, gate)
            origen.update(FUENTES_INSTITUCIONALES_BORRADOR, ciudad=datos.municipio, numero_contrato=datos.numero_contrato)
            contexto = contexto_anexo_mutuo(
                anexo.componentes, tuple(f.cuota_core for f in anexo.filas), anexo, origen,
                referencia=formal.credito.numero_credito, neto=neto,
                cuenta_desembolso=f'{datos.banco.strip()} ****{datos.cuenta_desembolso[-4:]}',
                cuenta_recaudo=RECAUDO_PAGADORES,
            )
            manifest = {
                'version': VERSION_REVISION, 'formalizacion_id': formal.pk, 'titular_id': datos.titular_id,
                'origen_id': formal.origen_credito_prestador_id, 'version_origen': formal.version_origen,
                'snapshot_financiero': anexo.huella_financiera, 'fecha_prevista': fecha_activacion_prevista.isoformat(),
                'primera_cuota_forzada': (formal.credito.fecha_primera_cuota_forzada.isoformat()
                                          if formal.credito.fecha_primera_cuota_forzada else None),
                'cuotas': _cuotas(anexo), 'monto_solicitado': str(anexo.monto_solicitado),
                'cuenta_desembolso_huella': cuenta, 'recaudo_designado': True,
                'recaudo_institucional': RECAUDO_PAGADORES, 'ratificacion_funcional': RATIFICACION_FUNCIONAL,
                'neto_previsto': str(neto), 'neto_fuente': anexo.componentes.version_formula,
                'intereses_moratorios_adicionales': False, 'calendario_fuente': 'core_snapshot_aprobado',
                'institucional_contacto': CONTACTO_ACREEDOR,
                'soportes': soportes, 'contexto_huella': _huella(contexto),
                'referencia_sha256': sha256(activos.referencia).hexdigest(),
                'fuentes_sha256': [sha256(f).hexdigest() for f in activos.fuentes],
                'aprobacion_contractual': False, 'autenticacion_facial_acreditada': False,
            }
            anterior = formal.expedientes_mutuo_v2.filter(version=VERSION_REVISION).first()
            if anterior:
                vigente = _validar_integridad(anterior)
                if {k: v for k, v in vigente.items() if k != 'pdf_sha256'} != manifest:
                    raise ValidationError('MUTUO_V2_REVISION_NO_SE_SOBRESCRIBE')
                return anterior

            paquete = componer_expediente_mutuo(contexto, referencia=activos.referencia, fuentes=activos.fuentes)
            pdf_sha = sha256(paquete.pdf).hexdigest()
            manifest['pdf_sha256'] = pdf_sha
            nuevo = ExpedienteMutuoV2(formalizacion=formal, version=VERSION_REVISION, creado_por=actor,
                                      sha256_pdf=pdf_sha, manifest=manifest, huella_manifest=_huella(manifest))
            root = Path(nuevo.pdf.storage.location).resolve()
            publicos = (Path(p).resolve() for p in (settings.MEDIA_ROOT, settings.STATIC_ROOT) if p)
            if any(root.is_relative_to(p) or p.is_relative_to(root) for p in publicos):
                raise ValidationError('MUTUO_V2_CUSTODIA_NO_PRIVADA')
            nuevo.pdf.save(f'{nuevo.pk.hex}.pdf', ContentFile(paquete.pdf), save=False)
            nuevo.save(force_insert=True)
    except Exception:
        if nuevo and nuevo.pdf:
            nuevo.pdf.delete(save=False)
        raise
    return nuevo


def _proyectar_cuotas_mutuo(expediente, fecha_activacion_efectiva):
    manifest = _validar_integridad(expediente)
    formal = expediente.formalizacion
    componentes = formal.origen_credito_prestador.componentes_financieros(validar_hash=True)
    if manifest['snapshot_financiero'] != componentes.calcular_hash():
        raise ValidationError('MUTUO_V2_SNAPSHOT_NO_COINCIDE')
    actual = proyectar_anexo_tecnico(
        componentes, generar_plan_financiero(componentes), monto_solicitado=Decimal(manifest['monto_solicitado']),
        fecha_activacion_prevista=fecha_activacion_efectiva,
        primera_cuota_forzada=formal.credito.fecha_primera_cuota_forzada,
    )
    return _cuotas(actual)


def comparar_calendario_mutuo(expediente, fecha_activacion_efectiva, *, actor):
    _exigir_actor(actor, PERMISO_CONFIRMAR_DESEMBOLSO)
    _solo_homologacion(expediente.formalizacion.credito_id)
    manifest = expediente.manifest
    cuotas = _proyectar_cuotas_mutuo(expediente, fecha_activacion_efectiva)
    cambia = manifest['cuotas'] != cuotas
    return ComparacionCalendario(date.fromisoformat(manifest['fecha_prevista']),
                                 fecha_activacion_efectiva, cambia, cambia,
                                 _huella([expediente.huella_manifest, cuotas]))


def _validar_datos_abono(expediente, manifest, *, referencia_bancaria, fecha_valor, importe_abonado,
                        banco, cuenta_destino, fecha_limite):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ._/-]{0,99}', referencia_bancaria or ''):
        raise ValidationError('MUTUO_V2_REFERENCIA_BANCARIA_REQUERIDA')
    if (type(fecha_valor) is not date
            or not timezone.localdate(expediente.creado_en) <= fecha_valor <= fecha_limite
            or not isinstance(importe_abonado, Decimal) or not importe_abonado.is_finite()
            or not 0 < importe_abonado < Decimal('100000000000000') or importe_abonado.as_tuple().exponent < -2):
        raise ValidationError('MUTUO_V2_FECHA_O_IMPORTE_ABONADO_INVALIDO')
    huella = _cuenta_huella(banco, cuenta_destino)
    if not compare_digest(huella, manifest['cuenta_desembolso_huella']):
        raise ValidationError('MUTUO_V2_ABONO_A_CUENTA_DISTINTA')
    return huella


@transaction.atomic
def conciliar_desembolso_mutuo(expediente, historial, *, actor, referencia_bancaria, fecha_valor,
                               importe_abonado, banco, cuenta_destino):
    """Attest a reconciled bank receipt; the Core event and its receipt remain untouched."""
    _exigir_actor(actor, PERMISO_CONFIRMAR_DESEMBOLSO)
    expediente = ExpedienteMutuoV2.objects.select_for_update().get(pk=expediente.pk)
    credito = expediente.formalizacion.credito_id
    _solo_homologacion(credito)
    manifest = _validar_integridad(expediente)
    historial = HistorialEstado.objects.filter(pk=getattr(historial, 'pk', None)).first()
    if (not historial or historial.credito_id != credito
            or historial.estado_anterior != Credito.EstadoCredito.PENDIENTE_TRANSFERENCIA
            or historial.estado_nuevo != Credito.EstadoCredito.ACTIVO
            or historial.fecha < expediente.creado_en
            or historial.clave_idempotencia != f'prestador:{credito}:desembolso-confirmado:v1'):
        raise ValidationError('MUTUO_V2_EVENTO_DESEMBOLSO_NO_COINCIDE')
    huella = _validar_datos_abono(expediente, manifest, referencia_bancaria=referencia_bancaria,
                                fecha_valor=fecha_valor, importe_abonado=importe_abonado, banco=banco,
                                cuenta_destino=cuenta_destino, fecha_limite=timezone.localdate(historial.fecha))
    if (importe_abonado != Decimal(manifest['neto_previsto'])
            or not historial.comprobante_pago or not historial.comprobante_pago.name.startswith('mutuo_v2_abonos/')
            or historial.usuario_modificacion_id is None or historial.usuario_modificacion_id == manifest['titular_id']
            or expediente.formalizacion.credito.estado != Credito.EstadoCredito.ACTIVO):
        raise ValidationError('MUTUO_V2_EVENTO_NO_ACREDITA_ABONO')
    campos = dict(historial_id=historial.pk, referencia_bancaria=referencia_bancaria, fecha_valor=fecha_valor,
                  importe_abonado=importe_abonado, cuenta_destino_huella=huella,
                  soporte_sha256=_hash_archivo(historial.comprobante_pago, 'MUTUO_V2_COMPROBANTE_REQUERIDO'))
    anterior = EvidenciaDesembolsoMutuoV2.objects.filter(expediente=expediente).first()
    if anterior:
        if any(getattr(anterior, k) != v for k, v in campos.items()):
            raise ValidationError('MUTUO_V2_CONCILIACION_NO_SE_SOBRESCRIBE')
        return anterior
    if EvidenciaDesembolsoMutuoV2.objects.filter(historial=historial).exists():
        raise ValidationError('MUTUO_V2_EVENTO_YA_CONCILIADO')
    return EvidenciaDesembolsoMutuoV2.objects.create(expediente=expediente, conciliado_por=actor, **campos)


def contrato_firma_mutuo(expediente, *, actor):
    """Describe the transport contract, with no URL, contact data or callable transport."""
    _exigir_permiso(actor, 'contractors.can_retry_contractor_signature')
    if not actor.is_active:
        raise PermissionDenied
    _solo_homologacion(expediente.formalizacion.credito_id)
    manifest = _validar_integridad(expediente)
    return ContratoFirmaMutuo(str(expediente.pk), expediente.sha256_pdf, manifest['titular_id'])
