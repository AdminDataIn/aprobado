"""
Tareas asíncronas de Celery para el sistema de créditos.

Este módulo contiene todas las tareas que se ejecutan de forma automática:
- Marcar créditos en mora
- Enviar recordatorios de pago
- Enviar alertas de mora
- Generar reportes automáticos
"""
import logging
from celery import shared_task
from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from datetime import timedelta
from .models import Credito
from .credit_services import marcar_creditos_en_mora, gestionar_cambio_estado_credito
from .email_service import (
    enviar_recordatorio_pago,
    enviar_alerta_mora,
    enviar_notificacion_cambio_estado,
)
from .services.pagador_notifications import enviar_resumenes_pagador
from .services.mora_notifications import procesar_alertas_mora_colaborador

logger = logging.getLogger(__name__)


@shared_task(name='gestion_creditos.tasks.purgar_capturas_expiradas_task', acks_late=True, ignore_result=True)
def purgar_capturas_expiradas_task():
    from .services.captura_documental import purgar_sesiones_expiradas
    try:
        if not settings.CAPTURA_DOCUMENTAL_PURGA_AUTORIZADA:
            resumen = purgar_sesiones_expiradas(simular=True)
            registrar = logger.warning if resumen['errores'] else logger.info
            registrar('SIMULACION_PURGA_DOCUMENTAL %s', resumen)
            return resumen
        resumen = purgar_sesiones_expiradas(con_resumen=True)
    except Exception:
        # Do not let Celery log storage paths, SQL parameters or document identifiers.
        logger.error('PURGA_DOCUMENTAL_INTERRUMPIDA errores=1')
        raise RuntimeError('Purga documental interrumpida; revisar disponibilidad y configuracion.') from None
    registrar = logger.warning if resumen['errores'] else logger.info
    registrar('PURGA_DOCUMENTAL candidatos=%s purgados=%s omitidos=%s archivos_purgados=%s errores=%s',
              resumen['candidatos'], resumen['purgados'], resumen['omitidos'],
              resumen['archivos_purgados'], resumen['errores'])
    return resumen


@shared_task(name='gestion_creditos.tasks.procesar_ocr_documental_task', acks_late=True, ignore_result=True)
def procesar_ocr_documental_task(procesamiento_ocr_id):
    from .services.ocr_documental import procesar
    try:
        procesar(procesamiento_ocr_id)
    except Exception:
        # DB/worker failures remain recoverable; never let Celery log OCR/SQL PII.
        logger.error('OCR_TAREA_INTERRUMPIDA procesamiento_id=%s', procesamiento_ocr_id)


@shared_task(name='gestion_creditos.tasks.enviar_alerta_breb_interna_task', acks_late=True, ignore_result=True)
def enviar_alerta_breb_interna_task(evento_id):
    from .services.breb_notifications import enviar_alerta_interna

    return enviar_alerta_interna(evento_id)


def _debe_omitir_automatizacion_libranza(credito, setting_name):
    return (
        credito.linea == Credito.LineaCredito.LIBRANZA
        and not getattr(settings, setting_name, True)
    )


def _usa_flujo_pagador_mensual(credito):
    return credito.linea in {
        Credito.LineaCredito.LIBRANZA,
        Credito.LineaCredito.ADELANTO_NOMINA,
    }


@shared_task(name='gestion_creditos.tasks.marcar_creditos_en_mora_task')
def marcar_creditos_en_mora_task():
    """
    Tarea programada que marca automáticamente los créditos en mora.

    Se ejecuta diariamente a las 6:00 AM (configurado en celery.py).
    Busca créditos activos con fecha de pago vencida y los marca como EN_MORA.

    Returns:
        dict: Resultados de la ejecución con cantidad de créditos actualizados
    """
    logger.info("Iniciando tarea: Marcar créditos en mora")

    try:
        creditos_actualizados = marcar_creditos_en_mora()

        logger.info(
            f"Tarea completada: {creditos_actualizados} créditos marcados en mora"
        )

        return {
            'status': 'success',
            'creditos_actualizados': creditos_actualizados,
            'timestamp': timezone.now().isoformat()
        }

    except Exception as e:
        logger.error(f"Error en tarea marcar_creditos_en_mora_task: {e}")
        return {
            'status': 'error',
            'error': str(e),
            'timestamp': timezone.now().isoformat()
        }


