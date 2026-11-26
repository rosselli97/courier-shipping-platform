"""Pulizia produzione + creazione super admin.

Uso (PowerShell, dalla root del progetto):
    $env:MUVPACK_DATABASE_URL = & "$env:LOCALAPPDATA\\Google\\Cloud SDK\\google-cloud-sdk\\bin\\gcloud.cmd" secrets versions access latest --secret MUVPACK_DATABASE_URL --project project-9b6591b3-f966-445e-80e
    $env:PYTHONPATH = "C:\\Users\\Giuseppe\\Documents\\Default Project\\muvpack-backend"
    & "C:\\Users\\Giuseppe\\Documents\\Default Project\\muvpack-backend\\.venv\\Scripts\\python.exe" "C:\\Users\\Giuseppe\\Documents\\Default Project\\muvpack-backend\\scripts\\reset_production.py"

Elimina: utenti demo, spedizioni, tracking, contatti, wallet, ticket, notifiche, pagamenti.
Conserva: tariffe pallet, markup standard, listini TravelBox importati.
Crea: admin@muvpack.it con la password scelta (nascosta).
"""

from __future__ import annotations

import getpass
import os
import sys
from urllib.parse import urlparse

from sqlalchemy import text

from app.database import SessionLocal, engine
from app.models import User
from app.security import hash_password

ADMIN_EMAIL = "admin@muvpack.it"


def main() -> int:
    url = os.environ.get("MUVPACK_DATABASE_URL", "").strip()
    if not url.startswith(("postgres://", "postgresql://", "postgresql+psycopg2://")):
        print("ERRORE: MUVPACK_DATABASE_URL non impostata o non Postgres. Interrompo per sicurezza.")
        return 1

    parsed = urlparse(url.replace("postgresql+psycopg2://", "postgresql://"))
    print(f"Database: {parsed.hostname or '?'}/{parsed.path.lstrip('/') or '?'}")
    print("Verranno eliminati TUTTI gli account e i dati operativi (spedizioni, contatti, wallet, ticket, pagamenti).")
    print("Verranno conservati tariffe pallet, markup standard e listini TravelBox.")
    if input("Scrivi SI per continuare: ").strip().upper() != "SI":
        print("Annullato.")
        return 0

    password = getpass.getpass(f"Nuova password per {ADMIN_EMAIL}: ")
    if len(password) < 10:
        print("Password troppo corta: minimo 10 caratteri.")
        return 1
    if password != getpass.getpass("Ripeti la password: "):
        print("Le password non coincidono.")
        return 1

    statements = [
        "DELETE FROM tracking_events",
        "DELETE FROM shipments",
        "DELETE FROM ticket_messages",
        "DELETE FROM tickets",
        "DELETE FROM contacts",
        "DELETE FROM wallet_transactions",
        "DELETE FROM notifications",
        "DELETE FROM payments",
        "DELETE FROM markup_rules WHERE client_id IS NOT NULL",
        "DELETE FROM rate_list_markups WHERE client_id IS NOT NULL",
        "DELETE FROM users",
    ]
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))

    db = SessionLocal()
    try:
        admin = User(
            email=ADMIN_EMAIL,
            password_hash=hash_password(password),
            role="admin",
            company_name="MUVPACK",
            vat_number="00000000000",
            wallet_balance=0.0,
            status="active",
            self_registered=False,
        )
        db.add(admin)
        db.commit()
    finally:
        db.close()

    print(f"OK: database pulito e super admin creato ({ADMIN_EMAIL}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
