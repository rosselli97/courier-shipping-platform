from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from travelbox.models import CreateShipmentResult, Shipment as TravelBoxShipment

from .config import SUPPORT_EMAIL
from .geo import city_for_cap
from .models import Contact, Shipment, TrackingEvent, User, WalletTx
from .notify import send_admin_new_shipment_email, send_label_ready_email, send_shipment_email
from .pdfs import labels_pdf
from .pricing import COURIERS, _markup_amount, billable_weight, effective_rate_markup, quote_for_courier
from .schemas import MoovExpressCheckoutRequest, ShipmentCreate, TravelBoxCheckoutRequest

TRAVELBOX_PREFIX = "TBC-"

logger = logging.getLogger("muvpack.travelbox.sync")

STAGES = [
    (timedelta(hours=0), "creata", "Spedizione creata", "origin"),
    (timedelta(hours=2), "in_transito", "Partita dal centro di smistamento", "origin"),
    (timedelta(hours=12), "in_transito", "In transito verso la destinazione", "hub"),
    (timedelta(hours=20), "in_consegna", "Affidata al corriere per la consegna", "dest"),
    (timedelta(hours=28), "consegnata", "Consegnata al destinatario", "dest"),
]


def ensure_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def next_tracking_code(db: Session) -> str:
    year = datetime.now(timezone.utc).year
    prefix = f"MVP{year}"
    count = db.scalar(
        select(func.count(Shipment.id)).where(Shipment.tracking_code.like(f"{prefix}%"))
    ) or 0
    counter = count + 1
    while True:
        code = f"{prefix}{counter:04d}"
        if not db.scalar(select(Shipment.id).where(Shipment.tracking_code == code)):
            return code
        counter += 1


def _touch_contact(db: Session, user: User, body: ShipmentCreate) -> None:
    contact = db.scalar(
        select(Contact).where(
            Contact.user_id == user.id,
            Contact.name == body.recipient_name,
            Contact.address == body.recipient_address,
            Contact.cap == body.dest_cap,
        )
    )
    now = datetime.now(timezone.utc)
    if contact is None:
        contact = Contact(
            user_id=user.id,
            name=body.recipient_name,
            address=body.recipient_address,
            cap=body.dest_cap,
            city=body.dest_city or city_for_cap(body.dest_cap),
            email=body.recipient_email,
            uses=1,
            last_used_at=now,
        )
        db.add(contact)
    else:
        contact.uses += 1
        contact.last_used_at = now
        if body.recipient_email:
            contact.email = body.recipient_email


def create_shipment(db: Session, user: User, body: ShipmentCreate, as_admin: bool) -> Shipment:
    if not as_admin:
        if user.status != "active":
            raise HTTPException(status_code=403, detail="Account sospeso")
    if body.courier not in COURIERS:
        raise HTTPException(status_code=422, detail="Corriere non disponibile per la creazione locale")

    quote = quote_for_courier(db, body, body.courier, user)
    if not as_admin and user.wallet_balance < quote.price:
        raise HTTPException(status_code=402, detail="Saldo insufficiente: ricarica il portafoglio")

    shipment = Shipment(
        tracking_code=next_tracking_code(db),
        owner_id=user.id,
        is_admin_shipment=as_admin,
        courier=body.courier,
        origin_cap=body.origin_cap,
        origin_city=body.origin_city or city_for_cap(body.origin_cap),
        dest_cap=body.dest_cap,
        dest_city=body.dest_city or city_for_cap(body.dest_cap),
        recipient_name=body.recipient_name.strip(),
        recipient_address=body.recipient_address.strip(),
        recipient_email=body.recipient_email,
        weight_kg=body.weight_kg,
        length_cm=body.length_cm,
        width_cm=body.width_cm,
        height_cm=body.height_cm,
        billable_weight_kg=quote.billable_weight,
        is_pallet=body.is_pallet,
        base_cost=quote.base_cost,
        fuel_surcharge=quote.fuel_surcharge,
        price=quote.price,
        status="creata",
        email_status="none",
    )
    db.add(shipment)
    db.flush()

    db.add(
        TrackingEvent(
            shipment_id=shipment.id,
            status="creata",
            description="Spedizione creata",
            location=shipment.origin_city,
            timestamp=datetime.now(timezone.utc),
        )
    )

    if not as_admin:
        user.wallet_balance = round(user.wallet_balance - quote.price, 2)
        db.add(
            WalletTx(
                user_id=user.id,
                type="shipment",
                amount=-quote.price,
                ref=shipment.tracking_code,
                note=f"Spedizione {shipment.courier.upper()}",
                balance_after=user.wallet_balance,
            )
        )

    _touch_contact(db, user, body)

    shipment.email_status = send_shipment_email(shipment)
    db.commit()
    db.refresh(shipment)
    if not as_admin:
        _send_label_email(db, shipment)
        _notify_admin_new_shipment(shipment)
    return shipment