@shared_task(name='gestion_creditos.tasks.enviar_recordatorios_pago_task')
def enviar_recordatorios_pago_task():
    """
    Tarea programada que envía recordatorios de pago a clientes.

    Se ejecuta diariamente a las 8:00 AM (configurado en celery.py).
    Envía recordatorios a clientes cuya cuota vence en 3 o 7 días.

    Returns:
        dict: Resultados con cantidad de recordatorios enviados
    """
    logger.info("Iniciando tarea: Enviar recordatorios de pago")

    try:
        hoy = timezone.now().date()
        recordatorios_enviados = 0

        # Definir días de anticipación para enviar recordatorios
        dias_recordatorio = [3, 7]  # Recordar 7 días antes y 3 días antes

        for dias in dias_recordatorio:
            fecha_objetivo = hoy + timedelta(days=dias)

            # Buscar créditos activos que vencen en esa fecha
            creditos = Credito.objects.filter(
                estado=Credito.EstadoCredito.ACTIVO,
                fecha_proximo_pago=fecha_objetivo
            ).select_related('usuario')

            for credito in creditos:
                if _usa_flujo_pagador_mensual(credito):
                    logger.info(
                        "Recordatorio legacy omitido para credito %s por flujo mensual de pagador.",
                        credito.numero_credito,
                    )
                    continue
                if _debe_omitir_automatizacion_libranza(credito, 'LIBRANZA_PAYMENT_REMINDERS_ENABLED'):
                    logger.info(
                        "Recordatorio omitido para crédito %s por configuración de Libranza.",
                        credito.numero_credito,
                    )
                    continue
                try:
                    exito = enviar_recordatorio_pago(credito, dias)
                    if exito:
                        recordatorios_enviados += 1
                        logger.info(
                            f"Recordatorio enviado a {credito.usuario.email} "
                            f"para crédito {credito.numero_credito} ({dias} días)"
                        )
                except Exception as e:
                    logger.error(
                        f"Error al enviar recordatorio para crédito "
                        f"{credito.numero_credito}: {e}"
                    )

        logger.info(f"Tarea completada: {recordatorios_enviados} recordatorios enviados")

        return {
            'status': 'success',
            'recordatorios_enviados': recordatorios_enviados,
            'timestamp': timezone.now().isoformat()
        }

    except Exception as e:
        logger.error(f"Error en tarea enviar_recordatorios_pago_task: {e}")
        return {
            'status': 'error',
            'error': str(e),
            'timestamp': timezone.now().isoformat()
        }


@shared_task(name='gestion_creditos.tasks.enviar_alertas_mora_task')
def enviar_alertas_mora_task():
    """
    Tarea programada que envía alertas a clientes con créditos en mora.

    Se ejecuta diariamente a las 9:00 AM (configurado en celery.py).
    Envía alertas escalonadas según los días de mora (1, 7, 15, 30 días).

    Returns:
        dict: Resultados con cantidad de alertas enviadas
    """
    logger.info("Iniciando tarea: Enviar alertas de mora")

    try:
        alertas_enviadas = 0

        # Buscar todos los créditos en mora
        creditos_mora = Credito.objects.filter(
            estado=Credito.EstadoCredito.EN_MORA
        ).select_related('usuario')

        for credito in creditos_mora:
            if _usa_flujo_pagador_mensual(credito):
                logger.info(
                    "Alerta legacy omitida para credito %s por flujo mensual de pagador.",
                    credito.numero_credito,
                )
                continue
            if _debe_omitir_automatizacion_libranza(credito, 'LIBRANZA_MORA_ALERTS_ENABLED'):
                logger.info(
                    "Alerta de mora omitida para crédito %s por configuración de Libranza.",
                    credito.numero_credito,
                )
                continue
            try:
                dias_mora = credito.dias_en_mora

                # Enviar alerta solo en días específicos para no saturar al cliente
                # Alertas en: día 1, 7, 15, 30 y luego cada 30 días
                if dias_mora in [1, 7, 15, 30] or (dias_mora > 30 and dias_mora % 30 == 0):
                    exito = enviar_alerta_mora(credito, dias_mora)
                    if exito:
                        alertas_enviadas += 1
                        logger.info(
                            f"Alerta de mora enviada a {credito.usuario.email} "
                            f"para crédito {credito.numero_credito} ({dias_mora} días)"
                        )

            except Exception as e:
                logger.error(
                    f"Error al enviar alerta de mora para crédito "
                    f"{credito.numero_credito}: {e}"
                )

        logger.info(f"Tarea completada: {alertas_enviadas} alertas de mora enviadas")

        return {
            'status': 'success',
            'alertas_enviadas': alertas_enviadas,
            'timestamp': timezone.now().isoformat()
        }

    except Exception as e:
        logger.error(f"Error en tarea enviar_alertas_mora_task: {e}")
        return {
            'status': 'error',
            'error': str(e),
            'timestamp': timezone.now().isoformat()
        }


