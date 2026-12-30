from dataclasses import dataclass, replace
from datetime import timedelta
import hashlib

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from contractors.datacredito.enriquecidos import VERSION_INDICATIVA
from contractors.models import ContractorApplication, PredecisionPrestadorAudit, TimelinePrestador
from contractors.score.politica import PoliticaScoreNoDisponible, obtener_politica_score_activa
from contractors.services.datacredito_evaluacion import (
    FORZAR_CONSULTA,
    REUTILIZAR_SI_VIGENTE,
    VERSION_FINGERPRINT,
    VERSION_NORMALIZADOR,
    _validar_modo,
    construir_fingerprint_datacredito,
    evidencia_uso_snapshot,
    obtener_evaluacion_datacredito_prestador,
)
from contractors.services.autorizacion_datacredito import obtener_autorizacion_datacredito_vigente
from contractors.services.capacidad_contractual import simular_credito_prestador_informativo
from contractors.services.centrales_riesgo import obtener_evaluacion_centrales_prestador
from contractors.services.endeudamiento import calcular_carga_financiera_prestador
from contractors.services.evaluacion_timeline import registrar_evento_timeline_prestador
from contractors.services.evaluacion_versionado import (
    construir_clave_idempotencia,
    construir_version_datos,
)
from contractors.services.predecision import evaluar_predecision_formal_prestador
from integrations.models import ConsultaDatacreditoSnapshot
from integrations.datacredito.settings import obtener_configuracion_datacredito


MODO_EVALUACION_FORMAL = 'FORMAL_READ_ONLY_V2'
VERSION_SIN_POLITICA = 'politica_no_configurada'
VERSION_SCORE_SIN_POLITICA = 'score_no_configurado'


@dataclass(frozen=True)
class ResultadoEvaluacionFormalPrestador:
    auditoria: PredecisionPrestadorAudit
    reutilizada: bool = False
    en_proceso: bool = False
    requiere_reconfirmacion: bool = False
    decision_definitiva: str | None = None


