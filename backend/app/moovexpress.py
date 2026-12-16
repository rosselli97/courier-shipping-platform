from __future__ import annotations

import logging
import threading
import time
from typing import Any

import httpx

from .config import (
    MOOVEXPRESS_API_KEY,
    MOOVEXPRESS_BASE_URL,
    MOOVEXPRESS_ENABLED,
    MOOVEXPRESS_TIMEOUT,
)

logger = logging.getLogger("muvpack.moovexpress")


class MoovExpressError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def enabled() -> bool:
    return MOOVEXPRESS_ENABLED and bool(MOOVEXPRESS_API_KEY)


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {MOOVEXPRESS_API_KEY}"}


def _error_message(response: httpx.Response) -> str:
    try:
        data = response.json()
        if isinstance(data, dict):
            err = data.get("error") or data.get("message")
            if err:
                return str(err)
    except Exception:
        pass
    return f"Errore MoovExpress ({response.status_code})"


def _request(method: str, path: str, **kwargs: Any) -> Any:
    if not enabled():
        raise MoovExpressError("MoovExpress non configurato", 503)
    url = f"{MOOVEXPRESS_BASE_URL}{path}"
    try:
        response = httpx.request(
            method,
            url,
            headers=_headers(),
            timeout=MOOVEXPRESS_TIMEOUT,
            **kwargs,
        )
    except Exception as exc:
        logger.exception("MoovExpress: richiesta %s %s non riuscita", method, path)
        raise MoovExpressError("MoovExpress non raggiungibile", 502) from exc
    if response.status_code >= 400:
        raise MoovExpressError(_error_message(response), response.status_code)
    content_type = response.headers.get("content-type", "")
    if "application/pdf" in content_type or "octet-stream" in content_type:
        return response.content
    try:
        return response.json()
    except Exception:
        return response.content


_account_lock = threading.Lock()
_account_cache: tuple[float, dict[str, Any]] = (0.0, {})
ACCOUNT_TTL = 60.0
_rates_cache: dict[tuple, tuple[float, dict[str, Any]]] = {}
_rates_lock = threading.Lock()
RATES_TTL = 120.0
_points_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_points_lock = threading.Lock()
POINTS_TTL = 3600.0
_province_cache: dict[str, str] = {}
_province_lock = threading.Lock()
_cap_map: dict[str, str] | None = None
_city_map: dict[str, str] | None = None


def _normalize_city(value: str | None) -> str:
    import unicodedata

    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(text.replace("'", " ").replace("-", " ").split())


def get_account(force: bool = False) -> dict[str, Any] | None:
    global _account_cache
    if not enabled():
        return None
    now = time.monotonic()
    with _account_lock:
        cached_at, cached = _account_cache
        if not force and cached and now - cached_at < ACCOUNT_TTL:
            return cached
    try:
        data = _request("GET", "/account")
    except MoovExpressError:
        logger.warning("MoovExpress: account non disponibile", exc_info=True)
        return None
    if not isinstance(data, dict) or not data.get("ok", True):
        return None
    with _account_lock:
        _account_cache = (now, data)
    return data


def account_ready() -> dict[str, Any] | None:
    account = get_account()
    if not account:
        return None
    if not account.get("contratto_attivo", True) or not account.get("listino_attivo", True):
        return None
    return account


def rates(packages: list[dict[str, Any]], ship_to: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"packages": packages, "shipTo": ship_to}
    if extra:
        payload.update(extra)
    key = (
        tuple(
            sorted(
                (
                    round(float(p.get("weight") or 0), 3),
                    round(float(p.get("length") or 0), 2),
                    round(float(p.get("width") or 0), 2),
                    round(float(p.get("height") or 0), 2),
                )
                for p in packages
            )
        ),
        ship_to.get("postalCode"),
        ship_to.get("state"),
        ship_to.get("country"),
        tuple(sorted((extra or {}).items())),
    )
    now = time.monotonic()
    with _rates_lock:
        entry = _rates_cache.get(key)
        if entry and now < entry[0]:
            return entry[1]
    data = _request("POST", "/rates", json=payload)
    if not isinstance(data, dict):
        raise MoovExpressError("Risposta tariffe non valida", 502)
    with _rates_lock:
        _rates_cache[key] = (now + RATES_TTL, data)
    return data


