from __future__ import annotations

import smtplib
from email.mime.application import MIMEApplication
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from functools import lru_cache
from html import escape
from pathlib import Path

from .config import (
    MAIL_BCC,
    PUBLIC_BASE_URL,
    PUBLIC_DOMAIN,
    SMTP_FROM,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_USER,
)
from .models import Shipment, User
from .pricing import COURIERS

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
LOGO_FILE = ASSETS_DIR / "logo-white.png"
LOGO_CID = "muvpack-logo"

BRAND = "#FF5001"
NAVY = "#03304D"
SLATE = "#334155"
MUTED = "#64748B"

SHIPMENT_TEXT = """Ciao {name},

la tua spedizione MUVPACK e' stata creata.

Corriere: {courier}
Tratta: {origin} -> {dest}
Codice di tracciamento: {code}

Segui il pacco su {base}/traccia/{code}

Grazie,
MUVPACK
"""

SIGNUP_TEXT = """Ciao {name},

benvenuto in MUVPACK! Il tuo account e' stato attivato.

Azienda: {company}
Email di accesso: {email}

Accedi alla tua area riservata: {base}/login

Grazie,
MUVPACK
"""

PASSWORD_LINK_TEXT = """Ciao {name},

per {action} usa questo link (valido 48 ore):

{url}

Azienda: {company}
Email di accesso: {email}

Se non hai richiesto tu questa operazione, ignora questa email.

Grazie,
MUVPACK
"""


@lru_cache(maxsize=1)
def _logo_bytes() -> bytes | None:
    try:
        return LOGO_FILE.read_bytes()
    except OSError:
        return None


def _layout(
    *,
    title: str,
    intro: str,
    rows: list[tuple[str, str]],
    cta_label: str,
    cta_url: str,
    highlight_label: str | None = None,
    highlight_value: str | None = None,
) -> str:
    logo_src = f"cid:{LOGO_CID}" if _logo_bytes() else f"{PUBLIC_BASE_URL}/brand/logo-white.png"
    rows_html = "".join(
        f'<tr>'
        f'<td style="padding:11px 0;border-bottom:1px solid #eef2f7;font-size:13px;color:{MUTED};">{label}</td>'
        f'<td align="right" style="padding:11px 0;border-bottom:1px solid #eef2f7;font-size:13px;font-weight:bold;color:{NAVY};">{value}</td>'
        f'</tr>'
        for label, value in rows
    )
    highlight_html = ""
    if highlight_label and highlight_value:
        highlight_html = (
            '<div style="text-align:center;background:#fff7f2;border:1px solid #ffd9c7;'
            'border-radius:14px;padding:18px;margin:22px 0;">'
            f'<div style="font-size:11px;letter-spacing:2px;color:#c2410c;text-transform:uppercase;">{highlight_label}</div>'
            f'<div style="font-size:24px;font-weight:bold;color:{NAVY};letter-spacing:1px;margin-top:4px;">{highlight_value}</div>'
            "</div>"
        )
    return f"""<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
</head>
<body style="margin:0;padding:0;background:#eef2f7;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#eef2f7;padding:28px 12px;">
<tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:#ffffff;border-radius:18px;overflow:hidden;font-family:Arial,Helvetica,sans-serif;box-shadow:0 6px 24px rgba(3,48,77,0.08);">
<tr>
<td align="center" style="background:{NAVY};padding:26px 32px;">
<img src="{logo_src}" alt="MUVPACK" height="34" style="display:block;height:34px;width:auto;border:0;">
</td>
</tr>
<tr>
<td style="padding:34px 34px 30px;">
<h1 style="margin:0 0 14px;font-size:22px;line-height:1.3;color:{NAVY};font-family:Arial,Helvetica,sans-serif;">{title}</h1>
<p style="margin:0 0 18px;font-size:15px;line-height:1.65;color:{SLATE};">{intro}</p>
{highlight_html}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">{rows_html}</table>
<p style="margin:30px 0 0;" align="center">
<a href="{cta_url}" style="display:inline-block;background:{BRAND};color:#ffffff;text-decoration:none;font-weight:bold;font-size:15px;padding:14px 30px;border-radius:12px;">{cta_label}</a>
</p>
</td>
</tr>
<tr>
<td align="center" style="padding:20px 34px;border-top:1px solid #e2e8f0;background:#f8fafc;">
<p style="margin:0;font-size:12px;color:{MUTED};">MUVPACK — spedizioni semplici, prezzi chiari.</p>
<p style="margin:6px 0 0;font-size:12px;">
<a href="{PUBLIC_BASE_URL}" style="color:{BRAND};text-decoration:none;">{PUBLIC_DOMAIN}</a>
</p>
</td>
</tr>
</table>
</td></tr>
</table>
</body>
</html>"""


