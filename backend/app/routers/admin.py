from __future__ import annotations

import logging
import secrets
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import notifications as notifications_service
from ..database import get_db
from ..deps import require_admin
from ..models import (
    Contact,
    MarkupRule,
    Notification,
    PalletRate,
    Payment,
    RateListMarkup,
    Shipment,
    Ticket,
    TravelBoxRateList,
    User,
    WalletTx,
    new_id,
)
from ..notify import send_password_link_email, send_wallet_email
from ..pdfs import labels_pdf, month_bounds
from ..pricing import (
    COURIERS,
    DEFAULT_PALLET_RATES,
    client_overrides,
    pallet_price,
    standard_rules,
    zones_payload,
)
from ..schemas import (
    AdminKpis,
    AdminMonth,
    AdminChargeBody,
    AdminChargeResponse,
    AdminNotificationOut,
    AdminScopeKpis,
    AdminWallet,
    AdminWalletTopupBody,
    NotificationSendBody,
    NotificationSendResult,
    ClientCreate,
    ClientMarkup,
    ClientMarkupBody,
    ClientRateMarkup,
    ClientRow,
    ClientStatusBody,
    CourierSplit,
    MarkupRule as MarkupRuleOut,
    MarkupRulesBody,
    PalletRate as PalletRateOut,
    PalletRatesBody,
    PalletRatesResponse,
    ResellerShipment,
    ShipmentCreate,
    ShipmentDetailOut,
    WalletAdjustBody,
)
from ..routers.auth import issue_password_token
from ..security import hash_password
from ..travelbox_quotes import clear_quote_cache
from ..serializers import client_row, shipment_detail_out, shipment_out, wallet_tx_out
from ..shipments import (
    advance_tracking,
    create_shipment,
    is_moovexpress_shipment,
    is_travelbox_shipment,
    moovexpress_label,
    refresh_pickup_code,
    refresh_moovexpress_shipment,
    remove_travelbox_cart_item,
    sync_travelbox_shipments_background,
    travelbox_label,
)

router = APIRouter(prefix="/admin", tags=["admin"])
logger = logging.getLogger("muvpack.admin")

COURIER_ORDER = ["poste", "brt", "dhl"]


def _month_key(value: datetime) -> str:
    return value.strftime("%Y-%m")


def _scope_kpis(shipments: list[Shipment]) -> AdminScopeKpis:
    revenue = sum(s.price for s in shipments)
    costs = sum(s.base_cost + s.fuel_surcharge for s in shipments)
    profit = revenue - costs

    now = datetime.now(timezone.utc)
    monthly: list[AdminMonth] = []
    for offset in range(5, -1, -1):
        year, month = now.year, now.month - offset
        while month <= 0:
            month += 12
            year -= 1
        key = f"{year:04d}-{month:02d}"
        selected = [s for s in shipments if _month_key(s.created_at) == key]
        monthly.append(
            AdminMonth(
                month=key,
                revenue=round(sum(s.price for s in selected), 2),
                costs=round(sum(s.base_cost + s.fuel_surcharge for s in selected), 2),
            )
        )

    by_courier = [
        CourierSplit(
            courier=courier,  # type: ignore[arg-type]
            shipments=sum(1 for s in shipments if s.courier == courier),
            revenue=round(sum(s.price for s in shipments if s.courier == courier), 2),
        )
        for courier in COURIER_ORDER
    ]

    return AdminScopeKpis(
        revenue=round(revenue, 2),
        costs=round(costs, 2),
        profit=round(profit, 2),
        margin_pct=round(profit / revenue * 100, 1) if revenue else 0.0,
        shipments=len(shipments),
        monthly=monthly,
        by_courier=by_courier,
    )


def _client_row(db: Session, user: User) -> ClientRow:
    shipments = list(
        db.scalars(
            select(Shipment).where(
                Shipment.owner_id == user.id, Shipment.is_admin_shipment.is_(False)
            )
        )
    )
    courier_rules = client_overrides(db, user.id)
    courier_markups = [
        MarkupRuleOut(courier=courier, type=rule_type, value=rule_value)  # type: ignore[arg-type]
        for courier, (rule_type, rule_value) in courier_rules.items()
        if rule_value > 0
    ]
    rate_rows = db.execute(
        select(
            TravelBoxRateList.id,
            TravelBoxRateList.name,
            RateListMarkup.type,
            RateListMarkup.value,
        )
        .join(RateListMarkup, RateListMarkup.list_id == TravelBoxRateList.id)
        .where(RateListMarkup.client_id == user.id, RateListMarkup.value > 0)
        .order_by(TravelBoxRateList.name)
    ).all()
    rate_list_markups = [
        ClientRateMarkup(list_id=row[0], list_name=row[1] or row[0], type=row[2], value=row[3])  # type: ignore[arg-type]
        for row in rate_rows
    ]
    return client_row(
        user,
        shipments=len(shipments),
        revenue=sum(s.price for s in shipments),
        custom_markups=len(courier_rules),
        courier_markups=courier_markups,
        rate_list_markups=rate_list_markups,
    )


