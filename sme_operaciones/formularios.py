from django import forms
from functools import lru_cache
from hashlib import sha256
import json
from gestion_creditos.services.empresa_geografia import (
    DATASET_CENTROIDES_DEFAULT_PATH, _clave_departamento, _clave_municipio,
)
from .conciliacion import ID


class Respaldo(forms.Form):
    referencia = forms.RegexField(regex='^' + ID + '$', max_length=96, label='Referencia privada del soporte')
    soporte = forms.FileField(label='Soporte cotejado (solo se conserva su huella)')
    cotejado = forms.BooleanField(label='Cotejé el original con esta obligación, titular y corte')

    def clean_soporte(self):
        from hashlib import sha256
        f = self.cleaned_data['soporte']
        if not 0 < f.size <= 5 * 1024 * 1024:
            raise forms.ValidationError('Máximo 5 MiB por soporte.')
        h = sha256()
        for chunk in f.chunks():
            h.update(chunk)
        return h.hexdigest()


def codigos(*opciones):
    return forms.ChoiceField(choices=[('', 'Seleccione')] + [(v, v) for v in opciones])


class Identificacion(Respaldo):
    A = codigos(*'123456789')


class Responsable(Respaldo):
    H = codigos('00', '01', '04', '05', '06', '07', '08')


class Cartera(Respaldo):
    K = codigos(*'0123456')
    L = forms.DateField(required=False, label='Fecha del evento si no es normal')
    origen = forms.BooleanField(label='Originación comprobada')
    registros = forms.MultipleChoiceField(widget=forms.CheckboxSelectMultiple, choices=[
        (v, v) for v in ('Compras', 'Reestructuraciones', 'Refinanciaciones', 'Transferencias')],
        label='Registros completos cotejados desde apertura hasta el corte')

    def clean(self):
        d = super().clean()
        if len(set(d.get('registros', []))) != 4 or (d.get('K') != '0' and not d.get('L')):
            raise forms.ValidationError('Debe cubrir los cuatro registros y fechar toda novedad.')
        return d


class Correspondencia(Respaldo):
    AE = forms.CharField(max_length=80, label='Municipio de correspondencia')
    AG = forms.CharField(max_length=80, label='Departamento')
    AH = forms.CharField(max_length=120, label='Dirección de correspondencia declarada')
    AI = forms.EmailField(required=False, label='Correo declarado, si consta')
    AJ = forms.RegexField(regex=r'^3[0-9]{9}$', required=False, label='Celular colombiano, si consta')

    def clean(self):
        d = super().clean()
        if d.get('AE') and d.get('AG'):
            codigo = catalogo_dane().get((_clave_departamento(d['AG']), _clave_municipio(d['AG'], d['AE'])))
            if not codigo:
                raise forms.ValidationError('El municipio y el departamento no coinciden en DIVIPOLA.')
            d['AF'] = codigo
        return d


@lru_cache(maxsize=1)
def catalogo_dane():
    try:
        contenido = DATASET_CENTROIDES_DEFAULT_PATH.read_bytes()
    except OSError as exc:
        raise forms.ValidationError('Catálogo DIVIPOLA no disponible.') from exc
    # Exact Git blob (LF) and the verified Windows checkout (CRLF).
    if sha256(contenido).hexdigest() not in {
        '05de65f97b8d296e79a5a3fbfde4397ef57136139a54a230743b3e57bc1846e5',
        '1cf70f0a5537d55a1eef26b8866fbc272b0f80213e84706468ba97327d4053c0',
    }:
        raise forms.ValidationError('Catálogo DIVIPOLA no acreditado.')
    return {(_clave_departamento(r['departamento']), _clave_municipio(r['departamento'], r['municipio'])):
            r['codigo_municipio'] for r in json.loads(contenido)['municipios']}


class Permanencia(Respaldo):
    AA = forms.IntegerField(min_value=0, max_value=999, label='Meses pactados (0 solo si aplica y no existe)')
    AB = forms.DateField(required=False, label='Fecha de vigencia si hay cláusula')

    def clean(self):
        d = super().clean()
        if bool(d.get('AA')) != bool(d.get('AB')):
            raise forms.ValidationError('Meses y fecha de cláusula no concuerdan.')
        return d


class SituacionTitular(Respaldo):
    E = codigos(*'01234567')


class Adjetivo(Respaldo):
    O = codigos(*(f'{n:02}' for n in range(8)))
    P = forms.DateField(required=False, label='Fecha del adjetivo (si existe)')

    def clean(self):
        d = super().clean()
        if (d.get('O') != '00') != bool(d.get('P')):
            raise forms.ValidationError('Verifique fecha y adjetivo.')
        return d


class Calificacion(Respaldo):
    Q = codigos('A', 'AA', 'B', 'BB', 'C', 'CC', 'D', 'E')


class Vencimiento(Respaldo):
    AC = forms.DateField(label='Fecha límite de la cuota según el plan acreditado')


class Liquidacion(Respaldo):
    giro = forms.IntegerField(min_value=1, label='ID del movimiento bancario importado')
    neto = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0, label='Neto en liquidación aceptada')
    beneficiario = forms.BooleanField(label='Coinciden beneficiario, referencia bancaria y liquidación aceptada')


GRUPOS = {'Identificacion': Identificacion, 'Responsable': Responsable, 'Cartera': Cartera,
          'Correspondencia': Correspondencia, 'Permanencia': Permanencia, 'SituacionTitular': SituacionTitular,
          'Adjetivo': Adjetivo, 'Calificacion': Calificacion, 'Vencimiento': Vencimiento,
          'Liquidacion': Liquidacion}