def is_travelbox_shipment(shipment: Shipment) -> bool:
    return shipment.tracking_code.upper().startswith(TRAVELBOX_PREFIX)


def is_moovexpress_shipment(shipment: Shipment) -> bool:
    return getattr(shipment, "provider", "local") == "moovexpress"


MOOVEXPRESS_STATUS = {
    "in_lavorazione": "creata",
    "in_transito": "in_transito",
    "in_consegna": "in_consegna",
    "consegnata": "consegnata",
    "giacenza": "giacenza",
    "in_giacenza": "giacenza",
}


def moovexpress_status(value: str | None) -> str:
    return MOOVEXPRESS_STATUS.get((value or "").strip().lower(), "creata")


def moovexpress_label(shipment: Shipment) -> bytes:
    from . import moovexpress as mx

    ref = shipment.provider_ref or shipment.tracking_code
    return mx.get_label(ref)


def refresh_moovexpress_shipment(db: Session, shipment: Shipment) -> Shipment:
    """Aggiorna stato ed eventi dal tracking MoovExpress (senza bloccare la risposta)."""
    if not is_moovexpress_shipment(shipment):
        return shipment
    from . import moovexpress as mx

    data = mx.get_tracking(shipment.tracking_code)
    if not data:
        return shipment
    changed = False
    new_status = moovexpress_status(data.get("status"))
    current = shipment.status
    if new_status != current:
        # Non tornare indietro da consegnata.
        if current != "consegnata":
            shipment.status = new_status
            changed = True
    existing = {event.description for event in shipment.events}
    location = str(data.get("location") or shipment.origin_city or shipment.dest_city or "")
    for event in data.get("events") or []:
        if not isinstance(event, dict):
            continue
        description = str(
            event.get("description")
            or event.get("descrizione")
            or event.get("status")
            or event.get("stato")
            or ""
        ).strip()
        if not description or description in existing:
            continue
        raw_ts = event.get("timestamp") or event.get("date") or event.get("data")
        timestamp = datetime.now(timezone.utc)
        if isinstance(raw_ts, str) and raw_ts:
            try:
                timestamp = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=timezone.utc)
            except ValueError:
                pass
        db.add(
            TrackingEvent(
                shipment_id=shipment.id,
                status=moovexpress_status(event.get("status") or event.get("stato") or data.get("status")),
                description=description[:255],
                location=str(event.get("location") or location or "")[:128],
                timestamp=timestamp,
            )
        )
        existing.add(description)
        changed = True
    if changed:
        db.commit()
        db.refresh(shipment)
    return shipment


