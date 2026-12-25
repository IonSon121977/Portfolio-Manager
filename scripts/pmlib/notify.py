from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import smtplib
import time
from .core import ALERTS_F, load_json, log, save_json


SMTP_TRIES = 3         # a short outage must not lose an alert
SMTP_WAIT  = 5         # seconds, times the attempt number


# -- EMAIL --------------------------------------------------------------------
def send_email(subject: str, html: str, cfg: dict) -> bool:
    a = cfg["alerts"]
    if not a.get("email_enabled"):
        log.info("  Email skipped (email_enabled is off)")
        return False
    missing = [env for env, key in (("EMAIL_FROM", "email_from"), ("EMAIL_PASSWORD", "email_password"),
                                    ("EMAIL_TO", "email_to")) if not a.get(key)]
    if missing:
        log.warning("  Email NOT sent - missing " + ", ".join(missing) +
                    " (GitHub Secret, or not passed to this workflow step)")
        return False
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"]    = a["email_from"]
        msg["To"]      = a["email_to"]
        msg.attach(MIMEText(html, "html"))
        for attempt in range(1, SMTP_TRIES + 1):
            try:
                with smtplib.SMTP_SSL("smtp.agentmail.to", 465, timeout=20) as s:
                    s.login(a["email_from"], a["email_password"])
                    s.send_message(msg)
                break
            except smtplib.SMTPAuthenticationError:
                raise                                    # wrong password: trying again is useless
            except (OSError, smtplib.SMTPException) as e:
                if attempt == SMTP_TRIES:
                    raise
                log.warning("  Email attempt " + str(attempt) + " failed: " + str(e))
                time.sleep(SMTP_WAIT * attempt)
        log.info("  Sent: " + subject)
        return True
    except Exception as e:
        log.error("  Email failed: " + str(e))
        return False


# -- ALERT LOG ----------------------------------------------------------------
def append_alert(alert_type: str, ticker: str, message: str):
    alerts = load_json(ALERTS_F, [])
    alerts.insert(0, {
        "ts":      datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        "type":    alert_type,
        "ticker":  ticker,
        "message": message,
    })
    save_json(ALERTS_F, alerts[:500])
