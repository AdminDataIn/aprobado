import smtplib


def resultado_canal(enviar, **kwargs):
    """Un no-aceptado explicito es reintentable; el silencio nunca lo es."""
    try:
        return 'ACEPTADO' if enviar(**kwargs) is True else 'INCIERTO'
    except (ConnectionRefusedError, smtplib.SMTPRecipientsRefused,
            smtplib.SMTPConnectError, smtplib.SMTPDataError):
        return 'NO_ACEPTADO'
    except Exception:
        return 'INCIERTO'