def record_moovexpress_shipment(
    db: Session,
    user: User,
    body: MoovExpressCheckoutRequest,
    remote: dict,
    *,
    selling_price: float,
    base_price: float,
) -> Shipment | None:
    from .moovexpress_integration import courier_from_contract

    tracking = str(
        remote.get("tracking") or remote.get("tracking_number") or remote.get("numero") or ""
    ).strip()
    ref = str(remote.get("id") or remote.get("shipment_id") or remote.get("numero") or "").strip()
    if not tracking:
        return None
    existing = db.scalar(select(Shipment).where(Shipment.tracking_code == tracking))
    if existing is not None:
        return existing
    contract = str(remote.get("contratto") or "")
    courier_id = courier_from_contract(contract)
    if courier_id not in COURIERS:
        courier_id = "poste"
    billable, _volumetric = billable_weight(body)
    shipment = Shipment(
        tracking_code=tracking,
        provider="moovexpress",
        provider_ref=ref or tracking,
        owner_id=user.id,
        is_admin_shipment=user.role == "admin",
        courier=courier_id,
        origin_cap=body.origin_cap,
        origin_city=body.origin_city or city_for_cap(body.origin_cap),
        dest_cap=body.dest_cap,
        dest_city=body.dest_city or city_for_cap(body.dest_cap),
        recipient_name=body.recipient_name.strip(),
        recipient_address=body.recipient_address.strip(),
        recipient_email=body.recipient_email,
        weight_kg=body.weight_kg,
        length_cm=body.length_cm,
        width_cm=body.width_cm,
        height_cm=body.height_cm,
        billable_weight_kg=billable,
        is_pallet=False,
        base_cost=round(base_price, 2),
        fuel_surcharge=0.0,
        price=round(selling_price, 2),
        status=moovexpress_status(remote.get("stato")),
        email_status="none",
    )
    db.add(shipment)
    db.flush()
    db.add(
        TrackingEvent(
            shipment_id=shipment.id,
            status="creata",
            description="Spedizione creata",
            location=shipment.origin_city,
            timestamp=datetime.now(timezone.utc),
        )
    )
    if user.role != "admin":
        user.wallet_balance = round(user.wallet_balance - selling_price, 2)
        db.add(
            WalletTx(
                user_id=user.id,
                type="shipment",
                amount=-selling_price,
                ref=shipment.tracking_code,
                note=f"Spedizione {courier_id.upper()}",
                balance_after=user.wallet_balance,
            )
        )
    _touch_contact(db, user, body)
    db.commit()
    db.refresh(shipment)
    if user.role != "admin":
        _send_label_email(db, shipment)
        _notify_admin_new_shipment(shipment)
    return shipment


def refresh_pickup_code(db: Session, shipment: Shipment) -> str | None:
    """Recupera dal portale il codice ritiro, se disponibile, e lo salva."""
    if shipment.pickup_code or not is_travelbox_shipment(shipment):
        return shipment.pickup_code

    from travelbox.api import get_client

    from .travelbox_quotes import client_lock

    try:
        with client_lock:
            detail = get_client().shipment_detail(shipment.tracking_code)
    except Exception:
        logger.exception("Lettura codice ritiro non riuscita")
        return shipment.pickup_code

    if detail.pickup_code and detail.pickup_code != shipment.pickup_code:
        shipment.pickup_code = detail.pickup_code
        db.commit()
        db.refresh(shipment)
    return shipment.pickup_code


_sync_lock = threading.Lock()
_last_sync = 0.0
SYNC_TTL = 120


def remove_travelbox_cart_item(reference: str) -> bool:
    from travelbox.api import get_client

    from .travelbox_quotes import client_lock

    with client_lock:
        return get_client().remove_from_cart(reference)


def sync_travelbox_shipments(db: Session, *, force: bool = False) -> dict:
    """Allinea le spedizioni TravelBox locali con lo stato del portale.

    - elimina le locali rimosse dal carrello (stato ANNULLATA)
    - aggiorna lo stato (pagata/trasmessa/consegnata...)
    - salva il token etichetta quando il portale lo espone
    """
    global _last_sync
    now = time.monotonic()
    with _sync_lock:
        if not force and now - _last_sync < SYNC_TTL:
            return {"skipped": True}

    local = list(db.scalars(select(Shipment).where(Shipment.tracking_code.like("TBC-%"))))
    if not local:
        _last_sync = now
        return {"local": 0, "deleted": 0, "updated": 0, "labels": 0}

    dates = [ensure_utc(shipment.created_at).date() for shipment in local]
    start = (min(dates) - timedelta(days=1)).isoformat()
    end = (date.today() + timedelta(days=1)).isoformat()

    from travelbox.api import get_client

    from .travelbox_quotes import client_lock

    remote_map = {}
    try:
        page = 1
        while page <= 20:
            before = len(remote_map)
            with client_lock:
                rows = get_client().shipments(page=page, data_dal=start, data_al=end)
            if not rows:
                break
            for row in rows:
                if row.reference:
                    remote_map[row.reference.strip().upper()] = row
            if len(remote_map) == before:
                break
            page += 1
    except Exception:
        logger.exception("TravelBox sync: elenco non disponibile")
        return {"error": True}

    deleted = 0
    updated = 0
    labels = 0
    label_ready: list[Shipment] = []
    for shipment in local:
        remote = remote_map.get(shipment.tracking_code.upper())
        if remote is None:
            continue
        status = (remote.status or "").upper()
        if "ANNULL" in status:
            db.delete(shipment)
            deleted += 1
            continue
        new_status = _travelbox_status(remote.status)
        if shipment.status != new_status:
            shipment.status = new_status
            updated += 1
        if remote.label_token and shipment.label_token != remote.label_token:
            shipment.label_token = remote.label_token
            labels += 1
            label_ready.append(shipment)

    db.commit()
    for shipment in label_ready:
        _send_label_email(db, shipment)
    _last_sync = time.monotonic()
    return {"local": len(local), "deleted": deleted, "updated": updated, "labels": labels}