def evaluar_solicitud_prestador(
    solicitud,
    solicitado_por=None,
    modo_datacredito=REUTILIZAR_SI_VIGENTE,
    justificacion=None,
    nuevo_intento=False,
    inicio_operacion=None,
    contexto_esperado=None,
    reserva_operativa=None,
):
    inicio_operacion = inicio_operacion or timezone.now()
    _validar_actor(solicitado_por)
    _validar_modo(modo_datacredito, solicitado_por, justificacion)
    try:
        from contractors.services.politica_ingreso_publicacion import obtener_politica_para_solicitud
        politica = obtener_politica_para_solicitud(solicitud)
        version_politica = politica.version_politica if politica else VERSION_SIN_POLITICA
        version_score = politica.version_score if politica else VERSION_SCORE_SIN_POLITICA
    except PoliticaScoreNoDisponible as exc:
        politica = None
        version_politica = VERSION_SIN_POLITICA
        version_score = VERSION_SCORE_SIN_POLITICA
        error_politica = str(exc)
    else:
        error_politica = '' if politica else 'No existe una politica de score activa y vigente.'

    configuracion_financiera = (
        politica.configuracion_financiera if politica and politica.configuracion_financiera_id else None
    )
    version_configuracion_financiera = (
        configuracion_financiera.version if configuracion_financiera else ''
    )

    inicio = _iniciar_evaluacion(
        solicitud=solicitud,
        usuario=solicitado_por,
        version_politica=version_politica,
        version_score=version_score,
        configuracion_financiera=configuracion_financiera,
        version_configuracion_financiera=version_configuracion_financiera,
        modo_datacredito=modo_datacredito,
        nuevo_intento=nuevo_intento,
        inicio_operacion=inicio_operacion,
        contexto_esperado=contexto_esperado,
        reserva_operativa=reserva_operativa,
        servicios_consulta=(
            tuple(servicio for servicio, aplica in (
                ('decisor', politica.requiere_midecisor or (politica.peso_midecisor or 0) > 0),
                ('historial', politica.requiere_hdcplus or (politica.peso_hdcplus or 0) > 0),
            ) if aplica) if politica and politica.usa_fuentes_duales else None
        ),
    )
    if inicio.reutilizada or inicio.en_proceso:
        if inicio.reutilizada:
            _crear_revisiones_operativas(inicio.auditoria, solicitado_por)
        return _integrar_decision_final(inicio, solicitado_por)

    auditoria = inicio.auditoria
    if inicio.requiere_reconfirmacion:
        return _finalizar_sin_decision(
            auditoria, resultado=PredecisionPrestadorAudit.Resultado.NO_EVALUABLE,
            razones=('Fuentes vencidas; requiere revision o reconsulta manual autorizada.',),
            error_codigo='fuentes_evaluacion_vencidas', usuario=solicitado_por,
        )
    if politica is None:
        return _finalizar_sin_decision(
            auditoria,
            resultado=PredecisionPrestadorAudit.Resultado.NO_EVALUABLE,
            razones=(error_politica,),
            error_codigo='politica_score_no_disponible',
            usuario=solicitado_por,
        )

    try:
        # Esta llamada puede hacer HTTP. Debe permanecer fuera de transaction.atomic.
        if politica.usa_fuentes_duales:
            centrales = obtener_evaluacion_centrales_prestador(
                solicitud,
                politica=politica,
                modo=modo_datacredito,
                solicitado_por=solicitado_por,
                justificacion=justificacion,
            )
            datacredito = None
            predecision = evaluar_predecision_formal_prestador(
                solicitud=solicitud,
                politica=politica,
                centrales=centrales,
            )
        else:
            datacredito = obtener_evaluacion_datacredito_prestador(
                solicitud,
                modo=modo_datacredito,
                solicitado_por=solicitado_por,
                justificacion=justificacion,
            )
            centrales = None
            predecision = evaluar_predecision_formal_prestador(
                solicitud=solicitud,
                politica=politica,
                datacredito=datacredito,
            )
    except Exception as exc:  # El detalle tecnico no se persiste ni se expone.
        return _finalizar_sin_decision(
            auditoria,
            resultado=PredecisionPrestadorAudit.Resultado.ERROR_CONTROLADO,
            razones=('La evaluacion no pudo completarse por un error controlado.',),
            error_codigo=type(exc).__name__[:80],
            usuario=solicitado_por,
            estado_ejecucion=PredecisionPrestadorAudit.EstadoEjecucion.ERROR_CONTROLADO,
        )

    resultado = _finalizar_evaluacion(
        auditoria=auditoria,
        predecision=predecision,
        datacredito=datacredito,
        centrales=centrales,
        politica=politica,
        usuario=solicitado_por,
    )
    return _integrar_decision_final(resultado, solicitado_por)


def _integrar_decision_final(resultado, actor):
    from contractors.politica_decision import VERSION_POLITICA
    if (actor is not None and not resultado.en_proceso
            and resultado.auditoria.version_politica == VERSION_POLITICA):
        from contractors.services.decision_definitiva import decidir_solicitud_prestador
        decision = decidir_solicitud_prestador(resultado.auditoria, actor=actor)
        return replace(resultado, decision_definitiva=decision.resultado)
    return resultado


