from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .. import moovexpress as mx
from ..database import get_db
from ..deps import get_active_user
from ..geo import city_for_cap
from ..moovexpress_integration import courier_from_contract, moovexpress_list_id, packages_for
from ..models import User
from ..pricing import _markup_amount, effective_rate_markup
from ..schemas import MoovExpressCheckoutRequest, MoovExpressCheckoutResponse
from ..shipments import record_moovexpress_shipment

router = APIRouter(prefix="/moovexpress", tags=["moovexpress"])
logger = logging.getLogger("muvpack.moovexpress.routes")


def _account_or_error() -> dict:
    if not mx.enabled():
        raise HTTPException(status_code=503, detail="Servizio Poste Italiane V non configurato")
    account = mx.get_account(force=True)
    if not account:
        raise HTTPException(status_code=503, detail="Servizio Poste Italiane V non disponibile")
    return account


@router.get("/account")
def account_info(_: User = Depends(get_active_user)):
    account = _account_or_error()
    return {
        "contratto": account.get("contratto"),
        "contratto_attivo": bool(account.get("contratto_attivo", True)),
        "listino_attivo": bool(account.get("listino_attivo", True)),
        "credito": account.get("credito"),
        "valuta": account.get("valuta", "EUR"),
        "consegna": account.get("consegna") or {},
        "servizi_accessori": account.get("servizi_accessori") or [],
    }


@router.get("/delivery-points")
def delivery_points(
    cap: str = Query(..., min_length=5, max_length=5),
    _: User = Depends(get_active_user),
):
    value = cap.strip()
    if not (value.isdigit() and len(value) == 5):
        raise HTTPException(status_code=422, detail="CAP non valido")
    account = _account_or_error()
    consegna = account.get("consegna") or {}
    if consegna.get("tipo") != "punto":
        return {"tipo_punto": None, "points": []}
    try:
        data = mx.delivery_points(value)
    except mx.MoovExpressError as exc:
        raise HTTPException(status_code=502, detail=exc.message) from exc
    points = []
    for point in data.get("points") or []:
        if not isinstance(point, dict):
            continue
        # Rimandiamo al portale il punto completo (come ricevuto), aggiungendo
        # solo i campi attesi dal frontend.
        full = dict(point)
        full.update(
            {
                "code": point.get("code"),
                "type": point.get("type"),
                "name": point.get("name"),
                "address": point.get("address"),
                "postalCode": point.get("postalCode"),
                "city": point.get("city"),
                "province": point.get("province"),
                "distanceKm": point.get("distanceKm"),
            }
        )
        points.append(full)
    return {"tipo_punto": data.get("tipo_punto"), "points": points}