def sync_travelbox_shipments_background() -> None:
    """Esegue il sync su una sessione dedicata, dopo aver risposto al client."""
    from .database import SessionLocal

    db = SessionLocal()
    try:
        sync_travelbox_shipments(db)
    except Exception:
        logger.exception("TravelBox sync in background non riuscito")
    finally:
        db.close()


def travelbox_label(db: Session, shipment: Shipment) -> tuple[bytes, str, str]:
    """Etichetta PDF reale da TravelBox, con token salvato o letto dal dettaglio."""
    from travelbox.api import get_client
    from travelbox.client import NotFound, UpstreamError

    from .travelbox_quotes import client_lock

    token = shipment.label_token
    if not token:
        try:
            with client_lock:
                detail = get_client().shipment_detail(shipment.tracking_code)
        except NotFound as exc:
            raise HTTPException(status_code=404, detail="Spedizione non trovata") from exc
        except UpstreamError as exc:
            raise HTTPException(status_code=502, detail="Errore dal portale corrieri") from exc
        token = detail.label_token
        if token:
            shipment.label_token = token
            db.commit()

    if not token:
        raise HTTPException(
            status_code=409,
            detail="Etichetta non ancora disponibile: completa il pagamento sul portale",
        )

    try:
        with client_lock:
            label = get_client().download_label(token)
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail="Impossibile scaricare l'etichetta dal portale") from exc

    return (
        label.content,
        label.content_type or "application/pdf",
        label.filename or f"etichetta-{shipment.tracking_code}.pdf",
    )