def _send(
    to: str,
    subject: str,
    text_body: str,
    html_body: str | None = None,
    attachment: bytes | None = None,
    attachment_name: str | None = None,
) -> str:
    if not to:
        return "none"
    if not SMTP_HOST:
        return "sent"

    related = MIMEMultipart("related")
    alternative = MIMEMultipart("alternative")
    alternative.attach(MIMEText(text_body, "plain", "utf-8"))
    if html_body:
        alternative.attach(MIMEText(html_body, "html", "utf-8"))
    related.attach(alternative)

    logo = _logo_bytes()
    if html_body and logo:
        image = MIMEImage(logo, "png")
        image.add_header("Content-ID", f"<{LOGO_CID}>")
        image.add_header("Content-Disposition", "inline", filename="logo-white.png")
        related.attach(image)

    if attachment:
        message = MIMEMultipart("mixed")
        message.attach(related)
        part = MIMEApplication(attachment, _subtype="pdf")
        part.add_header(
            "Content-Disposition",
            "attachment",
            filename=attachment_name or "etichetta.pdf",
        )
        message.attach(part)
    else:
        message = related

    message["Subject"] = subject
    message["From"] = SMTP_FROM
    message["To"] = to
    if MAIL_BCC and MAIL_BCC.lower() != to.lower():
        message["Bcc"] = MAIL_BCC

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as smtp:
            smtp.starttls()
            if SMTP_USER:
                smtp.login(SMTP_USER, SMTP_PASSWORD)
            smtp.send_message(message)
        return "sent"
    except Exception:
        return "failed"


def send_shipment_email(shipment: Shipment) -> str:
    courier = COURIERS.get(shipment.courier, {}).get("name", shipment.courier.upper())
    text_body = SHIPMENT_TEXT.format(
        name=shipment.recipient_name,
        courier=shipment.courier.upper(),
        origin=shipment.origin_city,
        dest=shipment.dest_city,
        code=shipment.tracking_code,
        base=PUBLIC_BASE_URL,
    )
    html_body = _layout(
        title="La tua spedizione è stata creata",
        intro=f"Ciao {shipment.recipient_name}, la tua spedizione MUVPACK è stata registrata e affidata al corriere.",
        rows=[
            ("Corriere", courier),
            ("Tratta", f"{shipment.origin_city} → {shipment.dest_city}"),
        ],
        highlight_label="Codice di tracciamento",
        highlight_value=shipment.tracking_code,
        cta_label="Traccia la spedizione",
        cta_url=f"{PUBLIC_BASE_URL}/traccia/{shipment.tracking_code}",
    )
    return _send(shipment.recipient_email or "", f"Spedizione MUVPACK {shipment.tracking_code}", text_body, html_body)


def send_signup_email(user: User) -> str:
    name = user.contact_name or user.company_name
    text_body = SIGNUP_TEXT.format(
        name=name,
        company=user.company_name,
        email=user.email,
        base=PUBLIC_BASE_URL,
    )
    html_body = _layout(
        title="Benvenuto in MUVPACK",
        intro=f"Ciao {name}, il tuo account MUVPACK è attivo. Da ora puoi calcolare i preventivi e gestire le tue spedizioni dalla tua area riservata.",
        rows=[
            ("Azienda", user.company_name),
            ("Email di accesso", user.email),
        ],
        cta_label="Accedi all'area riservata",
        cta_url=f"{PUBLIC_BASE_URL}/login",
    )
    return _send(user.email, "Benvenuto in MUVPACK", text_body, html_body)


