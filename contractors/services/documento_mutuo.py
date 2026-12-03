"""Versioned, offline DOCX rendering. This module never calls a signature provider."""
from hashlib import sha256
from io import BytesIO
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4
from xml.dom import minidom
from zipfile import ZipFile

from django.conf import settings
from django.core.exceptions import ValidationError


VERSION = 'prestadores-mutuo-2.0'
ORIGINAL_SHA256 = '40a13fc05b1acbb948df8725fd92d735b737e9eb25dbde148b09312ee994d00e'
ORIGINAL = Path(__file__).resolve().parents[2] / 'templates' / 'pagares' / 'mutuo_prestadores_v2.0.docx'
PATRON = re.compile(r'\{\{\s*(\w+)\s*\}\}')
CAMPOS = frozenset(('cargo ciudad correo cuenta_abono dia_pago direccion empresa_ciudad '
    'empresa_contratante empresa_nit empresa_nombre empresa_representante fecha_firma '
    'fecha_primer_descuento fecha_ultimo_pago firma_mutuario forma_pago ingreso_neto '
    'monto_desembolsado monto_letras mutuante_ciudad mutuante_nit mutuante_nombre '
    'mutuante_representante mutuario_documento mutuario_nombre numero_contrato '
    'numero_cuotas runeol_registro tasa_interes tasa_mora telefono tipo_vinculo valor_cuota').split())
CAMPOS_CON_FUENTE_CORE = frozenset(('mutuario_nombre mutuario_documento tipo_vinculo '
    'empresa_contratante empresa_nombre empresa_nit empresa_representante empresa_ciudad '
    'cargo direccion telefono correo ingreso_neto '
    'tasa_interes numero_cuotas valor_cuota firma_mutuario mutuante_nombre mutuante_nit').split())


def original_verificado():
    original = ORIGINAL.read_bytes()
    if sha256(original).hexdigest() != ORIGINAL_SHA256:
        raise ValidationError('MUTUO_ORIGINAL_NO_COINCIDE')
    return original


def texto_documento(docx):
    with ZipFile(BytesIO(docx)) as archivo:
        dom = minidom.parseString(archivo.read('word/document.xml'))
    return '\n'.join(''.join(n.firstChild.data if n.firstChild else ''
                            for n in p.getElementsByTagName('w:t'))
                     for p in dom.getElementsByTagName('w:p'))


def validar_campos(campos, *, esperados=CAMPOS):
    if set(campos) != esperados:
        raise ValidationError('MUTUO_CAMPOS_INCOMPLETOS_O_DESCONOCIDOS')
    for campo, valor in campos.items():
        # An empty signature area is intentional, not a forged acceptance.
        if campo == 'firma_mutuario':
            if valor != '':
                raise ValidationError('MUTUO_FIRMA_SOLO_PROVEEDOR')
            continue
        if (not isinstance(valor, str) or not valor.strip() or len(valor) > 500
                or valor.strip().upper() in {'N/A', 'N/D', 'SIN DATO', 'NO REGISTRADA', 'NO DISPONIBLE'}
                or any(c in valor for c in ('{{', '}}', '\n', '\r', '\x00'))):
            raise ValidationError('MUTUO_CAMPO_OBLIGATORIO_INVALIDO:' + campo)
    for campo in ('ingreso_neto', 'monto_desembolsado', 'valor_cuota'):
        if campo not in esperados:
            continue
        try:
            texto = campos[campo]
            if not re.fullmatch(r'(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}', texto):
                raise ValueError
            numero = Decimal(texto.replace('.', '').replace(',', '.'))
            if not numero.is_finite() or numero <= 0:
                raise ValueError
        except (InvalidOperation, ValueError):
            raise ValidationError('MUTUO_IMPORTE_INVALIDO:' + campo) from None
    for campo, minimo, maximo in (('dia_pago', 1, 31), ('numero_cuotas', 1, 1000)):
        if not campos[campo].isascii() or not campos[campo].isdigit() or not minimo <= int(campos[campo]) <= maximo:
            raise ValidationError('MUTUO_ENTERO_INVALIDO:' + campo)
    fechas = {}
    for campo in ('fecha_firma', 'fecha_primer_descuento', 'fecha_ultimo_pago'):
        if campo not in esperados:
            continue
        try:
            if not re.fullmatch(r'[0-9]{2}/[0-9]{2}/[0-9]{4}', campos[campo]):
                raise ValueError
            fechas[campo] = datetime.strptime(campos[campo], '%d/%m/%Y').date()
        except ValueError:
            raise ValidationError('MUTUO_FECHA_INVALIDA:' + campo) from None
    orden = tuple(fechas.values())
    for anterior, proxima in zip(orden, orden[1:]):
        if anterior > proxima:
            raise ValidationError('MUTUO_FECHAS_NO_ORDENADAS')