@transaction.atomic
def _iniciar_evaluacion(
    *, solicitud, usuario, version_politica, version_score, configuracion_financiera,
    version_configuracion_financiera, modo_datacredito,
    nuevo_intento=False, inicio_operacion=None,
    servicios_consulta=None,
    contexto_esperado=None,
    reserva_operativa=None,
):
    inicio_operacion = inicio_operacion or timezone.now()
    from contractors.services.archivo_solicitud import bloquear_solicitud_activa
    solicitud_bloqueada = bloquear_solicitud_activa(solicitud.pk)
    from contractors.services.politica_ingreso_publicacion import obtener_politica_para_solicitud
    efectiva = obtener_politica_para_solicitud(solicitud_bloqueada)
    if efectiva is not None and efectiva.version_politica != version_politica:
        raise ValidationError('La politica de la solicitud cambio antes de reservar la evaluacion.')
    version_datos, snapshot_entrada = construir_version_datos(solicitud_bloqueada)
    contexto = _contexto_consulta(solicitud_bloqueada, servicios_consulta)
    if reserva_operativa is not None:
        from contractors.models import EvaluacionPrestadorJob
        job = EvaluacionPrestadorJob.objects.select_for_update().get(pk=reserva_operativa[0])
        if (job.solicitud_id != solicitud_bloqueada.pk or job.actor_id != getattr(usuario, 'pk', None)
                or job.estado != job.Estado.EN_EJECUCION or job.generacion != reserva_operativa[1]
                or not job.lease_hasta or job.lease_hasta <= timezone.now()
                or job.contexto != contexto_esperado):
            raise ValidationError('La reserva operativa de la evaluacion no esta vigente.')
    if contexto_esperado is not None:
        from django.contrib.auth import get_user_model
        from contractors.services.orquestacion_evaluacion import construir_contexto_job
        actor_vigente = get_user_model().objects.get(pk=usuario.pk)
        actual = construir_contexto_job(solicitud_bloqueada, actor_vigente)
        if (actual != contexto_esperado or actual['version_datos'] != version_datos
                or actual['version_politica'] != version_politica
                or actual['version_score'] != version_score
                or actual['version_financiera'] != version_configuracion_financiera
                or actual['contexto_consulta'] != contexto):
            raise ValidationError('El contexto autorizado de la evaluacion cambio.')
    snapshot_entrada['contexto_consulta'] = contexto
    clave = construir_clave_idempotencia(
        solicitud=solicitud_bloqueada,
        version_datos=version_datos,
        version_politica=version_politica,
        version_score=version_score,
        version_configuracion_financiera=version_configuracion_financiera,
        modo_evaluacion=(
            f'{MODO_EVALUACION_FORMAL}:{modo_datacredito}'
            f':{VERSION_FINGERPRINT}:{VERSION_NORMALIZADOR}'
        ),
    )
    existente = PredecisionPrestadorAudit.objects.filter(
        solicitud=solicitud_bloqueada,
    ).filter(
        Q(clave_idempotencia=clave)
        | Q(snapshot_entrada__clave_operacion=clave)
    ).order_by('-created_at', '-pk').first()
    if existente is None:
        existente = PredecisionPrestadorAudit.objects.filter(
            solicitud=solicitud_bloqueada,
            estado_ejecucion=PredecisionPrestadorAudit.EstadoEjecucion.EN_PROCESO,
        ).order_by('-created_at', '-pk').first()
    requiere_reconfirmacion = False
    contexto_cambiado = False
    vencida = False
    if existente:
        if existente.estado_ejecucion == existente.EstadoEjecucion.EN_PROCESO:
            segundos = max(
                int(getattr(settings, 'DATACREDITO_IN_PROGRESS_MINUTES', 5) or 5) * 60,
                int(getattr(settings, 'DATACREDITO_TIMEOUT_SECONDS', 15) or 15) * 8 + 60,
            )
            if existente.iniciada_en > timezone.now() - timedelta(seconds=segundos):
                return ResultadoEvaluacionFormalPrestador(auditoria=existente, en_proceso=True)
            _finalizar_sin_decision(
                existente, resultado=PredecisionPrestadorAudit.Resultado.ERROR_CONTROLADO,
                razones=('Evaluacion interrumpida; requiere reintento manual autorizado.',),
                error_codigo='evaluacion_en_proceso_expirada', usuario=usuario,
                estado_ejecucion=PredecisionPrestadorAudit.EstadoEjecucion.ERROR_CONTROLADO,
            )
            existente.refresh_from_db()
        ids = {str(valor) for valor in (existente.snapshot_midecisor_id, existente.snapshot_hdcplus_id) if valor}
        legacy_id = (existente.snapshot_salida.get('datacredito') or {}).get('snapshot_id')
        if legacy_id:
            ids.add(str(legacy_id))
        fuentes = list(ConsultaDatacreditoSnapshot.objects.filter(pk__in=ids))
        contexto_anterior = existente.snapshot_entrada.get('contexto_consulta')
        contexto_cambiado = (
            contexto_anterior != contexto if contexto_anterior is not None
            else not _contexto_historico_compatible(existente, fuentes, contexto)
        )
        # Errors are terminal diagnostics, not usable credit sources with an extended TTL.
        vencida = (
            existente.estado_ejecucion == existente.EstadoEjecucion.COMPLETADA
            and (len(fuentes) != len(ids) or any(
                fuente.estado not in {
                    ConsultaDatacreditoSnapshot.Estado.ERROR_TRANSITORIO,
                    ConsultaDatacreditoSnapshot.Estado.ERROR_PERMANENTE,
                } and (
                    fuente.estado not in {
                        ConsultaDatacreditoSnapshot.Estado.EXITOSO,
                        ConsultaDatacreditoSnapshot.Estado.SIN_INFORMACION,
                    } or not fuente.vigente_hasta or fuente.vigente_hasta <= timezone.now()
                ) for fuente in fuentes
            ))
        )
        # A concurrent retry may already have finished while this caller waited.
        if nuevo_intento and not contexto_cambiado and (
            existente.iniciada_en >= inicio_operacion
            or (existente.finalizada_en and existente.finalizada_en >= inicio_operacion)
        ):
            return ResultadoEvaluacionFormalPrestador(auditoria=existente, reutilizada=True)
        if not nuevo_intento and not contexto_cambiado and (
            (modo_datacredito != FORZAR_CONSULTA and not vencida) or (
                existente.estado_ejecucion == existente.EstadoEjecucion.COMPLETADA and not vencida
                and existente.error_codigo != 'fuentes_evaluacion_vencidas'
                and not any(fuente.estado in {
                    ConsultaDatacreditoSnapshot.Estado.ERROR_TRANSITORIO,
                    ConsultaDatacreditoSnapshot.Estado.ERROR_PERMANENTE,
                } for fuente in fuentes)
            )
        ):
            return ResultadoEvaluacionFormalPrestador(auditoria=existente, reutilizada=True)
        # Keep the interrupted/error audit immutable on retries; root and attempt differ.
        snapshot_entrada['clave_operacion'] = clave
        clave = hashlib.sha256(f'{clave}:reintento:{existente.pk}'.encode('ascii')).hexdigest()
        requiere_reconfirmacion = vencida and modo_datacredito != FORZAR_CONSULTA
    if solicitud_bloqueada.estado not in {
        ContractorApplication.Estado.EVALUACION_PENDIENTE,
        ContractorApplication.Estado.EN_REVISION_MANUAL,
    } and not (existente and (vencida or contexto_cambiado)
               and solicitud_bloqueada.estado == ContractorApplication.Estado.EVALUACION_COMPLETADA):
        raise ValidationError('La solicitud no esta pendiente ni habilitada para reintento.')

    auditoria = PredecisionPrestadorAudit.objects.create(
        solicitud=solicitud_bloqueada,
        version_datos=version_datos,
        clave_idempotencia=clave,
        estado_ejecucion=PredecisionPrestadorAudit.EstadoEjecucion.EN_PROCESO,
        resultado=PredecisionPrestadorAudit.Resultado.NO_EVALUABLE,
        version_score=version_score,
        version_politica=version_politica,
        version_configuracion_financiera=version_configuracion_financiera,
        tasa_mensual_configuracion=(
            configuracion_financiera.tasa_mensual if configuracion_financiera else None
        ),
        monto_maximo_configuracion=(
            configuracion_financiera.monto_maximo if configuracion_financiera else None
        ),
        plazo_maximo_configuracion=(
            configuracion_financiera.plazo_maximo_meses if configuracion_financiera else None
        ),
        snapshot_entrada=snapshot_entrada,
        iniciada_en=timezone.now(),
        creada_por=usuario if getattr(usuario, 'is_authenticated', False) else None,
    )
    solicitud_bloqueada.estado = ContractorApplication.Estado.EN_EVALUACION
    solicitud_bloqueada.save(update_fields=['estado', 'updated_at'])
    registrar_evento_timeline_prestador(
        solicitud=solicitud_bloqueada,
        tipo_evento=TimelinePrestador.TipoEvento.EVALUACION_INICIADA,
        titulo='Evaluacion formal iniciada',
        descripcion='Se inicio la evaluacion read-only de la solicitud.',
        metadata={
            'auditoria_id': auditoria.id,
            'version_datos': version_datos,
            'modo_evaluacion': MODO_EVALUACION_FORMAL,
        },
        usuario=usuario,
    )
    return ResultadoEvaluacionFormalPrestador(
        auditoria=auditoria, requiere_reconfirmacion=requiere_reconfirmacion,
    )


