"""Proposed legal delta. Legal approval, custody and signature are not enabled."""
from dataclasses import dataclass


VERSION_REVISION = 'prestadores-mutuo-2.0-revision-20261125'
CONTACTO_ACREEDOR = 'Contacto institucional: CRA 280 # 2-53, Villavicencio, Meta · info@aprobado.com.co · 3132477352.'


@dataclass(frozen=True)
class Cambio:
    parrafo: int
    pagina: int
    bases: tuple[float, ...]
    titulo: str
    cuerpo: str
    x: float = 0

    @property
    def texto(self):
        return self.titulo + self.cuerpo


# Paragraph numbers are from the pinned DOCX. Coordinates are the corresponding
# baselines of the original PDF, not a reflow of the approved page geometry.
CAMBIOS = (
    Cambio(19, 1, (417.07,), 'Ingreso mensual neto: ', '$ {{ingreso_neto}} (según expediente)'),
    Cambio(24, 1, (347.45, 336.53), '',
           'Este borrador se prepara para revisar las condiciones del mutuo. Su generación no equivale '
           'a aceptación, formalización, constancia de recibo ni desembolso.'),
    Cambio(26, 1, (297.17,), 'Monto aprobado: ',
           '$ {{monto_aprobado}} | Capital financiado: $ {{capital_financiado}} | Costos financiados: $ {{costos_financiados}}'),
    Cambio(27, 1, (283.25,), 'Monto aprobado en letras: ', '{{monto_letras}} M/Cte'),
    Cambio(29, 1, (255.41,), 'Interés moratorio adicional: ', 'No pactado en esta propuesta.'),
    Cambio(31, 2, (706.3,), 'Cuota de referencia: ', '$ {{valor_cuota}} (importes exactos en el Anexo 1)'),
    Cambio(32, 2, (692.38,), 'Día de la primera cuota prevista: ', '{{dia_pago}} (ver fechas en el Anexo 1)'),
    Cambio(33, 2, (678.34,), 'Fecha proyectada de primer descuento: ', '{{fecha_primer_descuento}}'),
    Cambio(34, 2, (664.42,), 'Fecha proyectada de último pago: ', '{{fecha_ultimo_pago}}'),
    Cambio(35, 2, (650.5,), 'Neto previsto: ', '{{neto_previsto}}. Desembolso efectivo: no acreditado en este borrador.'),
    Cambio(36, 2, (636.58,), 'Cuenta de desembolso del titular: ', '{{cuenta_desembolso}}'),
    Cambio(37, 2, (622.66,), 'Capacidad de pago: ', 'Según evaluación aprobada de los ingresos del prestador.'),
    Cambio(39, 2, (582.82, 572.71, 562.63), 'CLÁUSULA PRIMERA – OBJETO Y ENTREGA: ',
           'La firma acredita aceptación, no entrega. La formalización no prueba el abono. El desembolso se '
           'realizará tras los controles aplicables, a la cuenta verificada del titular. La entrega exige '
           'comprobante conciliado con referencia, fecha e importe. Sin abono acreditado no inicia el recaudo.'),
    Cambio(40, 2, (547.63, 537.55, 527.47), 'CLÁUSULA SEGUNDA – PLAZO Y FORMA DE PAGO: ',
           'Cada cuota comprende capital e interés según el Anexo N.° 1. Sus fechas son proyectadas. '
           'El plan definitivo se comunica tras acreditar el desembolso. No se cambian condiciones aceptadas '
           'sin la ratificación aplicable ni se modifica un documento firmado.'),
    Cambio(41, 2, (512.47, 502.39, 492.31, 482.23, 472.27), 'CLÁUSULA TERCERA – INTERESES CORRIENTES Y MORA: ',
           'El interés corriente es el de la Sección II, sujeto al límite aplicable. '
           'Una cuota exigible no pagada genera saldo vencido y se registra su atraso en días desde el vencimiento. '
           'No se pactan intereses moratorios adicionales, comisiones por incumplimiento ni gastos de cobranza contractuales.'),
    Cambio(42, 2, (457.15, 447.19, 437.11, 427.03, 416.95, 406.99, 396.89),
           'CLÁUSULA CUARTA – INCUMPLIMIENTO: ',
           'Acreditado el desembolso, el acreedor comunicará la cuota vencida, la fecha y el saldo conciliado. '
           'No hay aceleración automática por mora, por terminación del contrato de servicios ni por otras novedades. '
           'El pagaré propuesto no permite incorporar cuotas no exigibles, intereses futuros ni cargos no pactados.'),
    Cambio(43, 2, (381.77, 371.81, 361.73, 351.65, 341.57, 331.61, 321.53),
           'CLÁUSULA QUINTA – DESCUENTO DIRECTO: ',
           'El MUTUARIO autoriza expresamente al pagador a descontar de sus honorarios las cuotas del plan aplicable '
           'y a girarlas al acreedor. Solo se ejecutará una vez acreditado el desembolso, comunicado el plan y '
           'respetados los límites aplicables. La autorización se refiere al crédito y vínculo identificados.'),
    Cambio(44, 2, (306.41, 296.45, 286.37, 276.29, 266.21, 256.25, 246.17, 236.09),
           'CLÁUSULA SEXTA – TERMINACIÓN DEL VÍNCULO: ',
           'El fin del contrato de servicios no anticipa vencimientos. Si aún se adeudan honorarios, el mandato '
           'solo cubre sumas líquidas disponibles y cuotas exigibles acreditadas, dentro de los límites aplicables. '
           'Si el descuento no procede o es insuficiente, se conserva el plan de pago directo por el saldo no cubierto.'),
    Cambio(45, 3, (706.78, 696.7, 686.62, 676.54, 666.58), 'CLÁUSULA SÉPTIMA – SUBSIDIARIEDAD DEL PAGO DIRECTO: ',
           'Si el descuento no procede, es parcial o se retrasa, el acreedor informa al MUTUARIO el saldo exigible '
           'no cubierto y el canal autorizado de pago directo. Se cotejan antes los descuentos y pagos para evitar '
           'doble cobro. La falla del pagador no es por sí sola prueba de mora del titular.'),
    Cambio(46, 3, (651.46, 641.38, 631.42, 621.34, 611.26), 'CLÁUSULA OCTAVA – NOVEDADES CONTRACTUALES: ',
           'El MUTUARIO informará al acreedor los cambios que afecten el pago por honorarios. Su reporte no cambia '
           'automáticamente plazos ni importes. Todo acuerdo de pago requiere autorización y aceptación verificable.'),
    Cambio(47, 3, (596.26, 586.18, 576.07, 566.11, 556.03), 'CLÁUSULA NOVENA – SEGURIDAD SOCIAL: ',
           'El MUTUARIO conserva las obligaciones legales que correspondan a su condición de contratista. '
           'Este documento no las convierte en una causal autónoma de vencimiento anticipado del crédito.'),
    Cambio(48, 3, (540.91, 530.95, 520.87, 510.79, 500.71, 490.75), 'CLÁUSULA DÉCIMA – DATOS Y REPORTE: ',
           'El tratamiento se limita a las finalidades informadas y a la base aplicable. La consulta y el reporte '
           'son operaciones distintas; no se autorizan por este borrador. Un reporte negativo exige obligación '
           'conciliada, comunicación previa y demás requisitos legales, incluidos los de controversia. '
           'El tratamiento biométrico requiere evaluación y autorización diferenciada cuando proceda.'),
    Cambio(49, 3, (475.63, 465.55, 455.59, 445.51), 'CLÁUSULA DÉCIMA PRIMERA – COBRANZA: ',
           'Las comunicaciones y acuerdos autorizados no generan cargos contractuales por incumplimiento. '
           'Este documento no traslada honorarios ni gastos de cobranza al MUTUARIO.'),
    Cambio(50, 3, (430.39, 420.43, 410.35), 'CLÁUSULA DÉCIMA SEGUNDA – MÉRITO EJECUTIVO: ',
           'La exigibilidad y la suficiencia del título se sujetan a la normativa aplicable y a la evidencia '
           'de entrega. La firma o el estado de cuenta por sí solos no acreditan el abono. La redacción '
           'definitiva queda sujeta a aprobación jurídica.'),
    Cambio(52, 3, (350.09, 340.01, 329.93), 'CLÁUSULA DÉCIMA CUARTA – INTEGRALIDAD DEL ACUERDO: ',
           'El contrato comprende la Autorización y Mandato (Documento N.° 2) y el Anexo N.° 1. El pagaré y la '
           'carta (Documento N.° 1) solo se incorporarán en la versión expresamente aprobada. La invalidez '
           'de una cláusula no afecta las demás.'),
    Cambio(54, 3, (291.05, 280.13, 269.21), '',
           'El flujo objetivo prevé firma electrónica con autenticación facial. La aceptación se vincula con '
           'la persona, la versión íntegra y la fecha y hora de la evidencia. La firma no acredita abono '
           'ni autoriza cambios. La formalización requiere sus controles propios.'),
    Cambio(56, 4, (686.26, 676.06, 665.74), '',
           '1. Verificar la capacidad evaluada y los límites aplicables al descuento de honorarios. '
           'Este expediente se dirige al prestador de servicios, no al trabajador asalariado.'),
    Cambio(57, 4, (651.58, 641.26, 631.06), '',
           '2. Identificar el vínculo de servicios, el pagador y su confirmación. La autorización de descuento '
           'no es un mandato general, ni equivale a embargo o a entrega del dinero.'),
    Cambio(60, 4, (577.99, 567.67), '',
           '5. Limitar el mandato al crédito y a las sumas legalmente disponibles. Extinguir su aplicación '
           'cuando no exista obligación vigente ni saldo exigible.'),
    Cambio(64, 5, (659.86,), 'Ciudad del pagador: ',
           '{{empresa_ciudad}}. Fecha y hora de firma: según evidencia electrónica correlacionada.'),
    Cambio(69, 5, (590.26, 579.31), 'ASUNTO: ',
           'AUTORIZACIÓN DE DESCUENTO Y MANDATO DE PAGO DIRECTO – OPERACIÓN DE LIBRANZA.'),
    Cambio(70, 5, (564.43, 553.51, 542.59), '',
           'Yo, {{mutuario_nombre}}, identificado(a) con C.C. N.° {{mutuario_documento}}, domiciliado(a) en {{ciudad}}, '
           'vinculado(a) mediante {{tipo_vinculo}} N.° {{numero_contrato}}, presento esta autorización a la empresa pagadora.'),
    Cambio(75, 5, (461.47,), 'Referencia del crédito: ',
           '{{referencia_credito}}. Total proyectado a pagar: $ {{total_proyectado}}.'),
    Cambio(78, 5, (419.71,), 'Primer descuento proyectado: ', '{{fecha_primer_descuento}}'),
    Cambio(79, 5, (405.79,), 'Último descuento proyectado: ', '{{fecha_ultimo_pago}}'),
    Cambio(80, 5, (391.73,), 'Canal de recaudo del acreedor: ', '{{cuenta_recaudo}}'),
    Cambio(83, 5, (335.21, 325.01, 314.81, 304.49), '',
           'Autorizo a la empresa pagadora a descontar de mis honorarios las cuotas del cronograma aplicable '
           'y girarlas al acreedor por el canal de recaudo autorizado. No se descuenta antes de acreditar el '
           'desembolso y comunicar el plan definitivo. Ningún cambio de las condiciones aceptadas se aplicará '
           'sin la ratificación que corresponda. La confirmación de la empresa no sustituye la firma ni el abono.'),
    Cambio(84, 5, (287.33,), 'LÍMITE DEL DESCUENTO DE HONORARIOS:', ''),
    Cambio(85, 5, (272.57, 262.37, 252.05, 241.85), '',
           'El pagador verificará las sumas autorizadas y legalmente disponibles antes de efectuar el descuento. '
           'Si el descuento no procede o no cubre la cuota, informará el importe aplicado para la conciliación.'),
    Cambio(87, 6, (691.06, 680.86, 670.54, 660.34, 650.14, 639.82), '',
           'Al finalizar el vínculo, el pagador solo podrá aplicar el mandato a honorarios líquidos pendientes, '
           'dentro de los límites aplicables y hasta el saldo exigible conciliado. No anticipará cuotas ni '
           'retendrá sumas ajenas al mandato. El excedente corresponde al prestador.'),
    Cambio(89, 6, (607.9, 597.7, 587.5, 577.15), '',
           'La autorización se limita al crédito identificado y a su vigencia. Las novedades se tramitan conforme '
           'a la ley y a la autorización. El pagador no extenderá ni modificará las condiciones por iniciativa propia.'),
    Cambio(91, 6, (545.23, 535.03, 524.71), '',
           'El giro se sujeta al artículo 6 de la Ley 1527 de 2012. La responsabilidad del pagador se determina '
           'según los supuestos legales, no por la sola constatación de una demora.'),
    Cambio(93, 6, (492.91, 482.59, 472.39), '',
           'En concurrencia de descuentos se aplica la prelación pertinente, sin afectar los límites legales.'),
    Cambio(94, 6, (455.23,), 'SEXTA – ALCANCE DEL GIRO AL BENEFICIARIO:', ''),
    Cambio(95, 6, (440.47, 430.27, 419.95), '',
           'Al acreedor solo se giran los valores efectivamente descontados y conciliados. '
           'Los honorarios no comprendidos en el mandato se pagan al prestador.'),
    Cambio(97, 6, (388.01, 377.81, 367.61), '',
           'La recepción y confirmación de la empresa se documentan por el mecanismo existente. '
           'No prueban firma del titular, desembolso ni descuentos practicados.'),
    Cambio(102, 6, (312.65, 302.21, 291.77), '',
           'Tras abono acreditado y aviso del plan definitivo: descontar la cuota con el límite aplicable y '
           'girar al acreedor dentro de los 3 días hábiles siguientes.', x=274.37),
    Cambio(101, 6, (312.53,), '', 'Pago mensual de honorarios'),
    Cambio(103, 6, (278.81,), '', 'Honorarios disponibles insuficientes'),
    Cambio(104, 6, (278.93, 268.49), '', 'Aplicar el límite autorizado e informar el valor descontado.', x=274.37),
    Cambio(106, 6, (255.77, 245.33, 234.89), '',
           'Solo sobre honorarios líquidos: aplicar hasta el saldo exigible conciliado. No anticipar cuotas.', x=274.37),
    Cambio(108, 7, (705.82, 695.38), '', 'Informar la novedad y conciliar antes de solicitar pago directo.', x=274.37),
    Cambio(110, 7, (682.66, 672.1), '', 'Tramitar según la ley y el alcance de la autorización.', x=274.37),
    Cambio(112, 7, (659.38, 648.94), '', 'Aplicar la prelación y los límites legales pertinentes.', x=274.37),
    Cambio(114, 7, (607.54, 596.62, 585.82, 574.87), '',
           'Al firmar, yo, {{mutuario_nombre}}, C.C. N.° {{mutuario_documento}}, acepto esta autorización y el '
           'mandato dirigido a {{empresa_nombre}}, NIT {{empresa_nit}}, a favor de {{mutuante_nombre}}, junto con '
           'el contrato que antecede. La empresa es destinataria, no firmante. La firma no certifica el abono.'),
    Cambio(122, 7, (437.11, 426.79), '',
           'El pagador deduce y gira las sumas autorizadas conforme al artículo 6 de la Ley 1527 de 2012, '
           'sujeto a sus condiciones y límites.'),
    Cambio(124, 7, (388.01, 377.81), '',
           'La confirmación no permite iniciar descuento hasta verificar el desembolso y el plan definitivo.'),
    Cambio(125, 7, (363.53, 353.33), '',
           'El mandato sobre honorarios no equivale a un embargo ni permite exceder los límites aplicables.'),
)