def delivery_points(cap: str) -> dict[str, Any]:
    now = time.monotonic()
    with _points_lock:
        entry = _points_cache.get(cap)
        if entry and now < entry[0]:
            return entry[1]
    data = _request("GET", "/delivery-points", params={"postalCode": cap})
    if not isinstance(data, dict):
        raise MoovExpressError("Risposta punti non valida", 502)
    with _points_lock:
        _points_cache[cap] = (now + POINTS_TTL, data)
    return data


def create_shipment(payload: dict[str, Any]) -> dict[str, Any]:
    data = _request("POST", "/shipments", json=payload)
    if not isinstance(data, dict):
        raise MoovExpressError("Risposta creazione spedizione non valida", 502)
    return data


def get_label(ref: str) -> bytes:
    data = _request("GET", f"/shipments/{ref}/label")
    if isinstance(data, dict):
        # Alcune risposte possono restituire un URL; in tal caso lo scarichiamo.
        url = data.get("label_url") or data.get("url")
        if not url:
            raise MoovExpressError("Etichetta non disponibile", 404)
        if url.startswith("/"):
            url = f"{MOOVEXPRESS_BASE_URL.split('/api/v1')[0]}{url}"
        try:
            response = httpx.get(url, headers=_headers(), timeout=MOOVEXPRESS_TIMEOUT)
        except Exception as exc:
            raise MoovExpressError("Download etichetta non riuscito", 502) from exc
        if response.status_code >= 400:
            raise MoovExpressError(_error_message(response), response.status_code)
        return response.content
    return data


def get_tracking(tracking: str) -> dict[str, Any] | None:
    if not enabled():
        return None
    try:
        data = _request("GET", f"/tracking/{tracking}")
    except MoovExpressError:
        logger.warning("MoovExpress: tracking %s non disponibile", tracking, exc_info=True)
        return None
    return data if isinstance(data, dict) else None


def province_for_cap(cap: str, city: str | None = None) -> str:
    """Provincia (sigla) ricavata dal CAP o dal comune; fallback su anagrafica comuni e su 'XX'."""
    value = (cap or "").strip()
    if len(value) != 5 or not value.isdigit():
        return ""
    with _province_lock:
        cached = _province_cache.get(value)
    if cached:
        return cached
    # 1) Tabella statica CAP -> sigla provincia.
    try:
        import json
        from pathlib import Path

        global _cap_map, _city_map
        data_dir = Path(__file__).resolve().parent / "data"
        if _cap_map is None:
            path = data_dir / "cap_province.json"
            _cap_map = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        mapped = str(_cap_map.get(value) or "").strip().upper()
        if len(mapped) == 2:
            with _province_lock:
                _province_cache[value] = mapped
            return mapped
        # 2) Tabella statica nome comune -> sigla provincia.
        if city:
            if _city_map is None:
                path = data_dir / "city_province.json"
                _city_map = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            by_city = str(_city_map.get(_normalize_city(city)) or "").strip().upper()
            if len(by_city) == 2:
                with _province_lock:
                    _province_cache[value] = by_city
                return by_city
    except Exception:
        logger.warning("MoovExpress: tabella CAP non leggibile", exc_info=True)
    # 2) Anagrafica comuni TravelBox.
    try:
        from travelbox.api import get_client

        from .travelbox_quotes import client_lock

        with client_lock:
            rows = get_client().comuni(value)
        for row in rows:
            prov = str(row.get("provincia") or "").strip().upper()
            if len(prov) == 2:
                with _province_lock:
                    _province_cache[value] = prov
                return prov
    except Exception:
        logger.warning("MoovExpress: provincia non trovata per CAP %s", value, exc_info=True)
    # 3) Fallback: il portale accetta anche sigle generiche per il calcolo zona.
    with _province_lock:
        _province_cache[value] = "XX"
    return "XX"


def clear_cache() -> None:
    with _rates_lock:
        _rates_cache.clear()
    with _points_lock:
        _points_cache.clear()
    with _account_lock:
        global _account_cache
        _account_cache = (0.0, {})
