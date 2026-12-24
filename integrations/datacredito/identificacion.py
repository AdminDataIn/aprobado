from integrations.datacredito.exceptions import DatacreditoConfigError


# Codigos comunes: manual HDC tabla 1 y Swagger MiDecisor ConsultaRequest.
# Codigo 6 difiere entre servicios (PPT/CD); no se homologa como tipo comun.
TIPOS_IDENTIFICACION = {'CC': '1', 'NIT': '2', 'PJE': '3', 'CE': '4',
                        'PAS': '5', 'TI': '7', 'DNI': '8', 'PEP': '9'}
ALIASES = {'1': 'CC', '4': 'CE', 'CEDULA': 'CC', 'CEDULA_CIUDADANIA': 'CC',
           'CEDULA DE CIUDADANIA': 'CC', 'PP': 'PAS',
           **{codigo: tipo for tipo, codigo in TIPOS_IDENTIFICACION.items()}}


def validar_campos_titular(numero, apellido):
    if not all(isinstance(v, str) and v.strip() for v in (numero, apellido)):
        raise DatacreditoConfigError('Numero de identificacion y apellido requeridos.')


def homologar_tipo_identificacion(tipo):
    valor = str(tipo or '').strip().upper()
    valor = ALIASES.get(valor, valor)
    if valor not in TIPOS_IDENTIFICACION:
        raise DatacreditoConfigError('Tipo de identificacion no soportado para Prestadores.')
    return TIPOS_IDENTIFICACION[valor]


def coincide_titular(entrada, numero, tipo):
    """Comparar antes de sanitizar; nunca inferir coincidencia por la máscara."""
    try:
        return (
            isinstance(numero, (str, int))
            and str(numero).strip() == str(entrada.numero_identificacion).strip()
            and homologar_tipo_identificacion(tipo) == homologar_tipo_identificacion(entrada.tipo_identificacion)
        )
    except DatacreditoConfigError:
        return False