TITULO_PAGARE = 'Pagaré propuesto · Documento N.° 1'
TITULO_CARTA = 'Carta de instrucciones propuesta'

PAGARE = (
    'Vinculación: respalda únicamente el Mutuo V2 y el Anexo 1 identificados en este expediente. '
    'No crea otro crédito ni permite un doble recaudo.',
    'Propuesta de tenor: Pagaré incondicionalmente a la orden de APROBADO SOLUCIONES DIGITALES SAS, '
    'NIT 901949137-2, en Villavicencio, la suma en COP indicada en este pagaré, en la fecha fija de '
    'vencimiento consignada conforme a la carta vinculada. El importe en cifras y letras deberá coincidir.',
    'Importe en cifras y letras: reservado. Fecha fija de vencimiento: reservada. Son los únicos '
    'campos que quedarían en blanco; su diligenciamiento se regiría por la carta de esta misma versión.',
    'Creación: el lugar se definirá en la versión autorizada y la fecha procederá del acto electrónico '
    'del suscriptor. No se llena ninguno con la fecha de generación del PDF.',
    'Firma del suscriptor: espacio reservado. No firmar ni diligenciar este borrador.',
)

CARTA = (
    'Instrucción propuesta para el tenedor legítimo: se refiere solo al pagaré y expediente de esta '
    'misma referencia y versión. No aplica a otras obligaciones ni constituye autorización vigente.',
    'Cuándo: solo con entrega efectiva conciliada, plan vigente y al menos una cuota vencida e impagada '
    'después de cotejar descuentos, giros, abonos y la comunicación de incumplimiento. No se diligencia '
    'si el saldo no es demostrable o existe una discrepancia pendiente que impida determinarlo.',
    'Importe: únicamente capital vencido no pagado e intereses corrientes vencidos y causados conforme '
    'al plan, netos de pagos, descuentos aplicados, devoluciones y ajustes acreditados sin duplicarlos. '
    'El cálculo usa el saldo conciliado del Core a la fecha de corte que se registra en el acta. '
    'Se excluyen cuotas no vencidas, intereses futuros, mora adicional, penalidades y gastos de cobranza.',
    'Vencimiento: fecha en que se diligencie, nunca anterior a la comunicación ni a la exigibilidad de '
    'las cuotas incluidas. No alterar la fecha de creación ni anticipar otras cuotas por terminación '
    'del vínculo. El lugar, las partes y la referencia no se modifican.',
    'Control: conservar el comprobante de abono, el plan aplicable, la conciliación y la comunicación; '
    'dejar evidencia de quién diligenció, cuándo, qué rubros incluyó y el saldo exacto. Verificar que '
    'las cifras y las letras coincidan y descontar todo pago posterior antes de cobrar.',
    'Firma del titular: espacio reservado. No firmar ni diligenciar este borrador.',
)