def _contexto_consulta(solicitud, servicios=None):
    autorizacion = obtener_autorizacion_datacredito_vigente(solicitud)
    contexto = {'autorizacion_id': autorizacion.pk if autorizacion else None, 'fingerprints': {}}
    if autorizacion is not None:
        configuracion = obtener_configuracion_datacredito()
        servicios = servicios if servicios is not None else (configuracion.default_service,)
        contexto['fingerprints'] = {
            servicio: construir_fingerprint_datacredito(
                solicitud=solicitud, servicio=servicio,
                autorizacion=autorizacion, configuracion=configuracion,
            ) for servicio in servicios
        }
    return contexto


def _contexto_historico_compatible(auditoria, fuentes, contexto):
    # Legacy evidence is checked in place, never rewritten or backfilled.
    usos = auditoria.snapshot_salida.get('usos_snapshots', {})
    for fuente in fuentes:
        if contexto['fingerprints'].get(fuente.servicio) != fuente.fingerprint:
            return False
        uso = usos.get(fuente.servicio) or {}
        autorizacion_id = uso.get('autorizacion_id', fuente.autorizacion_referencia)
        if str(autorizacion_id) != str(contexto['autorizacion_id']):
            return False
    return True


def _capacidad_provisional_00(solicitud, politica, ingreso, cuotas):
    """Solo para revisión. Nunca completar variables de score ni calcular una oferta."""
    if (not ingreso or not cuotas or not solicitud.monto_solicitado
            or not solicitud.plazo_meses or not politica.cuota_ingreso_maxima):
        return None
    try:
        simulacion = simular_credito_prestador_informativo(
            monto=solicitud.monto_solicitado, plazo_meses=solicitud.plazo_meses,
            configuracion=politica.configuracion_financiera,
        )
        carga = calcular_carga_financiera_prestador(
            ingreso_contractual=ingreso.monto, cuota_existente=cuotas['vigentes'],
            otros_compromisos=cuotas['potenciales'], cuota_nueva=simulacion.cuota_mensual,
        )
        return format(carga.capacidad_disponible(politica.cuota_ingreso_maxima), 'f')
    except (ValidationError, ValueError, ArithmeticError, KeyError, TypeError):
        return None