@router.get("/kpis", response_model=AdminKpis)
def kpis(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    shipments = list(db.scalars(select(Shipment)))
    admin_shipments = [s for s in shipments if s.is_admin_shipment]
    client_shipments = [s for s in shipments if not s.is_admin_shipment]
    active_clients_count = len(
        list(db.scalars(select(User.id).where(User.role == "reseller", User.status == "active")))
    )
    return AdminKpis(
        active_clients=active_clients_count,
        admin=_scope_kpis(admin_shipments),
        clients=_scope_kpis(client_shipments),
    )


@router.get("/notifications", response_model=list[AdminNotificationOut])
def admin_notifications(
    limit: int = Query(200, ge=1, le=500),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return notifications_service.list_all(db, limit=limit)


@router.post("/notifications", response_model=NotificationSendResult, status_code=201)
def send_admin_notification(
    body: NotificationSendBody,
    background: BackgroundTasks,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        created = notifications_service.send_notifications(db, user, body, background)
    except notifications_service.NotificationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return NotificationSendResult(created=created)


def _admin_wallet(user: User, db: Session) -> AdminWallet:
    rows = list(
        db.scalars(
            select(WalletTx)
            .where(WalletTx.user_id == user.id)
            .order_by(WalletTx.created_at.desc())
            .limit(20)
        )
    )
    return AdminWallet(
        balance=round(user.wallet_balance, 2),
        transactions=[wallet_tx_out(row) for row in rows],
    )


@router.get("/wallet", response_model=AdminWallet)
def get_admin_wallet(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _admin_wallet(user, db)


@router.post("/wallet/topup", response_model=AdminWallet)
def topup_admin_wallet(
    body: AdminWalletTopupBody,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    amount = round(body.amount, 2)
    user.wallet_balance = round(user.wallet_balance + amount, 2)
    db.add(
        WalletTx(
            user_id=user.id,
            type="topup",
            amount=amount,
            ref=None,
            note=body.note or "Ricarica conto super admin",
            balance_after=user.wallet_balance,
        )
    )
    db.commit()
    db.refresh(user)
    return _admin_wallet(user, db)


def _find_shipment_for_charge(db: Session, code: str) -> tuple[Shipment | None, str | None]:
    shipment = db.scalar(select(Shipment).where(Shipment.tracking_code == code))
    if shipment is not None:
        return shipment, None

    from travelbox.api import get_client

    from ..travelbox_quotes import client_lock

    today = date.today()
    start = date(today.year - 3, 1, 1).isoformat()
    end = (today + timedelta(days=1)).isoformat()
    remote_ref: str | None = None
    with client_lock:
        client = get_client()
        for filters in ({"numero_interno": code}, {"tracking": code}):
            rows = client.shipments(page=1, data_dal=start, data_al=end, **filters)
            for row in rows:
                if row.reference:
                    remote_ref = row.reference.strip().upper()
                    break
            if remote_ref:
                break
    if remote_ref is None:
        return None, None
    local = db.scalar(select(Shipment).where(Shipment.tracking_code == remote_ref))
    if local is not None:
        return local, None
    return None, remote_ref


@router.post("/charges", response_model=AdminChargeResponse)
def apply_charge(
    body: AdminChargeBody,
    background: BackgroundTasks,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    code = body.code.strip().upper()
    try:
        shipment, remote_ref = _find_shipment_for_charge(db, code)
    except Exception:
        logger.exception("Addebito: ricerca spedizione non riuscita")
        raise HTTPException(status_code=502, detail="Ricerca spedizione non disponibile")
    if shipment is None:
        if remote_ref:
            raise HTTPException(
                status_code=404,
                detail="Spedizione presente sul portale ma non associata a un profilo MUVPACK",
            )
        raise HTTPException(status_code=404, detail="Spedizione non trovata")

    owner = db.get(User, shipment.owner_id)
    if owner is None:
        raise HTTPException(status_code=404, detail="Profilo proprietario non trovato")

    amount = round(body.amount, 2)
    previous = round(owner.wallet_balance, 2)
    owner.wallet_balance = round(previous - amount, 2)
    note = body.note or f"Addebito spedizione {shipment.tracking_code}"
    db.add(
        WalletTx(
            user_id=owner.id,
            type="admin_adjust",
            amount=-amount,
            ref=shipment.tracking_code,
            note=note,
            balance_after=owner.wallet_balance,
        )
    )
    db.commit()
    db.refresh(owner)
    background.add_task(
        send_wallet_email,
        owner.email,
        owner.contact_name or owner.company_name,
        owner.role,
        amount,
        round(owner.wallet_balance, 2),
        note,
        "charge",
    )
    return AdminChargeResponse(
        shipment_id=shipment.id,
        tracking_code=shipment.tracking_code,
        recipient_name=shipment.recipient_name,
        owner_id=owner.id,
        owner_name=owner.company_name,
        owner_email=owner.email,
        owner_role=owner.role,
        amount=amount,
        previous_balance=previous,
        new_balance=round(owner.wallet_balance, 2),
        note=note,
    )


@router.get("/clients", response_model=list[ClientRow])
def clients(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    users = db.scalars(select(User).where(User.role == "reseller").order_by(User.created_at.desc()))
    return [_client_row(db, user) for user in users]


@router.post("/clients", response_model=ClientRow, status_code=201)
def create_client(
    body: ClientCreate,
    background: BackgroundTasks,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    email = body.email.strip().lower()
    vat = body.vat_number.replace(" ", "").upper()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Email gia registrata")
    if db.scalar(select(User).where(User.vat_number == vat)):
        raise HTTPException(status_code=409, detail="Partita IVA gia registrata")
    user = User(
        email=email,
        # Password casuale non comunicata: il cliente la sceglie dal link di invito.
        password_hash=hash_password(secrets.token_urlsafe(32)),
        role="reseller",
        account_type="azienda",
        company_name=body.company_name.strip(),
        vat_number=vat,
        wallet_balance=round(body.initial_balance, 2),
        status="active",
        self_registered=False,
        must_set_password=True,
    )
    db.add(user)
    db.flush()
    invite_token = issue_password_token(user, "invite")
    if body.initial_balance:
        db.add(
            WalletTx(
                user_id=user.id,
                type="admin_adjust",
                amount=round(body.initial_balance, 2),
                ref=None,
                note="Credito iniziale",
                balance_after=user.wallet_balance,
            )
        )
    db.commit()
    db.refresh(user)
    background.add_task(send_password_link_email, user, invite_token, "invite")
    return _client_row(db, user)


@router.post("/clients/{client_id}/invite", response_model=ClientRow)
def resend_client_invite(
    client_id: str,
    background: BackgroundTasks,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = _get_client(db, client_id)
    if user.status != "active":
        raise HTTPException(status_code=409, detail="Cliente sospeso: riattivalo prima di inviare l'invito")
    raw = issue_password_token(user, "invite")
    user.must_set_password = True
    db.commit()
    db.refresh(user)
    background.add_task(send_password_link_email, user, raw, "invite")
    return _client_row(db, user)


@router.patch("/clients/{client_id}/status", response_model=ClientRow)
def client_status(client_id: str, body: ClientStatusBody, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _get_client(db, client_id)
    user.status = body.status
    db.commit()
    db.refresh(user)
    return _client_row(db, user)


@router.delete("/clients/{client_id}", status_code=204)
def delete_client(
    client_id: str,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = _get_client(db, client_id)

    # Notifiche ricevute dal cliente e riferimenti come autore.
    for note in db.scalars(select(Notification).where(Notification.user_id == user.id)):
        db.delete(note)
    for note in db.scalars(select(Notification).where(Notification.created_by == user.id)):
        note.created_by = None

    for payment in db.scalars(select(Payment).where(Payment.user_id == user.id)):
        db.delete(payment)
    for tx in db.scalars(select(WalletTx).where(WalletTx.user_id == user.id)):
        db.delete(tx)
    for contact in db.scalars(select(Contact).where(Contact.user_id == user.id)):
        db.delete(contact)
    for rule in db.scalars(select(MarkupRule).where(MarkupRule.client_id == user.id)):
        db.delete(rule)
    for rule in db.scalars(select(RateListMarkup).where(RateListMarkup.client_id == user.id)):
        db.delete(rule)
    for ticket in db.scalars(select(Ticket).where(Ticket.client_id == user.id)):
        db.delete(ticket)
    for shipment in db.scalars(select(Shipment).where(Shipment.owner_id == user.id)):
        db.delete(shipment)

    db.delete(user)
    db.commit()
    clear_quote_cache()

    response = Response(status_code=204)
    return response


@router.post("/clients/{client_id}/wallet", response_model=ClientRow)
def adjust_wallet(
    client_id: str,
    body: WalletAdjustBody,
    background: BackgroundTasks,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = _get_client(db, client_id)
    amount = round(body.amount, 2)
    if amount == 0:
        raise HTTPException(status_code=422, detail="Importo non valido")
    user.wallet_balance = round(user.wallet_balance + amount, 2)
    db.add(
        WalletTx(
            user_id=user.id,
            type="admin_adjust",
            amount=amount,
            ref=None,
            note="Rettifica saldo amministrazione",
            balance_after=user.wallet_balance,
        )
    )
    db.commit()
    db.refresh(user)
    background.add_task(
        send_wallet_email,
        user.email,
        user.contact_name or user.company_name,
        user.role,
        abs(amount),
        round(user.wallet_balance, 2),
        "Rettifica saldo amministrazione",
        "topup" if amount > 0 else "charge",
    )
    return _client_row(db, user)


def _get_client(db: Session, client_id: str) -> User:
    user = db.get(User, client_id)
    if user is None or user.role != "reseller":
        raise HTTPException(status_code=404, detail="Cliente non trovato")
    return user


@router.get("/clients/{client_id}", response_model=ClientRow)
def client_detail(
    client_id: str, _: User = Depends(require_admin), db: Session = Depends(get_db)
):
    return _client_row(db, _get_client(db, client_id))


@router.get("/clients/{client_id}/shipments", response_model=list[ResellerShipment])
def client_shipments(
    client_id: str,
    background: BackgroundTasks,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    client = _get_client(db, client_id)
    background.add_task(sync_travelbox_shipments_background)
    rows = list(
        db.scalars(
            select(Shipment)
            .where(Shipment.owner_id == client.id, Shipment.is_admin_shipment.is_(False))
            .order_by(Shipment.created_at.desc())
        )
    )
    for shipment in rows:
        advance_tracking(db, shipment)
    return [shipment_out(s) for s in rows]


@router.get("/clients/{client_id}/markup", response_model=ClientMarkup)
def get_client_markup(client_id: str, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    _get_client(db, client_id)
    standard = standard_rules(db)
    overrides = client_overrides(db, client_id)
    return ClientMarkup(
        standard=[
            MarkupRuleOut(courier=c, type=standard[c][0], value=standard[c][1])  # type: ignore[arg-type]
            for c in COURIER_ORDER
        ],
        overrides=[
            MarkupRuleOut(courier=c, type=overrides[c][0], value=overrides[c][1])  # type: ignore[arg-type]
            for c in COURIER_ORDER
            if c in overrides
        ],
    )


@router.put("/clients/{client_id}/markup", response_model=ClientMarkup)
def set_client_markup(client_id: str, body: ClientMarkupBody, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    _get_client(db, client_id)
    _validate_rules(body.overrides)
    for row in db.scalars(select(MarkupRule).where(MarkupRule.client_id == client_id)):
        db.delete(row)
    for rule in body.overrides:
        db.add(MarkupRule(client_id=client_id, courier=rule.courier, type=rule.type, value=rule.value))
    db.commit()
    clear_quote_cache()
    return get_client_markup(client_id, _, db)


def _validate_rules(rules: list[MarkupRuleOut]) -> None:
    seen: set[str] = set()
    for rule in rules:
        if rule.courier in seen:
            raise HTTPException(status_code=422, detail="Regola duplicata per corriere")
        seen.add(rule.courier)


@router.get("/markup-rules", response_model=list[MarkupRuleOut])
def get_markup_rules(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    rules = standard_rules(db)
    return [
        MarkupRuleOut(courier=c, type=rules[c][0], value=rules[c][1])  # type: ignore[arg-type]
        for c in COURIER_ORDER
    ]


@router.put("/markup-rules", response_model=list[MarkupRuleOut])
def set_markup_rules(body: MarkupRulesBody, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    _validate_rules(body.rules)
    for row in db.scalars(select(MarkupRule).where(MarkupRule.client_id.is_(None))):
        db.delete(row)
    for rule in body.rules:
        db.add(MarkupRule(client_id=None, courier=rule.courier, type=rule.type, value=rule.value))
    db.commit()
    clear_quote_cache()
    return get_markup_rules(_, db)


@router.get("/pallet-rates", response_model=PalletRatesResponse)
def get_pallet_rates(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(PalletRate)))
    index = {(row.courier, row.zone): row.price for row in rows}
    rates = [
        PalletRateOut(courier=c, zone=z, price=index.get((c, z), DEFAULT_PALLET_RATES[(c, z)]))  # type: ignore[arg-type]
        for c in COURIER_ORDER
        for z in (1, 2, 3)
    ]
    return PalletRatesResponse(zones=zones_payload(), rates=rates)


@router.put("/pallet-rates", response_model=PalletRatesResponse)
def set_pallet_rates(body: PalletRatesBody, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    existing = {(row.courier, row.zone): row for row in db.scalars(select(PalletRate))}
    for rate in body.rates:
        row = existing.get((rate.courier, rate.zone))
        if row is None:
            db.add(PalletRate(courier=rate.courier, zone=rate.zone, price=rate.price))
        else:
            row.price = rate.price
    db.commit()
    clear_quote_cache()
    return get_pallet_rates(_, db)


def _admin_shipment(db: Session, shipment_id: str) -> Shipment:
    shipment = db.get(Shipment, shipment_id)
    if shipment is None or not shipment.is_admin_shipment:
        raise HTTPException(status_code=404, detail="Spedizione non trovata")
    return shipment


def _get_shipment(db: Session, shipment_id: str) -> Shipment:
    shipment = db.get(Shipment, shipment_id)
    if shipment is None:
        raise HTTPException(status_code=404, detail="Spedizione non trovata")
    return shipment


@router.get("/shipments", response_model=list[ResellerShipment])
def admin_shipments(
    background: BackgroundTasks,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    background.add_task(sync_travelbox_shipments_background)
    rows = list(
        db.scalars(
            select(Shipment)
            .where(Shipment.is_admin_shipment.is_(True))
            .order_by(Shipment.created_at.desc())
        )
    )
    for shipment in rows:
        advance_tracking(db, shipment)
    return [shipment_out(s) for s in rows]


@router.post("/shipments", response_model=ResellerShipment, status_code=201)
def create_admin_shipment(body: ShipmentCreate, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    shipment = create_shipment(db, user, body, as_admin=True)
    return shipment_out(shipment)


@router.get("/shipments/{shipment_id}", response_model=ShipmentDetailOut)
def admin_shipment_detail(
    shipment_id: str, _: User = Depends(require_admin), db: Session = Depends(get_db)
):
    shipment = _admin_shipment(db, shipment_id)
    if is_moovexpress_shipment(shipment):
        try:
            refresh_moovexpress_shipment(db, shipment)
        except Exception:
            logger.exception("MoovExpress: aggiornamento tracking non riuscito")
    else:
        refresh_pickup_code(db, shipment)
    return shipment_detail_out(shipment)


@router.delete("/shipments/{shipment_id}")
def delete_admin_shipment(
    shipment_id: str, _: User = Depends(require_admin), db: Session = Depends(get_db)
):
    shipment = _admin_shipment(db, shipment_id)
    if not is_travelbox_shipment(shipment):
        raise HTTPException(
            status_code=409, detail="Solo le spedizioni del portale possono essere eliminate"
        )
    if shipment.status != "creata":
        raise HTTPException(status_code=409, detail="Spedizione già confermata sul portale")
    try:
        removed = remove_travelbox_cart_item(shipment.tracking_code)
    except Exception:
        logger.exception("TravelBox: rimozione dal carrello non riuscita")
        raise HTTPException(
            status_code=502,
            detail="Impossibile rimuovere la spedizione dal carrello",
        )
    db.delete(shipment)
    db.commit()
    return {"ok": True, "removed_from_travelbox": removed}


@router.get("/shipments/{shipment_id}/label")
def admin_label(shipment_id: str, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    shipment = _get_shipment(db, shipment_id)
    if is_travelbox_shipment(shipment):
        content, media_type, filename = travelbox_label(db, shipment)
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    if is_moovexpress_shipment(shipment):
        try:
            content = moovexpress_label(shipment)
        except Exception:
            logger.exception("MoovExpress: etichetta non disponibile")
            raise HTTPException(status_code=502, detail="Etichetta Poste Italiane V non disponibile")
        return Response(
            content=content,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="etichetta-{shipment.tracking_code}.pdf"'},
        )
    return Response(
        content=labels_pdf([shipment]),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="etichetta-{shipment.tracking_code}.pdf"'},
    )


@router.get("/labels")
def admin_labels(ids: str = Query(...), _: User = Depends(require_admin), db: Session = Depends(get_db)):
    wanted = [part for part in ids.split(",") if part][:100]
    shipments = [
        s
        for s in (db.get(Shipment, part) for part in wanted)
        if s is not None and not is_travelbox_shipment(s) and not is_moovexpress_shipment(s)
    ]
    if not shipments:
        raise HTTPException(status_code=404, detail="Nessuna etichetta trovata")
    return Response(
        content=labels_pdf(shipments),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="etichette-muvpack.pdf"'},
    )