def send_password_link_email(user: User, token: str, kind: str = "invite") -> str:
    name = user.contact_name or user.company_name
    url = f"{PUBLIC_BASE_URL}/imposta-password?token={token}"
    invite = kind == "invite"
    action = "impostare la password del tuo account" if invite else "reimpostare la password"
    title = "Attiva il tuo account MUVPACK" if invite else "Reimposta la password"
    intro = (
        f"Ciao {name}, il tuo account rivenditore MUVPACK è pronto. Scegli ora la password che userai per accedere."
        if invite
        else f"Ciao {name}, abbiamo ricevuto la richiesta di reimpostare la password del tuo account."
    )
    text_body = PASSWORD_LINK_TEXT.format(
        name=name,
        action=action,
        url=url,
        company=user.company_name,
        email=user.email,
    )
    html_body = _layout(
        title=title,
        intro=intro,
        rows=[
            ("Azienda", user.company_name),
            ("Email di accesso", user.email),
        ],
        cta_label="Scegli la password" if invite else "Imposta una nuova password",
        cta_url=url,
    )
    return _send(user.email, title, text_body, html_body)


def send_notification_email(
    to_email: str,
    name: str,
    role: str,
    title: str,
    body: str,
    sender_name: str | None = None,
) -> str:
    safe_title = escape(title)
    safe_body = escape(body).replace("\n", "<br>")
    is_admin = role == "admin"
    cta_url = f"{PUBLIC_BASE_URL}/admin" if is_admin else f"{PUBLIC_BASE_URL}/dashboard"
    cta_label = "Vai al centro di controllo" if is_admin else "Vai alla dashboard"
    rows = [("Da", escape(sender_name))] if sender_name else []
    html_body = _layout(
        title=safe_title,
        intro=safe_body,
        rows=rows,
        cta_label=cta_label,
        cta_url=cta_url,
    )
    text_body = (
        f"Ciao {name},\n\n{title}\n\n{body}\n\n"
        f"Apri MUVPACK: {cta_url}\n\nGrazie,\nMUVPACK\n"
    )
    return _send(to_email, f"{title} — MUVPACK", text_body, html_body)


TICKET_LABELS = {
    "open": "Aperto",
    "answered": "Risposto",
    "closed": "Chiuso",
}


def send_ticket_email(
    to_email: str,
    name: str,
    role: str,
    subject: str,
    message: str,
    author_name: str,
    ticket_number: int,
    kind: str = "reply",
) -> str:
    is_admin = role == "admin"
    area_url = (
        f"{PUBLIC_BASE_URL}/admin/assistenza"
        if is_admin
        else f"{PUBLIC_BASE_URL}/dashboard/assistenza"
    )
    titles = {
        "new": f"Nuovo ticket #{ticket_number}",
        "reply": f"Nuova risposta al ticket #{ticket_number}",
        "status": f"Aggiornamento ticket #{ticket_number}",
    }
    title = titles.get(kind, titles["reply"])
    rows = [
        ("Ticket", f"#{ticket_number} — {escape(subject)}"),
        ("Da", escape(author_name)),
    ]
    html_body = _layout(
        title=escape(title),
        intro=escape(message).replace("\n", "<br>"),
        rows=rows,
        cta_label="Apri il ticket",
        cta_url=area_url,
    )
    text_body = (
        f"Ciao {name},\n\n{title}\n\nOggetto: {subject}\nDa: {author_name}\n\n"
        f"{message}\n\nApri il ticket: {area_url}\n\nMUVPACK\n"
    )
    return _send(to_email, f"{title} — MUVPACK", text_body, html_body)


