from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


# Permanent DB fence: old runtimes do not know the protocol even if still
# connected. Never inspect reports, media or personal fields in error output.
SQL = """
CREATE FUNCTION breb_admitir_v1() RETURNS boolean LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    IF current_setting('aprobado.breb_writer', true) IS DISTINCT FROM 'guard-v1'
       OR current_setting('transaction_isolation') <> 'read committed'
       OR NOT pg_try_advisory_xact_lock_shared(46117, 1) THEN
        RETURN false;
    END IF;
    RETURN NOT COALESCE((SELECT contenida FROM gestion_creditos_transicioncontencionbreb
                         ORDER BY id DESC LIMIT 1), false);
END $$;

CREATE FUNCTION breb_credito_en_alcance_v1(k bigint) RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT EXISTS (SELECT 1 FROM gestion_creditos_creditolibranza l
                   JOIN gestion_creditos_credito c ON c.id = l.credito_id
                   WHERE c.id = k AND c.linea = 'LIBRANZA' AND NOT l.es_prestador_servicios
                   AND l.empresa_id IS NOT NULL)
$$;

CREATE FUNCTION breb_barrera_fila_v1() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE aplica boolean := true;
BEGIN
    IF TG_ARGV[0] = 'credito_fk' THEN
        aplica := (TG_OP <> 'INSERT' AND breb_credito_en_alcance_v1(OLD.credito_id))
               OR (TG_OP <> 'DELETE' AND breb_credito_en_alcance_v1(NEW.credito_id));
    ELSIF TG_ARGV[0] = 'saldo' THEN
        aplica := breb_credito_en_alcance_v1(OLD.id);
    END IF;
    IF aplica AND NOT breb_admitir_v1() THEN
        RAISE EXCEPTION USING ERRCODE='55P03', MESSAGE='Escritura Libranza no admitida';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION breb_acta_inmutable_v1() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' AND EXISTS (
        SELECT 1 FROM pg_locks WHERE pid = pg_backend_pid() AND locktype = 'advisory'
        AND classid = 46117 AND objid = 1 AND objsubid = 2 AND mode = 'ExclusiveLock' AND granted
    ) THEN RETURN NEW; END IF;
    RAISE EXCEPTION 'Las transiciones requieren el protocolo exclusivo y son inmutables';
END $$;
CREATE TRIGGER breb_acta_inmutable BEFORE INSERT OR UPDATE OR DELETE ON gestion_creditos_transicioncontencionbreb
    FOR EACH ROW EXECUTE FUNCTION breb_acta_inmutable_v1();
"""

# New pending reports, their details and initial amortization remain writable.
TRIGGERS = (
    ('historialpago', 'INSERT OR UPDATE OR DELETE', '', 'credito_fk'),
    ('detallecontablepago', 'INSERT OR UPDATE OR DELETE', '', 'credito_fk'),
    ('wompiintent', 'INSERT', '', 'credito_fk'),
    ('wompiintent', 'UPDATE OF status', "OLD.status = 'APPROVED' AND NEW.status = 'ERROR'", 'credito_fk'),
    ('cuotaamortizacion', 'UPDATE OF monto_pagado, pagada, fecha_pago',
     'OLD.monto_pagado IS DISTINCT FROM NEW.monto_pagado OR OLD.pagada IS DISTINCT FROM NEW.pagada '
     'OR OLD.fecha_pago IS DISTINCT FROM NEW.fecha_pago', 'credito_fk'),
    ('credito', 'UPDATE OF saldo_pendiente, capital_pendiente',
     "OLD.estado IN ('ACTIVO','EN_MORA','PAGADO') AND (OLD.saldo_pendiente IS DISTINCT FROM NEW.saldo_pendiente "
     'OR OLD.capital_pendiente IS DISTINCT FROM NEW.capital_pendiente)', 'saldo'),
    ('pagobreb', 'UPDATE OF estado, valor_aprobado',
     'OLD.estado IS DISTINCT FROM NEW.estado OR OLD.valor_aprobado IS DISTINCT FROM NEW.valor_aprobado', ''),
    ('pagobreb', 'INSERT', "NEW.estado <> 'PENDIENTE_VERIFICACION'", ''),
    ('pagobreb', 'DELETE', '', ''),
    ('pagobrebdetalle', 'UPDATE OF historial_pago_id, aplicado_en, valor_aprobado OR DELETE', '', ''),
    ('pagobrebdetalle', 'INSERT', 'NEW.historial_pago_id IS NOT NULL', ''),
    ('vinculocierrepagobreb', 'INSERT OR UPDATE OR DELETE', '', ''),
    ('identidadaplicacionlibranza', 'INSERT OR UPDATE OR DELETE', '', ''),
    ('resolucionconflictobreb', 'INSERT OR UPDATE OR DELETE', '', ''),
)


def instalar(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute(SQL)
        for idx, (tabla, eventos, condicion, scope) in enumerate(TRIGGERS):
            cuando = f'WHEN ({condicion})' if condicion else ''
            schema_editor.execute(
                f'CREATE TRIGGER breb_fence_{idx} BEFORE {eventos} ON gestion_creditos_{tabla} '
                f"FOR EACH ROW {cuando} EXECUTE FUNCTION breb_barrera_fila_v1('{scope}')"
            )


class Migration(migrations.Migration):
    dependencies = [('gestion_creditos', '0055_guarda_breb_entre_canales')]
    operations = [
        migrations.CreateModel(
            name='TransicionContencionBREB',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('contenida', models.BooleanField()),
                ('motivo', models.CharField(max_length=300)),
                ('ticket', models.CharField(max_length=80)),
                ('fecha', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ],
            options={'verbose_name': 'transición de contención financiera BRE-B',
                     'verbose_name_plural': 'contención financiera BRE-B',
                     'default_permissions': ('view',),
                     'permissions': [('contain_libranza_writes', 'Activar contencion de escrituras Libranza'),
                                     ('resume_libranza_writes', 'Retirar contencion de escrituras Libranza')]},
        ),
        # Forward only: reverting would re-enable unguarded legacy writers.
        migrations.RunPython(instalar),
    ]
