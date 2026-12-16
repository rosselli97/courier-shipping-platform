from __future__ import annotations

import logging
from typing import Any

from . import moovexpress as mx
from .models import User
from .pricing import _markup_amount, effective_rate_markup
from .schemas import CourierQuote, QuoteRequest
from sqlalchemy.orm import Session

logger = logging.getLogger("muvpack.moovexpress.quotes")

FRIENDLY = {
    "poste": "Poste Italiane",
    "brt": "BRT",
    "dhl": "DHL Express",
    "fedex": "FedEx",
    "ups": "UPS",
    "other": "Corriere",
}


def courier_from_contract(contract: str | None) -> str:
    low = (contract or "").lower()
    if "poste" in low or "postepay" in low or "punto poste" in low:
        return "poste"
    if "brt" in low:
        return "brt"
    if "dhl" in low:
        return "dhl"
    if "fedex" in low:
        return "fedex"
    if "ups" in low:
        return "ups"
    return "other"


def packages_for(req: QuoteRequest) -> list[dict[str, Any]]:
    pieces = max(1, int(req.pieces or 1))
    per_weight = req.weight_kg / pieces if pieces > 1 else req.weight_kg
    return [
        {
            "weight": round(per_weight, 3),
            "length": round(req.length_cm, 2),
            "width": round(req.width_cm, 2),
            "height": round(req.height_cm, 2),
        }
        for _ in range(pieces)
    ]


def build_moovexpress_quotes(req: QuoteRequest, user: User | None, db: Session | None) -> list[CourierQuote]:
    if user is None or not mx.enabled() or req.is_pallet:
        return []
    account = mx.account_ready()
    if not account:
        return []
    province = mx.province_for_cap(req.dest_cap)
    if not province:
        logger.info("MoovExpress: provincia non disponibile per CAP %s", req.dest_cap)
        return []
    packages = packages_for(req)
    try:
        rate = mx.rates(
            packages,
            {"postalCode": req.dest_cap, "state": province, "country": "IT"},
        )
    except mx.MoovExpressError:
        logger.warning("MoovExpress: tariffa non disponibile per %s", req.dest_cap, exc_info=True)
        return []
    try:
        prezzo = float(rate.get("prezzo") or 0)
    except (TypeError, ValueError):
        return []
    if prezzo <= 0:
        return []

    contract = str(rate.get("contratto") or account.get("contratto") or "MoovExpress")
    courier = courier_from_contract(contract)
    if db is not None:
        rule_type, rule_value = effective_rate_markup(db, user, None, courier)
        markup = _markup_amount(rule_type, rule_value, prezzo)
    else:
        markup = 0.0

    consegna = account.get("consegna") or {}
    features: list[str] = []
    if consegna.get("tipo") == "punto":
        features.append("Consegna in punto di ritiro")
    if consegna.get("deposito_obbligatorio"):
        features.append("Ritiro presso ufficio postale")
    zona = rate.get("zona")
    if zona:
        features.append(f"Zona {zona}")

    return [
        CourierQuote(
            id="moovexpress",
            courier=courier,  # type: ignore[arg-type]
            courier_name=FRIENDLY.get(courier, contract),
            service_name=contract,
            delivery_time="",
            features=features,
            base_cost=round(prezzo, 2),
            fuel_surcharge=0.0,
            markup=round(markup, 2),
            price=round(prezzo + markup, 2),
            source="moovexpress",
            price_includes_vat=True,
        )
    ]
