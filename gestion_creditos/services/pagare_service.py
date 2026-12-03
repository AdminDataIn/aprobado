"""
Servicio para generacion de pagares en PDF con plantilla HTML.
Incluye generacion de hash SHA-256 para trazabilidad legal.
"""

import hashlib
import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import timezone
from weasyprint import HTML

from gestion_creditos.models import Credito, Pagare
from gestion_creditos.services.libranza_rules import obtener_fecha_primera_cuota_credito
from gestion_creditos.services.tasa_service import obtener_tasa_credito
from .pagare_utils import numero_a_letras, numero_a_letras_simple, formatear_cop


# Diccionario de meses en español
MESES_ESPANOL = {
    1: 'enero', 2: 'febrero', 3: 'marzo', 4: 'abril',
    5: 'mayo', 6: 'junio', 7: 'julio', 8: 'agosto',
    9: 'septiembre', 10: 'octubre', 11: 'noviembre', 12: 'diciembre'
}

PAGARE_TEMPLATES = {
    '1.0': 'pagares/pagare_v1.0.html',
    '2.0': 'pagares/pagare_v2.0.html',
    'prestadores-1.0': 'pagares/pagare_prestadores_v1.0.html',
}


def identidad_acreedor_documental():
    return {'nombre': 'APROBADO SOLUCIONES DIGITALES SAS', 'nit': '901949137-2'}


def _fecha_en_espanol(fecha):
    """Formatea una fecha en español: 'dd de mes de yyyy'"""
    dia = fecha.day
    mes = MESES_ESPANOL.get(fecha.month, '')
    anio = fecha.year
    return f"{dia} de {mes} de {anio}"


def _mes_en_espanol(fecha):
    """Retorna el nombre del mes en español"""
    return MESES_ESPANOL.get(fecha.month, '')


def _get_pagare_template_version():
    version = str(getattr(settings, 'PAGARE_TEMPLATE_VERSION', '1.0') or '1.0').strip()
    return version if version in PAGARE_TEMPLATES else '1.0'


def _get_pagare_template_name(version):
    return PAGARE_TEMPLATES.get(version, PAGARE_TEMPLATES['1.0'])