def _money_amount(money) -> float:
    if money is None:
        return 0.0
    try:
        return round(float(money.amount or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _travelbox_courier(value: str | None) -> str:
    text = (value or "").upper()
    if "POSTE" in text:
        return "poste"
    if "BRT" in text or "BARTOLINI" in text:
        return "brt"
    if "DHL" in text:
        return "dhl"
    if "FEDEX" in text:
        return "fedex"
    if "UPS" in text:
        return "ups"
    return "other"


SKIP_IMPORT_STATUSES = ("ANNULL", "RIFIUT", "IN ERRORE", "NON A BUON FINE")


def travelbox_status_importable(status: str | None) -> bool:
    text = (status or "").upper()
    return not any(marker in text for marker in SKIP_IMPORT_STATUSES)


def _travelbox_status(value: str | None) -> str:
    text = (value or "").upper()
    if "CONSEGNAT" in text:
        return "consegnata"
    if "IN CONSEGNA" in text:
        return "in_consegna"
    if any(marker in text for marker in ("GIACENZA", "DISPONIBILE PER IL RITIRO", "LASCIATO AVVISO")):
        return "giacenza"
    if any(
        marker in text
        for marker in ("IN TRANSITO", "TRASMESSA", "IN LAVORAZIONE", "IN FASE DI INVIO", "PARTITA")
    ):
        return "in_transito"
    return "creata"


def _parse_travelbox_date(value: str | None) -> datetime:
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        if not value:
            break
        try:
            return datetime.strptime(value.strip(), fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return datetime.now(timezone.utc)


def record_travelbox_history(
    db: Session,
    user: User,
    remote: TravelBoxShipment,
    detail: TravelBoxShipment | None = None,
) -> Shipment | None:
    """Importa una spedizione storica TravelBox nell'elenco MUVPACK.

    Il dettaglio (`/vedispedizione/{token}`) e' la fonte preferita per mittente,
    destinatario, colli e prezzi; se non e' disponibile si usa la riga di lista.
    """
    data = detail or remote
    reference = (data.reference or remote.reference or "").strip().upper()
    if not reference:
        reference = (data.tracking_number or remote.tracking_number or "").strip().upper()
    if not reference:
        return None
    if db.scalar(select(Shipment).where(Shipment.tracking_code == reference)) is not None:
        return None

    sender = data.sender or remote.sender
    recipient = data.recipient or remote.recipient
    packages = data.packages or []
    price = _money_amount(data.price) or _money_amount(remote.price)
    weight = data.chargeable_weight_kg or remote.chargeable_weight_kg or 0.0
    if not weight:
        weight = round(sum(package.weight_kg or 0 for package in packages), 2)
    first = packages[0] if packages else None
    service = (data.service or remote.service or "").lower()
    is_pallet = "pallet" in service or any(
        "pallet" in (package.type or "").lower() for package in packages
    )
    origin_city = (sender.city if sender else None) or (sender.name if sender else None) or "n/d"
    dest_city = (recipient.city if recipient else None) or (recipient.name if recipient else None) or "n/d"
    created_at = _parse_travelbox_date(data.created_at or remote.created_at)
    status_raw = remote.status or data.status
    status = _travelbox_status(status_raw)

    shipment = Shipment(
        tracking_code=reference,
        owner_id=user.id,
        is_admin_shipment=user.role == "admin",
        courier=_travelbox_courier(data.carrier or remote.carrier or service),
        origin_cap=(sender.postal_code if sender else None) or "00000",
        origin_city=origin_city,
        dest_cap=(recipient.postal_code if recipient else None) or "00000",
        dest_city=dest_city,
        recipient_name=(recipient.name if recipient else None) or "Destinatario",
        recipient_address=(recipient.street if recipient else None) or "",
        recipient_email=recipient.email if recipient else None,
        weight_kg=weight,
        length_cm=(first.length_cm if first else None) or 0.0,
        width_cm=(first.width_cm if first else None) or 0.0,
        height_cm=(first.height_cm if first else None) or 0.0,
        billable_weight_kg=weight,
        is_pallet=is_pallet,
        base_cost=price,
        fuel_surcharge=0.0,
        price=price,
        status=status,
        email_status="none",
        created_at=created_at,
    )
    db.add(shipment)
    db.flush()
    db.add(
        TrackingEvent(
            shipment_id=shipment.id,
            status=status,
            description=f"Importata dal portale corrieri (stato: {status_raw or 'n/d'})",
            location=origin_city,
            timestamp=created_at,
        )
    )
    db.commit()
    db.refresh(shipment)
    return shipment


def record_travelbox_shipment(
    db: Session,
    user: User,
    body: TravelBoxCheckoutRequest,
    result: CreateShipmentResult,
) -> Shipment | None:
    """Registra nell'elenco MUVPACK una spedizione creata su TravelBox.

    Il codice di tracking locale coincide con il riferimento TravelBox
    (`TBC-...`), cosi' la spedizione compare subito in "Spedizioni effettuate"
    e nella pagina di tracking. Per i rivenditori il prezzo di vendita
    (prezzo portale + ricarico) viene addebitato sul portafoglio; per l'admin
    non viene creato alcun movimento.
    """
    remote = result.shipment
    if remote is None or not remote.reference:
        return None

    reference = remote.reference.strip().upper()
    existing = db.scalar(select(Shipment).where(Shipment.tracking_code == reference))
    if existing is not None:
        return existing

    offer = result.offer
    price = _money_amount(offer.price if offer else None) or _money_amount(remote.price)
    net = _money_amount(offer.net_price if offer else None)
    tax = _money_amount(offer.tax if offer else None)
    base_cost = net if net > 0 else price
    courier_id = _travelbox_courier((offer.carrier if offer else None) or remote.carrier)
    markup = 0.0
    if body.apply_markup is False:
        markup = 0.0
    elif body.markup_type is not None and body.markup_value is not None:
        markup = _markup_amount(body.markup_type, body.markup_value, price)
    elif offer is not None:
        rule_type, rule_value = effective_rate_markup(db, user, offer.list_id, courier_id)
        markup = _markup_amount(rule_type, rule_value, price)
    selling_price = round(price + markup, 2)
    billable = (
        float(offer.weight_kg)
        if offer is not None and offer.weight_kg
        else billable_weight(body)[0]
    )

    shipment = Shipment(
        tracking_code=reference,
        label_token=remote.label_token,
        owner_id=user.id,
        is_admin_shipment=user.role == "admin",
        courier=courier_id,
        origin_cap=body.origin_cap,
        origin_city=body.origin_city or city_for_cap(body.origin_cap),
        dest_cap=body.dest_cap,
        dest_city=body.dest_city or city_for_cap(body.dest_cap),
        recipient_name=body.recipient_name.strip(),
        recipient_address=body.recipient_address.strip(),
        recipient_email=body.recipient_email,
        weight_kg=body.weight_kg,
        length_cm=body.length_cm,
        width_cm=body.width_cm,
        height_cm=body.height_cm,
        billable_weight_kg=billable,
        is_pallet=body.is_pallet,
        base_cost=base_cost,
        fuel_surcharge=tax,
        price=selling_price,
        status="creata",
        email_status="none",
    )
    db.add(shipment)
    db.flush()

    if user.role != "admin":
        user.wallet_balance = round(user.wallet_balance - selling_price, 2)
        db.add(
            WalletTx(
                user_id=user.id,
                type="shipment",
                amount=-selling_price,
                ref=reference,
                note=f"Spedizione {courier_id.upper()}",
                balance_after=user.wallet_balance,
            )
        )

    db.commit()
    db.refresh(shipment)
    if shipment.label_token:
        _send_label_email(db, shipment)
    if user.role != "admin":
        _notify_admin_new_shipment(shipment)
    return shipment


def _notify_admin_new_shipment(shipment: Shipment) -> None:
    """Avvisa l'amministrazione che un cliente ha creato una spedizione."""
    if not SUPPORT_EMAIL:
        return
    owner = shipment.owner
    if owner is None or owner.role == "admin":
        return
    courier = COURIERS.get(shipment.courier, {}).get("name", shipment.courier.upper())
    try:
        send_admin_new_shipment_email(
            SUPPORT_EMAIL,
            owner.company_name,
            owner.email,
            shipment.tracking_code,
            courier,
            shipment.origin_city,
            shipment.dest_city,
            shipment.recipient_name,
            shipment.price,
            is_travelbox_shipment(shipment),
        )
    except Exception:
        logger.exception("Invio email admin nuova spedizione non riuscito")


def _send_label_email(db: Session, shipment: Shipment) -> None:
    owner = shipment.owner
    if owner is None or owner.role == "admin" or not owner.email:
        return
    courier = COURIERS.get(shipment.courier, {}).get("name", shipment.courier.upper())
    attachment: bytes | None = None
    attachment_name: str | None = None
    try:
        if is_travelbox_shipment(shipment):
            content, _media_type, filename = travelbox_label(db, shipment)
            attachment = content
            attachment_name = filename
        elif is_moovexpress_shipment(shipment):
            attachment = moovexpress_label(shipment)
            attachment_name = f"etichetta-{shipment.tracking_code}.pdf"
        else:
            attachment = labels_pdf([shipment])
            attachment_name = f"etichetta-{shipment.tracking_code}.pdf"
    except Exception:
        logger.exception("Allegato etichetta non disponibile")
    try:
        send_label_ready_email(
            owner.email,
            owner.contact_name or owner.company_name,
            shipment.tracking_code,
            courier,
            shipment.origin_city,
            shipment.dest_city,
            shipment.recipient_name,
            attachment=attachment,
            attachment_name=attachment_name,
        )
    except Exception:
        logger.exception("Invio email etichetta non riuscito")


def advance_tracking(db: Session, shipment: Shipment) -> Shipment:
    # Le spedizioni TravelBox e MoovExpress hanno il tracking reale sul portale:
    # non va simulato localmente.
    if is_travelbox_shipment(shipment) or is_moovexpress_shipment(shipment):
        return shipment
    if shipment.status == "giacenza":
        return shipment
    created = ensure_utc(shipment.created_at)
    now = datetime.now(timezone.utc)
    elapsed = now - created
    existing = {event.description for event in shipment.events}
    changed = False
    current_status = shipment.status
    for offset, status, description, place in STAGES:
        if elapsed < offset or description in existing:
            continue
        location = {
            "origin": shipment.origin_city,
            "hub": f"Hub {shipment.origin_city}",
            "dest": shipment.dest_city,
        }[place]
        db.add(
            TrackingEvent(
                shipment_id=shipment.id,
                status=status,
                description=description,
                location=location,
                timestamp=created + offset,
            )
        )
        existing.add(description)
        current_status = status
        changed = True
    if changed:
        shipment.status = current_status
        db.commit()
        db.refresh(shipment)
    return shipment