def send_wallet_email(
    to_email: str,
    name: str,
    role: str,
    amount: float,
    balance_after: float,
    note: str,
    kind: str = "topup",
) -> str:
    is_admin = role == "admin"
    area_url = f"{PUBLIC_BASE_URL}/admin" if is_admin else f"{PUBLIC_BASE_URL}/dashboard"
    if kind == "charge":
        title = "Movimento sul portafoglio"
        intro = f"È stato registrato un addebito di {amount:.2f} € sul tuo portafoglio."
    else:
        title = "Ricarica ricevuta"
        intro = f"Il tuo portafoglio è stato ricaricato di {amount:.2f} €."
    rows = [
        ("Importo", f"{amount:.2f} €"),
        ("Nuovo saldo", f"{balance_after:.2f} €"),
        ("Causale", escape(note)),
    ]
    html_body = _layout(
        title=title,
        intro=intro,
        rows=rows,
        cta_label="Vai al portafoglio",
        cta_url=area_url,
    )
    text_body = (
        f"Ciao {name},\n\n{title}\n\nImporto: {amount:.2f} €\n"
        f"Nuovo saldo: {balance_after:.2f} €\nCausale: {note}\n\n"
        f"Apri MUVPACK: {area_url}\n\nMUVPACK\n"
    )
    return _send(to_email, f"{title} — MUVPACK", text_body, html_body)


def send_admin_new_shipment_email(
    to_email: str,
    owner_name: str,
    owner_email: str,
    tracking_code: str,
    courier: str,
    origin: str,
    dest: str,
    recipient_name: str,
    price: float,
    portal: bool,
) -> str:
    action = (
        "Conferma la spedizione sul portale corrieri per far arrivare l'etichetta."
        if portal
        else "La spedizione è stata registrata con etichetta già generata."
    )
    rows = [
        ("Cliente", escape(owner_name)),
        ("Email cliente", escape(owner_email)),
        ("Corriere", escape(courier)),
        ("Tratta", f"{escape(origin)} → {escape(dest)}"),
        ("Destinatario", escape(recipient_name)),
        ("Prezzo", f"{price:.2f} €"),
    ]
    html_body = _layout(
        title="Nuova spedizione da un cliente",
        intro=(
            f"{escape(owner_name)} ha creato la spedizione {escape(tracking_code)}. {action}"
        ),
        rows=rows,
        highlight_label="Codice di tracciamento",
        highlight_value=escape(tracking_code),
        cta_label="Apri le spedizioni",
        cta_url=f"{PUBLIC_BASE_URL}/admin/spedizioni",
    )
    text_body = (
        f"{owner_name} ({owner_email}) ha creato la spedizione {tracking_code}.\n"
        f"Corriere: {courier}\nTratta: {origin} -> {dest}\n"
        f"Destinatario: {recipient_name}\nPrezzo: {price:.2f} EUR\n\n"
        f"{action}\n{PUBLIC_BASE_URL}/admin/spedizioni\n\nMUVPACK\n"
    )
    return _send(
        to_email,
        f"Nuova spedizione {tracking_code} - {owner_name}",
        text_body,
        html_body,
    )


def send_label_ready_email(
    to_email: str,
    name: str,
    tracking_code: str,
    courier: str,
    origin: str,
    dest: str,
    recipient_name: str,
    attachment: bytes | None = None,
    attachment_name: str | None = None,
) -> str:
    area_url = f"{PUBLIC_BASE_URL}/dashboard/spedizioni"
    html_body = _layout(
        title="Etichetta pronta",
        intro=(
            f"Ciao {escape(name)}, la spedizione {escape(tracking_code)} è stata creata "
            "e l'etichetta è pronta per il download."
        ),
        rows=[
            ("Corriere", escape(courier)),
            ("Tratta", f"{escape(origin)} → {escape(dest)}"),
            ("Destinatario", escape(recipient_name)),
        ],
        highlight_label="Codice di tracciamento",
        highlight_value=escape(tracking_code),
        cta_label="Vai alle tue spedizioni",
        cta_url=area_url,
    )
    text_body = (
        f"Ciao {name},\n\nla spedizione {tracking_code} è stata creata e l'etichetta è pronta.\n"
        f"Corriere: {courier}\nTratta: {origin} -> {dest}\nDestinatario: {recipient_name}\n\n"
        f"Scarica l'etichetta da: {area_url}\n\nMUVPACK\n"
    )
    return _send(
        to_email,
        f"Etichetta pronta - Spedizione {tracking_code}",
        text_body,
        html_body,
        attachment=attachment,
        attachment_name=attachment_name,
    )