def generar_pagare_pdf(credito, usuario_creador=None, forzar_regeneracion=False):
    """
    Genera el PDF del pagare para un credito aprobado.

    Args:
        credito (Credito): Instancia del credito
        usuario_creador (User, optional): Usuario que genera el pagare

    Returns:
        Pagare: Instancia del pagare creado con el PDF generado

    Raises:
        ValueError: Si el credito no es de tipo EMPRENDIMIENTO o LIBRANZA
    """
    lineas_permitidas = [
        Credito.LineaCredito.EMPRENDIMIENTO,
        Credito.LineaCredito.LIBRANZA,
        Credito.LineaCredito.ADELANTO_NOMINA,
    ]
    if credito.linea not in lineas_permitidas:
        raise ValueError("Solo se pueden generar pagares para creditos de EMPRENDIMIENTO, LIBRANZA o ADELANTO_NOMINA")

    estados_permitidos = [
        Credito.EstadoCredito.APROBADO_PAGADOR,
        Credito.EstadoCredito.APROBADO,
        Credito.EstadoCredito.PENDIENTE_FIRMA,
        Credito.EstadoCredito.FIRMADO,
        Credito.EstadoCredito.PENDIENTE_TRANSFERENCIA,
        Credito.EstadoCredito.ACTIVO,
    ]
    if credito.estado not in estados_permitidos:
        raise ValueError(
            "El credito debe estar en estados: "
            + ", ".join([e.label for e in estados_permitidos])
        )

    detalle = credito.detalle
    if not detalle:
        raise ValueError("El credito no tiene detalle asociado")

    pagare_existente = getattr(credito, 'pagare', None)
    pagare = pagare_existente or _crear_pagare_base(credito, usuario_creador)
    pagare_nuevo = pagare_existente is None

    try:
        version_plantilla = _get_pagare_template_version()
        contexto = _preparar_contexto_pagare(credito, detalle, pagare.numero_pagare, version_plantilla=version_plantilla)
        contexto_hash = _fingerprint_contexto_pagare(contexto)
        hash_anterior = ((pagare.evidencias or {}).get('contexto_pagare_hash') if pagare else None)

        if pagare_existente and pagare.estado in [Pagare.EstadoPagare.SENT, Pagare.EstadoPagare.SIGNED]:
            if forzar_regeneracion and hash_anterior and hash_anterior != contexto_hash:
                raise ValueError(
                    f"El pagare {pagare.numero_pagare} ya fue enviado o firmado y requiere "
                    "una remision controlada para regenerarse."
                )
            if _archivo_existe(pagare.archivo_pdf.name):
                return pagare

        if (
            pagare_existente
            and not forzar_regeneracion
            and _archivo_existe(pagare.archivo_pdf.name)
            and hash_anterior
            and hash_anterior == contexto_hash
        ):
            return pagare

        html_string = render_to_string(_get_pagare_template_name(version_plantilla), contexto)

        pdf_bytes = HTML(string=html_string).write_pdf()
        hash_pdf = hashlib.sha256(pdf_bytes).hexdigest()

        nombre_archivo = f"pagare_{pagare.numero_pagare}.pdf"
        ruta_relativa = f"pagares/{timezone.now().year}/{timezone.now().month:02d}/{nombre_archivo}"

        ruta_completa = Path(settings.MEDIA_ROOT) / ruta_relativa
        ruta_completa.parent.mkdir(parents=True, exist_ok=True)

        with open(ruta_completa, 'wb') as f:
            f.write(pdf_bytes)

        pagare.archivo_pdf.name = ruta_relativa
        pagare.hash_pdf = hash_pdf
        pagare.version_plantilla = version_plantilla
        evidencias = dict(pagare.evidencias or {})
        evidencias['contexto_pagare_hash'] = contexto_hash
        evidencias['contexto_pagare_generado_en'] = timezone.now().isoformat()
        pagare.evidencias = evidencias
        pagare.save(update_fields=['archivo_pdf', 'hash_pdf', 'version_plantilla', 'evidencias'])

        return pagare

    except Exception:
        if pagare_nuevo:
            pagare.delete()
        raise