@transaction.atomic
def _finalizar_evaluacion(
    *, auditoria, predecision, datacredito=None, centrales=None, usuario, politica=None
):
    solicitud = ContractorApplication.objects.select_for_update().get(pk=auditoria.solicitud_id)
    auditoria_bloqueada = PredecisionPrestadorAudit.objects.select_for_update().get(pk=auditoria.pk)
    if auditoria_bloqueada.estado_ejecucion != auditoria_bloqueada.EstadoEjecucion.EN_PROCESO:
        return ResultadoEvaluacionFormalPrestador(auditoria=auditoria_bloqueada, reutilizada=True)
    version_actual, _ = construir_version_datos(solicitud)
    contexto = auditoria_bloqueada.snapshot_entrada.get('contexto_consulta')
    if version_actual != auditoria_bloqueada.version_datos or (
        contexto is not None
        and contexto != _contexto_consulta(solicitud, tuple(contexto['fingerprints']))
    ):
        auditoria_bloqueada.estado_ejecucion = PredecisionPrestadorAudit.EstadoEjecucion.ERROR_CONTROLADO
        auditoria_bloqueada.resultado = PredecisionPrestadorAudit.Resultado.ERROR_CONTROLADO
        auditoria_bloqueada.razones = ['Los datos cambiaron durante la evaluacion.']
        auditoria_bloqueada.error_codigo = 'datos_modificados_durante_evaluacion'
        auditoria_bloqueada.error_etapa = 'cierre'
        auditoria_bloqueada.snapshot_salida = {
            'resultado': PredecisionPrestadorAudit.Resultado.ERROR_CONTROLADO,
            'requiere_revision_manual': True,
            'fuente': MODO_EVALUACION_FORMAL,
        }
        auditoria_bloqueada.finalizada_en = timezone.now()
        auditoria_bloqueada.save(update_fields=[
            'estado_ejecucion', 'resultado', 'razones', 'error_codigo', 'error_etapa',
            'snapshot_salida', 'finalizada_en', 'updated_at',
        ])
        solicitud.estado = ContractorApplication.Estado.EVALUACION_PENDIENTE
        solicitud.save(update_fields=['estado', 'updated_at'])
        registrar_evento_timeline_prestador(
            solicitud=solicitud,
            tipo_evento=TimelinePrestador.TipoEvento.DATOS_MODIFICADOS,
            titulo='Datos modificados durante la evaluacion',
            descripcion='El resultado fue descartado y la solicitud volvio a quedar pendiente.',
            metadata={
                'auditoria_id': auditoria_bloqueada.id,
                'resultado': auditoria_bloqueada.resultado,
                'version_datos': version_actual,
            },
            usuario=usuario,
        )
        _crear_revisiones_operativas(auditoria_bloqueada, usuario)
        return ResultadoEvaluacionFormalPrestador(auditoria=auditoria_bloqueada)

    score = predecision.score_resultado
    variables_score = score.variables_calculadas if score else {}
    auditoria_bloqueada.estado_ejecucion = (
        PredecisionPrestadorAudit.EstadoEjecucion.ERROR_CONTROLADO
        if predecision.resultado == PredecisionPrestadorAudit.Resultado.ERROR_CONTROLADO
        else PredecisionPrestadorAudit.EstadoEjecucion.COMPLETADA
    )
    auditoria_bloqueada.resultado = predecision.resultado
    auditoria_bloqueada.score = score.score_final if score else None
    auditoria_bloqueada.razones = list(predecision.razones)
    auditoria_bloqueada.alertas = list(predecision.alertas)
    auditoria_bloqueada.bloqueos = list(predecision.bloqueos)
    auditoria_bloqueada.version_calculo_ingreso = str(
        variables_score.get('version_calculo_ingreso') or ''
    )[:80]
    auditoria_bloqueada.metodo_ingreso_contractual = str(
        variables_score.get('metodo_ingreso_contractual') or ''
    )[:40]
    auditoria_bloqueada.ingreso_contractual_mensual = variables_score.get(
        'ingreso_contractual_estimado'
    )
    auditoria_bloqueada.cuota_mensual_hdc = variables_score.get(
        'obligaciones_mensuales'
    )
    auditoria_bloqueada.cuota_nueva_estimada = variables_score.get(
        'cuota_solicitada'
    )
    auditoria_bloqueada.relacion_carga_ingreso = variables_score.get(
        'relacion_cuota_ingreso'
    )
    auditoria_bloqueada.capacidad_disponible = variables_score.get(
        'capacidad_disponible'
    )
    if centrales is not None:
        auditoria_bloqueada.snapshot_salida = {
            **predecision.como_dict(),
            'centrales': centrales.como_dict_seguro(),
        }
        auditoria_bloqueada.snapshot_midecisor_id = (
            getattr(centrales.decisor, 'snapshot_id', None) or None
        )
        auditoria_bloqueada.snapshot_hdcplus_id = (
            getattr(centrales.historial, 'snapshot_id', None) or None
        )
        auditoria_bloqueada.estado_midecisor = str(
            getattr(centrales.decisor, 'estado', '') or ''
        )[:24]
        auditoria_bloqueada.estado_hdcplus = str(
            getattr(centrales.historial, 'estado', '') or ''
        )[:24]
        auditoria_bloqueada.evaluacion_centrales_completa = centrales.completa
        auditoria_bloqueada.error_codigo = '|'.join(centrales.errores)[:80]
    else:
        auditoria_bloqueada.snapshot_salida = {
            **predecision.como_dict(),
            'datacredito': _snapshot_datacredito_allowlist(datacredito),
        }
        auditoria_bloqueada.error_codigo = getattr(datacredito, 'error_codigo', '') or ''
    from contractors.services.ingreso_evaluable import resolver_ingreso_evaluable
    ingreso = None
    if politica is not None and politica.politica_ingreso_evaluable:
        ingreso = resolver_ingreso_evaluable(
            solicitud, politica, decisor=centrales.decisor if centrales else datacredito,
        )
        auditoria_bloqueada.snapshot_salida['ingreso_evaluable'] = {
            'estado': 'DETERMINADO' if ingreso else 'NO_DETERMINABLE',
            'fuente': ingreso.fuente if ingreso else 'NO_DETERMINABLE',
            'monto': format(ingreso.monto, 'f') if ingreso else None,
            'registro_id': ingreso.registro_id if ingreso else None,
            'version': ingreso.version if ingreso else None,
            'vigente_hasta': ingreso.vigente_hasta.isoformat() if ingreso and ingreso.vigente_hasta else None,
            'evidencia': ingreso.evidencia if ingreso else {},
            'requiere_validacion_documental': not ingreso or ingreso.fuente != 'MANUAL_VERIFICADA',
        }
    # Bind this evaluation to its own consent, without changing source snapshots.
    autorizacion = obtener_autorizacion_datacredito_vigente(solicitud)
    usos = {}
    hdc = None
    resultados = (centrales.decisor, centrales.historial) if centrales else (datacredito,)
    for resultado in resultados:
        if not resultado or resultado.estado not in {
            ConsultaDatacreditoSnapshot.Estado.EXITOSO,
            ConsultaDatacreditoSnapshot.Estado.SIN_INFORMACION,
        } or not resultado.snapshot_id:
            continue
        try:
            snapshot = ConsultaDatacreditoSnapshot.objects.filter(pk=resultado.snapshot_id).first()
        except (ValidationError, ValueError):
            snapshot = None
        evidencia = evidencia_uso_snapshot(snapshot, solicitud=solicitud, autorizacion=autorizacion)
        if evidencia:
            usos[snapshot.servicio] = evidencia
            if snapshot.servicio == ConsultaDatacreditoSnapshot.Servicio.HISTORIAL:
                hdc = snapshot
    auditoria_bloqueada.snapshot_salida['usos_snapshots'] = usos
    # Solo el par vigente y cotejado puede alimentar el escenario de esta revisión.
    if (centrales and centrales.fuente == VERSION_INDICATIVA and score
            and predecision.resultado == PredecisionPrestadorAudit.Resultado.REQUIERE_REVISION_MANUAL
            and auditoria_bloqueada.score is None and auditoria_bloqueada.capacidad_disponible is None
            and 'decisor' in usos and hdc and hdc.ambiente == 'uat'
            and hdc.estado == ConsultaDatacreditoSnapshot.Estado.SIN_INFORMACION
            and hdc.resultado_normalizado.get('version_normalizador') == VERSION_INDICATIVA
            and 'cuotas_proyeccion_00' in hdc.resultado_normalizado):
        if not politica.politica_ingreso_evaluable:
            ingreso = resolver_ingreso_evaluable(solicitud, politica)
        auditoria_bloqueada.snapshot_salida['capacidad_provisional_00'] = _capacidad_provisional_00(
            solicitud, politica, ingreso, hdc.resultado_normalizado['cuotas_proyeccion_00'],
        )
    auditoria_bloqueada.error_etapa = (
        'datacredito' if auditoria_bloqueada.error_codigo else ''
    )
    auditoria_bloqueada.finalizada_en = timezone.now()
    auditoria_bloqueada.save(update_fields=[
        'estado_ejecucion', 'resultado', 'score', 'razones', 'alertas', 'bloqueos',
        'snapshot_salida', 'snapshot_midecisor', 'snapshot_hdcplus',
        'estado_midecisor', 'estado_hdcplus', 'evaluacion_centrales_completa',
        'version_calculo_ingreso', 'metodo_ingreso_contractual',
        'ingreso_contractual_mensual', 'cuota_mensual_hdc',
        'cuota_nueva_estimada', 'relacion_carga_ingreso',
        'capacidad_disponible',
        'error_codigo', 'error_etapa', 'finalizada_en', 'updated_at',
    ])

    if predecision.resultado in {
        PredecisionPrestadorAudit.Resultado.PREAPROBADO_READ_ONLY,
        PredecisionPrestadorAudit.Resultado.BLOQUEADO_READ_ONLY,
    }:
        solicitud.estado = ContractorApplication.Estado.EVALUACION_COMPLETADA
    else:
        solicitud.estado = ContractorApplication.Estado.EN_REVISION_MANUAL
    solicitud.save(update_fields=['estado', 'updated_at'])
    _registrar_cierre_timeline(solicitud, auditoria_bloqueada, usuario)
    return ResultadoEvaluacionFormalPrestador(auditoria=auditoria_bloqueada)