@shared_task(name='gestion_creditos.tasks.enviar_notificacion_cambio_estado_async')
def enviar_notificacion_cambio_estado_async(credito_id, nuevo_estado, motivo="", *, historial_id=None):
    """
    Tarea asíncrona para enviar notificación de cambio de estado.

    Esta tarea se puede llamar desde cualquier parte del código para enviar
    emails de forma asíncrona sin bloquear la ejecución.

    Args:
        credito_id (int): ID del crédito
        nuevo_estado (str): Nuevo estado del crédito
        motivo (str): Motivo del cambio de estado

    Returns:
        dict: Resultado de la ejecución
    """
    if historial_id is not None:
        from contractors.services.aviso_estado import procesar_aviso_estado
        try:
            return {'status': procesar_aviso_estado(historial_id, credito_id, nuevo_estado)}
        except Exception:
            logger.error('Aviso Prestadores requiere conciliacion: historial=%s', historial_id)
            return {'status': 'REQUIERE_CONCILIACION'}
    try:
        credito = Credito.objects.get(id=credito_id)
        exito = enviar_notificacion_cambio_estado(credito, nuevo_estado, motivo)

        if exito:
            logger.info(
                f"Notificación de cambio de estado enviada para crédito "
                f"{credito.numero_credito}: {nuevo_estado}"
            )
            return {'status': 'success', 'credito_id': credito_id}
        else:
            logger.warning(
                f"No se pudo enviar notificación para crédito {credito.numero_credito}"
            )
            return {'status': 'failed', 'credito_id': credito_id}

    except Credito.DoesNotExist:
        logger.error(f"Crédito con ID {credito_id} no existe")
        return {'status': 'error', 'error': 'Crédito no encontrado'}
    except Exception as e:
        logger.error(f"Error al enviar notificación para crédito {credito_id}: {e}")
        return {'status': 'error', 'error': str(e)}


@shared_task(name='gestion_creditos.tasks.generar_reporte_cartera_mensual')
def generar_reporte_cartera_mensual():
    """
    Tarea programada que genera reporte mensual de cartera.

    Se ejecuta el primer día de cada mes (se puede configurar en celery.py).
    Genera estadísticas consolidadas del mes anterior.

    Returns:
        dict: Estadísticas del mes
    """
    logger.info("Iniciando tarea: Generar reporte mensual de cartera")

    try:
        hoy = timezone.now().date()
        # Obtener estadísticas del mes anterior
        primer_dia_mes_anterior = (hoy.replace(day=1) - timedelta(days=1)).replace(day=1)
        ultimo_dia_mes_anterior = hoy.replace(day=1) - timedelta(days=1)

        # Créditos desembolsados en el mes
        creditos_desembolsados = Credito.objects.filter(
            fecha_desembolso__date__gte=primer_dia_mes_anterior,
            fecha_desembolso__date__lte=ultimo_dia_mes_anterior
        ).count()

        # Créditos activos al final del mes
        creditos_activos = Credito.objects.filter(
            estado__in=[Credito.EstadoCredito.ACTIVO, Credito.EstadoCredito.EN_MORA],
            fecha_desembolso__date__lte=ultimo_dia_mes_anterior
        ).count()

        # Créditos en mora al final del mes
        creditos_mora = Credito.objects.filter(
            estado=Credito.EstadoCredito.EN_MORA,
            fecha_desembolso__date__lte=ultimo_dia_mes_anterior
        ).count()

        reporte = {
            'mes': f"{primer_dia_mes_anterior.strftime('%B %Y')}",
            'creditos_desembolsados': creditos_desembolsados,
            'creditos_activos': creditos_activos,
            'creditos_mora': creditos_mora,
            'tasa_mora': f"{(creditos_mora / creditos_activos * 100):.2f}%" if creditos_activos > 0 else "0%"
        }

        logger.info(f"Reporte mensual generado: {reporte}")

        # Aquí podrías enviar el reporte por email a los administradores
        # enviar_email_simple('admin@aprobado.com', 'Reporte Mensual', str(reporte))

        return {
            'status': 'success',
            'reporte': reporte,
            'timestamp': timezone.now().isoformat()
        }

    except Exception as e:
        logger.error(f"Error en tarea generar_reporte_cartera_mensual: {e}")
        return {
            'status': 'error',
            'error': str(e),
            'timestamp': timezone.now().isoformat()
        }


@shared_task(name='gestion_creditos.tasks.enviar_resumen_mensual_pagador_task')
def enviar_resumen_mensual_pagador_task():
    resultado = enviar_resumenes_pagador(
        fecha_referencia=timezone.localdate(),
        exigir_ventana_mensual=True,
        include_internal_cc=True,
        marcar_enviado=True,
    )
    resultado['timestamp'] = timezone.now().isoformat()
    return resultado


@shared_task(name='gestion_creditos.tasks.enviar_alertas_usuario_cuota_pendiente_task')
def enviar_alertas_usuario_cuota_pendiente_task():
    if not getattr(settings, 'WORKER_PENDING_PAYMENT_ALERTS_ENABLED', True):
        return {'status': 'skipped', 'reason': 'disabled'}

    resultado = procesar_alertas_mora_colaborador()
    resultado.update({'status': 'success', 'timestamp': timezone.now().isoformat()})
    return resultado