def generar_pagare_prestador_pdf(formalizacion, usuario_creador=None):
    """Genera un unico pagare para un origen de prestador ya versionado."""
    from contractors.models import AprobacionInternaPrestador

    origen = formalizacion.origen_credito_prestador
    credito = formalizacion.credito
    detalle = formalizacion.credito_libranza
    if origen.estado != origen.Estado.COMPLETADO:
        raise ValueError('El credito de prestador no tiene una originacion completada.')
    if credito.estado not in {
        Credito.EstadoCredito.EN_REVISION,
        Credito.EstadoCredito.PENDIENTE_FIRMA,
        Credito.EstadoCredito.FIRMADO,
    }:
        raise ValueError('El credito no esta disponible para formalizacion.')
    if not detalle.es_prestador_servicios:
        raise ValueError('El detalle no corresponde a un prestador de servicios.')

    gate = AprobacionInternaPrestador.objects.select_related('solicitud').get(
        pk=origen.gate_id
    )
    if gate.estado != AprobacionInternaPrestador.Estado.APROBADA_PARA_ORIGINAR:
        raise ValueError('La aprobacion interna ya no habilita la formalizacion.')
    if gate.version_datos != origen.gate_version:
        raise ValueError('La version aprobada no coincide con el credito originado.')
    if Decimal(str(credito.monto_aprobado or 0)) != Decimal(str(gate.monto_autorizado)):
        raise ValueError('El monto originado no coincide con el monto autorizado.')
    if int(credito.plazo or 0) != int(gate.plazo_autorizado):
        raise ValueError('El plazo originado no coincide con el plazo autorizado.')
    if Decimal(str(credito.tasa_interes or 0)) != Decimal(str(gate.tasa_mensual_snapshot)):
        raise ValueError('La tasa originada no coincide con la tasa autorizada.')

    from contractors.services.documento_mutuo import VERSION, generar_mutuo
    version_documental = getattr(settings, 'PRESTADORES_DOCUMENT_VERSION', 'prestadores-1.0')
    if version_documental == VERSION:
        return generar_mutuo(formalizacion, usuario_creador=usuario_creador)
    if version_documental != 'prestadores-1.0':
        raise ValueError('Version documental Prestadores no registrada.')

    pagare = formalizacion.pagare or getattr(credito, 'pagare', None)
    if pagare is None:
        pagare = _crear_pagare_base(credito, usuario_creador)
    elif pagare.estado in {Pagare.EstadoPagare.SENT, Pagare.EstadoPagare.SIGNED}:
        return pagare

    fecha_documento = timezone.localdate()
    ciudad = _resolver_ciudad_firma(credito, detalle)
    contexto = {
        'numero_pagare': pagare.numero_pagare,
        'fecha_documento': _fecha_en_espanol(fecha_documento),
        'ciudad_firma': ciudad,
        'nombre_prestador': detalle.nombre_completo,
        'tipo_documento': detalle.tipo_documento or 'CC',
        'numero_documento': detalle.cedula,
        'direccion': detalle.direccion,
        'telefono': detalle.telefono,
        'correo': detalle.correo_electronico,
        'empresa_contratante': detalle.empresa.nombre,
        'cargo_actividad': detalle.cargo_actividad_contractual,
        'tipo_contrato': detalle.tipo_contrato,
        'fecha_inicio_contrato': detalle.fecha_inicio_contrato,
        'fecha_fin_contrato': detalle.fecha_fin_contrato,
        'valor_total_contrato': formatear_cop(detalle.valor_total_contrato or 0),
        'valor_pendiente_contrato': formatear_cop(detalle.valor_pendiente_contrato or 0),
        'monto_credito': formatear_cop(credito.monto_aprobado),
        'monto_credito_letras': numero_a_letras(credito.monto_aprobado),
        'plazo_meses': credito.plazo,
        'tasa_mensual': f'{Decimal(str(credito.tasa_interes)):.4f}',
        'version_origen': origen.gate_version,
    }
    contexto_hash = _fingerprint_contexto_pagare(contexto)
    hash_anterior = (pagare.evidencias or {}).get('contexto_pagare_hash')
    if hash_anterior and hash_anterior != contexto_hash:
        raise ValueError('El pagare existente fue generado con otro expediente autorizado.')
    if hash_anterior == contexto_hash and _archivo_existe(pagare.archivo_pdf.name):
        if formalizacion.pagare_id != pagare.id:
            formalizacion.pagare = pagare
            formalizacion.save(update_fields=['pagare', 'updated_at'])
        return pagare

    html_string = render_to_string(PAGARE_TEMPLATES['prestadores-1.0'], contexto)
    pdf_bytes = HTML(string=html_string).write_pdf()
    ruta_relativa = (
        f'pagares/{timezone.now().year}/{timezone.now().month:02d}/'
        f'pagare_{pagare.numero_pagare}.pdf'
    )
    ruta_completa = Path(settings.MEDIA_ROOT) / ruta_relativa
    ruta_completa.parent.mkdir(parents=True, exist_ok=True)
    ruta_completa.write_bytes(pdf_bytes)

    pagare.archivo_pdf.name = ruta_relativa
    pagare.hash_pdf = hashlib.sha256(pdf_bytes).hexdigest()
    pagare.version_plantilla = 'prestadores-1.0'
    pagare.evidencias = {
        'contexto_pagare_hash': contexto_hash,
        'formalizacion_id': formalizacion.id,
        'origen_credito_prestador_id': origen.id,
        'version_origen': origen.gate_version,
    }
    pagare.save(update_fields=[
        'archivo_pdf', 'hash_pdf', 'version_plantilla', 'evidencias'
    ])
    formalizacion.pagare = pagare
    formalizacion.save(update_fields=['pagare', 'updated_at'])
    return pagare