@transaction.atomic
def _finalizar_sin_decision(
    auditoria, *, resultado, razones, error_codigo, usuario,
    estado_ejecucion=PredecisionPrestadorAudit.EstadoEjecucion.COMPLETADA,
):
    solicitud = ContractorApplication.objects.select_for_update().get(pk=auditoria.solicitud_id)
    auditoria_bloqueada = PredecisionPrestadorAudit.objects.select_for_update().get(pk=auditoria.pk)
    if auditoria_bloqueada.estado_ejecucion != auditoria_bloqueada.EstadoEjecucion.EN_PROCESO:
        return ResultadoEvaluacionFormalPrestador(auditoria=auditoria_bloqueada, reutilizada=True)
    auditoria_bloqueada.estado_ejecucion = estado_ejecucion
    auditoria_bloqueada.resultado = resultado
    auditoria_bloqueada.razones = list(razones)
    auditoria_bloqueada.error_codigo = error_codigo
    auditoria_bloqueada.error_etapa = 'politica' if error_codigo == 'politica_score_no_disponible' else 'evaluacion'
    auditoria_bloqueada.snapshot_salida = {
        'resultado': resultado,
        'requiere_revision_manual': True,
        'razones': list(razones),
        'fuente': MODO_EVALUACION_FORMAL,
    }
    auditoria_bloqueada.finalizada_en = timezone.now()
    auditoria_bloqueada.save(update_fields=[
        'estado_ejecucion', 'resultado', 'razones', 'error_codigo', 'error_etapa',
        'snapshot_salida', 'finalizada_en', 'updated_at',
    ])
    solicitud.estado = ContractorApplication.Estado.EN_REVISION_MANUAL
    solicitud.save(update_fields=['estado', 'updated_at'])
    _registrar_cierre_timeline(solicitud, auditoria_bloqueada, usuario)
    return ResultadoEvaluacionFormalPrestador(auditoria=auditoria_bloqueada)