def _sustituir_parrafo(parrafo, campos):
    nodos = list(parrafo.getElementsByTagName('w:t'))
    textos = [n.firstChild.data if n.firstChild else '' for n in nodos]
    offsets, offset = [], 0
    for texto in textos:
        offsets.append(offset)
        offset += len(texto)
    for coincidencia in reversed(list(PATRON.finditer(''.join(textos)))):
        inicio, fin = coincidencia.span()
        primero = True
        for i, (pos, texto) in enumerate(zip(offsets, textos, strict=True)):
            if pos >= fin or pos + len(texto) <= inicio or not texto:
                continue
            a, b = max(0, inicio-pos), min(len(texto), fin-pos)
            actual = nodos[i].firstChild
            actual.data = actual.data[:a] + (campos[coincidencia[1]] if primero else '') + actual.data[b:]
            nodos[i].setAttribute('xml:space', 'preserve')
            primero = False


def renderizar_docx(campos):
    """Replace text across Word runs without rebuilding the letterhead or layout."""
    validar_campos(campos)
    original = original_verificado()
    if set(PATRON.findall(texto_documento(original))) != CAMPOS:
        raise ValidationError('MUTUO_CONTRATO_DE_CAMPOS_CAMBIO')
    salida = BytesIO()
    with ZipFile(BytesIO(original)) as fuente, ZipFile(salida, 'w') as destino:
        for entrada in fuente.infolist():
            contenido = fuente.read(entrada.filename)
            if entrada.filename == 'word/document.xml':
                dom = minidom.parseString(contenido)
                for parrafo in dom.getElementsByTagName('w:p'):
                    _sustituir_parrafo(parrafo, campos)
                contenido = dom.toxml(encoding='UTF-8')
            destino.writestr(entrada, contenido)
    resultado = salida.getvalue()
    if '{{' in texto_documento(resultado) or '}}' in texto_documento(resultado):
        raise ValidationError('MUTUO_PLACEHOLDER_SIN_RESOLVER')
    return resultado


def convertir_pdf(docx):
    """Never persist a V2 PDF from an engine not homologated against the master."""
    ejecutable = getattr(settings, 'PRESTADORES_DOCX_PDF_EXECUTABLE', '')
    if not ejecutable or not Path(ejecutable).is_absolute() or not Path(ejecutable).is_file():
        raise ValidationError('MUTUO_CONVERSOR_LOCAL_NO_CONFIGURADO')
    raise ValidationError('MUTUO_CONVERSOR_VISUAL_NO_HOMOLOGADO')