@router.post("/checkout", response_model=MoovExpressCheckoutResponse)
def checkout(
    body: MoovExpressCheckoutRequest,
    user: User = Depends(get_active_user),
    db: Session = Depends(get_db),
):
    if user.role not in ("admin", "reseller"):
        raise HTTPException(status_code=403, detail="Accesso non consentito")
    if body.is_pallet:
        raise HTTPException(status_code=422, detail="Poste Italiane V non supporta i pallet")

    account = _account_or_error()
    if not account.get("contratto_attivo", True) or not account.get("listino_attivo", True):
        raise HTTPException(status_code=409, detail="Contratto Poste Italiane V non attivo")
    consegna = account.get("consegna") or {}
    requires_point = consegna.get("tipo") == "punto"
    if requires_point and not body.delivery_point:
        raise HTTPException(status_code=422, detail="Seleziona il punto di ritiro per il destinatario")
    dropoff_type = (body.dropoff_type or "").strip() or None
    if consegna.get("deposito_obbligatorio"):
        allowed_dropoff = [str(t) for t in (consegna.get("tipi_deposito") or [])]
        if not dropoff_type and allowed_dropoff:
            dropoff_type = allowed_dropoff[0]
        if not dropoff_type:
            raise HTTPException(status_code=422, detail="Seleziona il punto di deposito del pacco")
        if allowed_dropoff and dropoff_type not in allowed_dropoff:
            raise HTTPException(status_code=422, detail="Tipo di deposito non valido")

    dest_province = mx.province_for_cap(body.dest_cap, body.dest_city)
    origin_province = mx.province_for_cap(body.origin_cap, body.origin_city)
    if not dest_province:
        raise HTTPException(status_code=422, detail="Provincia non trovata per il CAP destinazione")
    if not origin_province:
        raise HTTPException(status_code=422, detail="Provincia non trovata per il CAP mittente")

    packages = packages_for(body)
    ship_to = {
        "name": body.recipient_name.strip(),
        "street1": body.recipient_address.strip(),
        "city": (body.dest_city or city_for_cap(body.dest_cap)).strip(),
        "state": dest_province,
        "postalCode": body.dest_cap,
        "country": "IT",
    }
    if body.recipient_email:
        ship_to["email"] = body.recipient_email
    if body.recipient_phone:
        ship_to["phone"] = body.recipient_phone
    ship_from = {
        "name": body.sender_name.strip(),
        "street1": body.sender_address.strip(),
        "city": (body.origin_city or city_for_cap(body.origin_cap)).strip(),
        "state": origin_province,
        "postalCode": body.origin_cap,
        "country": "IT",
    }
    if body.sender_email:
        ship_from["email"] = body.sender_email
    if body.sender_phone:
        ship_from["phone"] = body.sender_phone

    contract = str(account.get("contratto") or "MoovExpress")
    try:
        rate = mx.rates(packages, ship_to)
        contract = str(rate.get("contratto") or contract)
        base_expected = float(rate.get("prezzo") or 0)
    except mx.MoovExpressError as exc:
        raise HTTPException(status_code=502, detail=exc.message) from exc

    courier = courier_from_contract(contract)
    list_id = moovexpress_list_id(contract)
    if user.role == "admin":
        rule_type, rule_value = ("percent", 0.0)
    else:
        rule_type, rule_value = effective_rate_markup(db, user, list_id, courier)
    expected_markup = _markup_amount(rule_type, rule_value, base_expected)
    expected_selling = round(base_expected + expected_markup, 2)
    if user.role != "admin" and user.wallet_balance < expected_selling:
        raise HTTPException(
            status_code=402,
            detail="Saldo insufficiente: ricarica il portafoglio",
        )

    payload: dict = {
        "packages": packages,
        "shipFrom": ship_from,
        "shipTo": ship_to,
        "contenuto": (body.description or "Merce").strip()[:100],
    }
    if requires_point and body.delivery_point:
        payload["deliveryPoint"] = body.delivery_point
    if dropoff_type:
        payload["dropoffType"] = dropoff_type

    try:
        remote = mx.create_shipment(payload)
    except mx.MoovExpressError as exc:
        status = exc.status_code or 502
        if status == 401:
            raise HTTPException(status_code=502, detail="API key Poste Italiane V non valida") from exc
        if status == 402:
            raise HTTPException(status_code=402, detail="Credito Poste Italiane V insufficiente: contatta MUVPACK") from exc
        if status == 429:
            raise HTTPException(status_code=429, detail=exc.message) from exc
        if status in (400, 409, 422):
            raise HTTPException(status_code=422, detail=exc.message) from exc
        logger.warning("MoovExpress checkout errore upstream: %s", exc.message)
        raise HTTPException(status_code=502, detail="Creazione spedizione Poste Italiane V non riuscita") from exc

    try:
        base_price = float(remote.get("prezzo") or remote.get("costo_totale") or base_expected)
    except (TypeError, ValueError):
        base_price = base_expected
    markup_amount = _markup_amount(rule_type, rule_value, base_price)
    selling_price = round(base_price + markup_amount, 2)

    local = record_moovexpress_shipment(
        db,
        user,
        body,
        remote,
        selling_price=selling_price,
        base_price=base_price,
    )
    if local is None:
        raise HTTPException(status_code=502, detail="Spedizione creata ma non registrata")

    tracking = local.tracking_code
    base_prefix = "admin" if user.role == "admin" else "reseller"
    return MoovExpressCheckoutResponse(
        status="submitted",
        message="Spedizione MoovExpress creata",
        reference=contract,
        tracking_number=tracking,
        shipment_id=local.id,
        label_url=f"/api/{base_prefix}/shipments/{local.id}/label",
    )