def _registrar_cierre_timeline(solicitud, auditoria, usuario):
    registrar_evento_timeline_prestador(
        solicitud=solicitud,
        tipo_evento=TimelinePrestador.TipoEvento.EVALUACION_COMPLETADA,
        titulo='Evaluacion formal completada',
        descripcion='La evaluacion read-only fue registrada de forma auditable.',
        metadata={
            'auditoria_id': auditoria.id,
            'resultado': auditoria.resultado,
            'estado_ejecucion': auditoria.estado_ejecucion,
        },
        usuario=usuario,
    )
    if solicitud.estado == ContractorApplication.Estado.EN_REVISION_MANUAL:
        registrar_evento_timeline_prestador(
            solicitud=solicitud,
            tipo_evento=TimelinePrestador.TipoEvento.REVISION_MANUAL_REQUERIDA,
            titulo='Revision manual requerida',
            descripcion='La evaluacion no habilita avance automatico.',
            metadata={'auditoria_id': auditoria.id, 'resultado': auditoria.resultado},
            visible_cliente=True,
            usuario=usuario,
        )
    _crear_revisiones_operativas(auditoria, usuario)


def _crear_revisiones_operativas(auditoria, usuario):
    from contractors.services.revision_manual import crear_revisiones_para_auditoria
    from contractors.politica_decision import VERSION_POLITICA
    if auditoria.version_politica == VERSION_POLITICA:
        from contractors.services.decision_definitiva import consultar_decision_vigente, RECHAZADO
        decision = consultar_decision_vigente(auditoria)
        if decision and decision.resultado == RECHAZADO:
            return []

    return crear_revisiones_para_auditoria(auditoria, usuario=usuario)