def convertir_pdf_ensayo(docx, ejecutable):
    """Render synthetic inputs offline. Not the contractual storage path."""
    if not Path(ejecutable).is_absolute() or not Path(ejecutable).is_file():
        raise ValidationError('MUTUO_CONVERSOR_LOCAL_NO_CONFIGURADO')
    with TemporaryDirectory(prefix='mutuo-') as temporal:
        carpeta = Path(temporal)
        (carpeta / 'documento.docx').write_bytes(docx)
        try:
            subprocess.run([str(ejecutable), '-env:UserInstallation=' + (carpeta / 'perfil').as_uri(),
                            '--headless', '--norestore', '--convert-to', 'pdf:writer_pdf_Export', '--outdir', str(carpeta),
                            str(carpeta / 'documento.docx')], check=True, timeout=90,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            pdf = (carpeta / 'documento.pdf').read_bytes()
        except (OSError, subprocess.SubprocessError):
            raise ValidationError('MUTUO_CONVERSION_LOCAL_FALLIDA') from None
    if not pdf.startswith(b'%PDF-'):
        raise ValidationError('MUTUO_PDF_INVALIDO')
    return pdf


def conciliar_plan(formalizacion):
    """Read the authorized snapshot and return the Core's undated financial plan."""
    from gestion_creditos.services.condiciones_financieras import generar_plan_financiero, validar_paridad_componentes

    origen = formalizacion.origen_credito_prestador
    if (origen.credito_id != formalizacion.credito_id
            or origen.credito_libranza_id != formalizacion.credito_libranza_id):
        raise ValidationError('MUTUO_EXPEDIENTE_FINANCIERO_NO_COINCIDE')
    componentes = origen.componentes_financieros()
    credito = formalizacion.credito
    comparaciones = (
        (credito.monto_aprobado, componentes.monto_base),
        (credito.valor_cuota, componentes.cuota_aprobada),
        (credito.plazo, componentes.plazo),
        (credito.tasa_interes, componentes.tasa_mensual),
        (credito.comision, componentes.comision),
        (credito.iva_comision, componentes.iva),
        (credito.total_a_pagar, componentes.total_a_pagar),
    )
    if any(actual is None or actual != esperado for actual, esperado in comparaciones):
        raise ValidationError('MUTUO_EXPEDIENTE_FINANCIERO_NO_COINCIDE')
    plan = tuple(generar_plan_financiero(componentes))
    validar_paridad_componentes(componentes, plan)
    return componentes, plan


def conciliar_finanzas(formalizacion):
    return conciliar_plan(formalizacion)[0]


def fuentes_cuentas(formalizacion):
    """Keep recipient and collection accounts separate; extraction is not validation."""
    detalle = formalizacion.credito_libranza
    extraido = detalle.certificado_bancario_metadata or {}
    acreedor = getattr(settings, 'PRESTADORES_MUTUO_ACREEDOR', {})
    return {
        'desembolso_deudor': {
            'valor_extraido': extraido.get('numero_cuenta'),
            'fuente': 'CreditoLibranza.certificado_bancario_metadata',
            'verificado': False,
        },
        'recaudo_acreedor': {
            'valor_configurado': acreedor.get('cuenta_abono'),
            'fuente': 'PRESTADORES_MUTUO_ACREEDOR.cuenta_abono',
        },
        'marcador_compartido_resuelto': False,
    }


def validar_oferta_documental(formalizacion, componentes):
    """Check the persisted origin, approval and data version without evaluating again."""
    from contractors.models import AprobacionInternaPrestador
    from contractors.services.evaluacion_versionado import construir_version_datos

    origen = formalizacion.origen_credito_prestador
    gate = AprobacionInternaPrestador.objects.select_related('solicitud', 'auditoria_predecision').get(pk=origen.gate_id)
    version_actual, _ = construir_version_datos(gate.solicitud)
    detalle = formalizacion.credito_libranza
    if (not detalle.es_prestador_servicios or gate.version_datos != origen.gate_version
            or version_actual != gate.version_datos or formalizacion.version_origen != origen.gate_version
            or gate.auditoria_predecision.version_datos != gate.version_datos
            or gate.estado != 'APROBADA_PARA_ORIGINAR'
            or gate.version_configuracion_financiera != componentes.version_configuracion
            or gate.version_politica != componentes.version_politica
            or gate.monto_autorizado != componentes.monto_base
            or gate.plazo_autorizado != componentes.plazo
            or gate.tasa_mensual_snapshot != componentes.tasa_mensual):
        raise ValidationError('MUTUO_EXPEDIENTE_FINANCIERO_NO_COINCIDE')
    return gate


def _proyectar_campos(formalizacion):
    """Project only persisted, verified sources. Missing sources remain missing."""
    componentes = conciliar_finanzas(formalizacion)
    gate = validar_oferta_documental(formalizacion, componentes)
    return _campos_de_oferta(formalizacion, componentes, gate)


def _campos_de_oferta(formalizacion, componentes, gate):
    from contractors.services.ingreso_neto import obtener_ingreso_neto_vigente
    from gestion_creditos.services.pagare_utils import formatear_cop
    from gestion_creditos.services.pagare_service import identidad_acreedor_documental

    detalle = formalizacion.credito_libranza
    ingreso = obtener_ingreso_neto_vigente(gate.solicitud)
    if ingreso is None:
        raise ValidationError('MUTUO_INGRESO_DOCUMENTAL_NO_VIGENTE')
    empresa = detalle.empresa
    acreedor = getattr(settings, 'PRESTADORES_MUTUO_ACREEDOR', {})
    campos = {k: None for k in CAMPOS}
    identidad = identidad_acreedor_documental()
    campos.update(mutuante_nombre=identidad['nombre'], mutuante_nit=identidad['nit'])
    campos.update({k: acreedor.get(k) for k in ('mutuante_ciudad', 'mutuante_representante', 'runeol_registro')})
    # Reuse institutional settings already supported by the document service,
    # but never its placeholder defaults or a company city as debtor residence.
    campos['mutuante_ciudad'] = campos['mutuante_ciudad'] or getattr(settings, 'APROBADO_DOMICILIO', None)
    campos['mutuante_representante'] = campos['mutuante_representante'] or getattr(settings, 'APROBADO_REPRESENTANTE_LEGAL', None)
    # The authorized base is available in the plan, not evidence of actual receipt.
    campos.update(mutuario_nombre=detalle.nombre_completo, mutuario_documento=detalle.cedula,
        tipo_vinculo=detalle.tipo_contrato, empresa_contratante=empresa.nombre,
        empresa_nombre=empresa.nombre, empresa_nit=empresa.nit,
        empresa_representante=empresa.representante_legal, empresa_ciudad=empresa.ciudad,
        cargo=detalle.cargo_actividad_contractual, direccion=detalle.direccion,
        telefono=detalle.telefono, correo=detalle.correo_electronico,
        ingreso_neto=formatear_cop(ingreso.monto),
        tasa_interes=format(componentes.tasa_mensual, '.4f'),
        numero_cuotas=str(componentes.plazo), valor_cuota=formatear_cop(componentes.cuota_aprobada),
        firma_mutuario='')
    return campos


def construir_campos(formalizacion):
    campos = _proyectar_campos(formalizacion)
    faltantes = sorted(k for k, v in campos.items() if k != 'firma_mutuario' and not v)
    if faltantes:
        raise ValidationError('MUTUO_FUENTES_NO_ACREDITADAS:' + ','.join(faltantes))
    validar_campos(campos)
    return campos


def validar_envio(formalizacion):
    from contractors.services.mutuo_revision_texto import VERSION_REVISION

    pagare = formalizacion.pagare
    evidencias = getattr(pagare, 'evidencias', None)
    if (pagare.version_plantilla == VERSION_REVISION
            or isinstance(evidencias, dict) and evidencias.get('documento_version') == VERSION_REVISION):
        raise ValidationError('MUTUO_V2_BORRADOR_NO_AUTORIZADO_PARA_FIRMA')
    if pagare.version_plantilla == VERSION:
        # The approved text acknowledges receipt before the current transfer gate,
        # and requires a separate promissory note and approved payment-plan annex.
        raise ValidationError('MUTUO_PAQUETE_Y_SECUENCIA_DESEMBOLSO_PENDIENTES')


def generar_mutuo(formalizacion, usuario_creador=None):
    """Use the existing document relation; never replace an older version."""
    from django.core.files.base import ContentFile
    from django.db import transaction
    from contractors.models import FormalizacionCreditoPrestador
    from gestion_creditos.models import Pagare
    from gestion_creditos.services.pagare_service import _crear_pagare_base, _fingerprint_contexto_pagare

    with transaction.atomic():
        formalizacion = FormalizacionCreditoPrestador.objects.select_for_update().get(pk=formalizacion.pk)
        campos = construir_campos(formalizacion)
        huella = _fingerprint_contexto_pagare(campos)
        snapshot = formalizacion.origen_credito_prestador.snapshot_hash
        anterior = Pagare.objects.select_for_update().filter(credito_id=formalizacion.credito_id).first()
        if anterior or formalizacion.pagare_id:
            evidencia = (anterior.evidencias or {}) if anterior else {}
            if (not anterior or anterior.pk != formalizacion.pagare_id or anterior.version_plantilla != VERSION
                    or evidencia.get('contexto_pagare_hash') != huella
                    or evidencia.get('snapshot_financiero_hash') != snapshot
                    or evidencia.get('original_sha256') != ORIGINAL_SHA256
                    or not evidencia.get('docx_sha256')):
                raise ValidationError('MUTUO_DOCUMENTO_HISTORICO_NO_SE_SOBRESCRIBE')
            try:
                with anterior.archivo_pdf.open('rb') as archivo:
                    coincide = sha256(archivo.read()).hexdigest() == anterior.hash_pdf
            except OSError:
                coincide = False
            if not coincide:
                raise ValidationError('MUTUO_PDF_CUSTODIA_NO_COINCIDE')
            return anterior
        docx = renderizar_docx(campos)
        pdf = convertir_pdf(docx)
        pagare = _crear_pagare_base(formalizacion.credito, usuario_creador)
        archivo = pagare.archivo_pdf
        archivo.save('mutuo_' + uuid4().hex + '.pdf', ContentFile(pdf), save=False)
        try:
            pagare.hash_pdf = sha256(pdf).hexdigest()
            pagare.version_plantilla = VERSION
            pagare.evidencias = {'documento_version': VERSION, 'original_sha256': ORIGINAL_SHA256,
                'docx_sha256': sha256(docx).hexdigest(), 'snapshot_financiero_hash': snapshot,
                'contexto_pagare_hash': huella, 'formalizacion_id': formalizacion.pk,
                'origen_credito_prestador_id': formalizacion.origen_credito_prestador_id,
                'version_origen': formalizacion.version_origen,
                'envio_real_habilitado': False, 'firmante': 'TITULAR_PRESTADOR'}
            pagare.save(update_fields=['archivo_pdf', 'hash_pdf', 'version_plantilla', 'evidencias'])
            formalizacion.pagare = pagare
            formalizacion.save(update_fields=['pagare', 'updated_at'])
        except Exception:
            archivo.delete(save=False)
            raise
        return pagare