def _archivo_existe(ruta_relativa):
    if not ruta_relativa:
        return False
    return (Path(settings.MEDIA_ROOT) / ruta_relativa).exists()


def _fingerprint_contexto_pagare(contexto):
    payload = json.dumps(contexto, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _crear_pagare_base(credito, usuario_creador=None):
    nombre_archivo = f"pagare_pendiente_{uuid4().hex}.pdf"
    ruta_relativa = f"pagares/{timezone.now().year}/{timezone.now().month:02d}/{nombre_archivo}"

    return Pagare.objects.create(
        credito=credito,
        estado=Pagare.EstadoPagare.CREATED,
        version_plantilla='1.0',
        archivo_pdf=ruta_relativa,
        creado_por=usuario_creador,
    )


def _preparar_contexto_pagare(credito, detalle, numero_pagare, version_plantilla=None):
    """
    Prepara el contexto de datos para renderizar la plantilla del pagare.
    """
    tasa_interes = _obtener_tasa_interes(credito)
    tasa_mensual = tasa_interes / Decimal('100') if tasa_interes else Decimal('0.00')

    usuario = credito.usuario
    if credito.linea == Credito.LineaCredito.LIBRANZA:
        nombre_deudor = detalle.nombre_completo or f"{usuario.first_name} {usuario.last_name}".strip() or usuario.username
        cedula_deudor = detalle.cedula or "NO REGISTRADA"
        telefono_deudor = detalle.telefono or usuario.email
        direccion_deudor = detalle.direccion or "NO REGISTRADA"
        email_deudor = detalle.correo_electronico or usuario.email
    elif credito.linea == Credito.LineaCredito.ADELANTO_NOMINA:
        vinculo = detalle.vinculo_laboral
        nombre_deudor = vinculo.nombre_empleado or f"{usuario.first_name} {usuario.last_name}".strip() or usuario.username
        cedula_deudor = vinculo.documento_empleado or "NO REGISTRADA"
        telefono_deudor = vinculo.telefono_empleado or usuario.email
        direccion_deudor = "NO REGISTRADA"
        email_deudor = vinculo.correo_empleado or usuario.email
    else:
        nombre_deudor = detalle.nombre or f"{usuario.first_name} {usuario.last_name}".strip() or usuario.username
        cedula_deudor = detalle.numero_cedula or "NO REGISTRADA"
        telefono_deudor = detalle.celular_wh or usuario.email
        direccion_deudor = detalle.direccion or "NO REGISTRADA"
        email_deudor = usuario.email

    identidad_acreedor = identidad_acreedor_documental()
    nombre_acreedor = identidad_acreedor['nombre']
    nit_acreedor = identidad_acreedor['nit']

    monto_base = credito.monto_aprobado or credito.monto_solicitado or Decimal('0.00')
    comision = credito.comision if credito.comision is not None else (monto_base * Decimal('0.10'))
    iva_comision = credito.iva_comision if credito.iva_comision is not None else (comision * Decimal('0.19'))
    capital_financiado = monto_base + comision + iva_comision

    valor_cuota = credito.valor_cuota
    if not valor_cuota:
        valor_cuota = _calcular_valor_cuota(capital_financiado, tasa_mensual, credito.plazo or 0)
    else:
        valor_cuota = Decimal(str(valor_cuota)).quantize(Decimal('0.01'))

    fecha_firma = timezone.localdate()
    fecha_expedicion = _fecha_en_espanol(fecha_firma)
    fecha_primer_pago = credito.fecha_proximo_pago or obtener_fecha_primera_cuota_credito(credito, fecha_firma)
    fecha_vencimiento = _calcular_fecha_vencimiento(fecha_primer_pago, credito.plazo or 0)

    plazo_cuotas = credito.plazo or 0
    plazo_cuotas_letras = numero_a_letras_simple(plazo_cuotas) if plazo_cuotas else "cero"
    periodicidad = "mensuales"

    ciudad_deudor = _resolver_ciudad_firma(credito, detalle)
    ciudad_visible = ciudad_deudor or '________________'
    lugar_expedicion = ciudad_visible
    lugar_pago = ciudad_visible

    # Calcular otros conceptos (comision + IVA)
    otros_conceptos = (comision or Decimal('0.00')) + (iva_comision or Decimal('0.00'))

    # Calcular intereses totales
    valor_total_pagar = valor_cuota * Decimal(str(plazo_cuotas))
    intereses_totales = valor_total_pagar - capital_financiado
    if intereses_totales < 0:
        intereses_totales = Decimal('0.00')

    # Fecha actual en partes (en español).
    # Se pasan como string para evitar localización numérica ("2.026").
    dia_actual = str(fecha_firma.day)
    mes_actual = _mes_en_espanol(fecha_firma)
    anio_actual = str(fecha_firma.year)
    fecha_firma_texto = _fecha_en_espanol(fecha_firma)
    modalidad_descuento = _resolver_modalidad_descuento(credito)
    tipo_documento_deudor = getattr(detalle, 'tipo_documento', '') or 'C.C.'
    representante_legal = getattr(settings, 'APROBADO_REPRESENTANTE_LEGAL', '') or 'Representante legal'
    version_plantilla = version_plantilla or _get_pagare_template_version()
    membrete_path = Path(settings.BASE_DIR) / 'static' / 'images' / 'membrete_aprobado.jpg'

    return {
        'numero_pagare': numero_pagare,
        'deudor_nombres': nombre_deudor,
        'ciudad_domicilio': ciudad_deudor,
        'ciudad_domicilio_visible': ciudad_visible,
        'tipo_documento_deudor': tipo_documento_deudor,
        'cedula_deudor': cedula_deudor,
        'telefono_deudor': telefono_deudor,
        'direccion_deudor': direccion_deudor,
        'email_deudor': email_deudor,
        'acreedor_nombre': nombre_acreedor,
        'acreedor_detalle': f"(NIT {nit_acreedor})",
        'beneficiario_razon_social': nombre_acreedor,
        'beneficiario_nit': nit_acreedor,
        'beneficiario_representante_legal': representante_legal,
        'beneficiario_domicilio': getattr(settings, 'APROBADO_DOMICILIO', '') or '________________',
        'capital_valor': formatear_cop(monto_base),
        'intereses_valor': formatear_cop(intereses_totales),
        'otros_conceptos_valor': formatear_cop(otros_conceptos) if otros_conceptos > 0 else '',
        'monto_numeros': formatear_cop(monto_base),
        'monto_letras': numero_a_letras(monto_base),
        'valor_cuota': formatear_cop(valor_cuota),
        'tasa_interes': f"{tasa_interes:.2f}",
        'fecha_expedicion': fecha_expedicion,
        'fecha_vencimiento': _fecha_en_espanol(fecha_vencimiento),
        'fecha_primer_pago': _fecha_en_espanol(fecha_primer_pago),
        'fecha_ultimo_pago': _fecha_en_espanol(fecha_vencimiento),
        'fecha_firma_texto': fecha_firma_texto,
        'lugar_expedicion': lugar_expedicion,
        'lugar_pago': lugar_pago,
        'ciudad_firma': ciudad_deudor,
        'ciudad_firma_visible': ciudad_visible,
        'plazo_cuotas': plazo_cuotas,
        'plazo_cuotas_letras': plazo_cuotas_letras,
        'periodicidad': periodicidad,
        'modalidad_descuento': modalidad_descuento,
        'pagare_template_version': version_plantilla,
        'membrete_url': membrete_path.as_uri() if membrete_path.exists() else '',
        # Fechas en partes (en español)
        # Para el texto inicial del pagaré usamos fecha de suscripción.
        # Esto alinea ambas páginas con la fecha real de firma del documento.
        'dia_pago': dia_actual,
        'mes_pago': mes_actual,
        'anio_pago': anio_actual,
        'dia_firma': dia_actual,
        'mes_firma': mes_actual,
        'anio_firma': anio_actual,
    }


def _resolver_ciudad_firma(credito, detalle):
    candidatos = []

    if credito.linea == Credito.LineaCredito.LIBRANZA:
        empresa = getattr(detalle, 'empresa', None)
        candidatos.extend([
            getattr(detalle, 'ciudad', ''),
            getattr(detalle, 'ciudad_residencia', ''),
            getattr(detalle, 'ciudad_expedicion', ''),
            getattr(empresa, 'ciudad', ''),
            getattr(empresa, 'municipio', ''),
        ])
    elif credito.linea == Credito.LineaCredito.ADELANTO_NOMINA:
        vinculo = getattr(detalle, 'vinculo_laboral', None)
        empresa = getattr(vinculo, 'empresa', None)
        candidatos.extend([
            getattr(vinculo, 'ciudad', ''),
            getattr(vinculo, 'ciudad_residencia', ''),
            getattr(empresa, 'ciudad', ''),
            getattr(empresa, 'municipio', ''),
        ])
    else:
        candidatos.extend([
            getattr(detalle, 'ciudad', ''),
            getattr(detalle, 'ciudad_residencia', ''),
            getattr(detalle, 'ciudad_expedicion', ''),
        ])

    for candidato in candidatos:
        ciudad = str(candidato or '').strip()
        if ciudad:
            return ciudad
    return ''


def _resolver_modalidad_descuento(credito):
    if credito.linea == Credito.LineaCredito.LIBRANZA:
        return 'Descuento por libranza autorizado al pagador'
    if credito.linea == Credito.LineaCredito.ADELANTO_NOMINA:
        return 'Descuento por adelanto de nomina autorizado al pagador'
    return 'Pago directo del deudor'


def _obtener_tasa_interes(credito):
    if credito.tasa_interes is not None:
        return Decimal(str(credito.tasa_interes))
    return obtener_tasa_credito(credito.linea)


def _calcular_valor_cuota(capital_financiado, tasa_mensual, plazo_cuotas):
    if not plazo_cuotas:
        return Decimal('0.00')

    if tasa_mensual <= 0:
        return (capital_financiado / plazo_cuotas).quantize(Decimal('0.01'))

    factor = (tasa_mensual * (1 + tasa_mensual) ** plazo_cuotas) / (((1 + tasa_mensual) ** plazo_cuotas) - 1)
    cuota = capital_financiado * factor
    return cuota.quantize(Decimal('0.01'))


def _calcular_fecha_vencimiento(fecha_primer_pago, plazo_cuotas):
    """
    Calcula la fecha de vencimiento final basandose en el primer pago y el plazo.
    """
    if plazo_cuotas <= 1:
        return fecha_primer_pago

    from dateutil.relativedelta import relativedelta
    meses_totales = plazo_cuotas - 1
    return fecha_primer_pago + relativedelta(months=meses_totales)


def calcular_hash_pdf(archivo_pdf):
    """
    Calcula el hash SHA-256 de un archivo PDF existente.
    """
    sha256_hash = hashlib.sha256()
    archivo_pdf.seek(0)
    for byte_block in iter(lambda: archivo_pdf.read(4096), b""):
        sha256_hash.update(byte_block)
    archivo_pdf.seek(0)
    return sha256_hash.hexdigest()