def _snapshot_datacredito_allowlist(resultado):
    normalizado = getattr(resultado, 'resultado_normalizado', None)
    return {
        'estado': str(getattr(resultado, 'estado', '') or ''),
        'reutilizado': bool(getattr(resultado, 'reutilizado', False)),
        'snapshot_id': str(getattr(resultado, 'snapshot_id', '') or ''),
        'servicio': str(getattr(resultado, 'servicio', '') or ''),
        'error_codigo': str(getattr(resultado, 'error_codigo', '') or ''),
        'score_externo': getattr(normalizado, 'score_externo', None),
        'mora_severa': getattr(normalizado, 'mora_severa', None),
        'mora_maxima_dias': getattr(normalizado, 'mora_maxima_dias', None),
        'obligaciones_vigentes': getattr(normalizado, 'obligaciones_vigentes', None),
        'obligaciones_en_mora': getattr(normalizado, 'obligaciones_en_mora', None),
        'consultas_recientes': getattr(normalizado, 'consultas_recientes', None),
    }


def _validar_actor(usuario):
    if usuario is None:
        return
    if not getattr(usuario, 'is_authenticated', False):
        raise PermissionDenied('Debes iniciar sesion para ejecutar la evaluacion.')
    if (
        not usuario.is_staff
        or hasattr(usuario, 'perfil_pagador')
        or not usuario.has_perm(
            'contractors.can_evaluate_contractor_application'
        )
    ):
        raise PermissionDenied('No tienes permiso para ejecutar la evaluacion formal.')
