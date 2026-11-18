"""Gmail over SMTP with an app password (send only)."""
import asyncio
import smtplib
from email.message import EmailMessage

from ..config import get_settings
from .common import not_connected


def _send(to: str, subject: str, body: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.gmail_address, to, subject
    msg.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as smtp:
        smtp.login(s.gmail_address, s.gmail_app_password)
        smtp.send_message(msg)


async def send(to: str, subject: str, body: str) -> dict:
    s = get_settings()
    to = to or s.gmail_address
    if not s.integrations()["gmail"]:
        return not_connected("gmail", {"to": to, "subject": subject, "body": body})
    try:
        await asyncio.to_thread(_send, to, subject, body)
    except Exception as e:
        return {"ok": False, "error": str(e)[:300]}
    return {"ok": True}
