from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import COOKIE_SECURE, SESSION_COOKIE, SESSION_MAX_AGE, SESSION_SAMESITE
from ..database import get_db
from ..deps import get_active_user, get_optional_user
from ..models import User
from ..notify import send_password_link_email, send_signup_email
from ..schemas import (
    ChangePasswordBody,
    ForgotPasswordBody,
    LoginRequest,
    PasswordTokenInfo,
    SetPasswordBody,
    SignupRequest,
    UserPublic,
)
from ..security import (
    PASSWORD_TOKEN_MAX_AGE,
    create_password_token,
    create_session_token,
    hash_password,
    hash_password_token,
    verify_password,
)
from ..serializers import user_public

router = APIRouter(prefix="/auth", tags=["auth"])

VAT_RE = re.compile(r"^(IT)?\d{11}$")


def _set_session(response: Response, user: User) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=create_session_token(user.id),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite=SESSION_SAMESITE,
        secure=COOKIE_SECURE,
        path="/",
    )


@router.get("/me", response_model=UserPublic | None)
def me(user: User | None = Depends(get_optional_user)):
    return user_public(user) if user else None


@router.post("/login", response_model=UserPublic)
def login(body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Email o password non validi")
    if user.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account sospeso")
    _set_session(response, user)
    return user_public(user)


@router.post("/signup", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
def signup(body: SignupRequest, response: Response, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    account_type = body.account_type
    contact_name = (body.contact_name or "").strip() or None
    vat = (body.vat_number or "").replace(" ", "").upper()
    if account_type == "azienda":
        if not VAT_RE.match(vat):
            raise HTTPException(status_code=422, detail="Partita IVA non valida")
    else:
        vat = ""
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Email gia registrata")
    if account_type == "azienda" and db.scalar(select(User).where(User.vat_number == vat)):
        raise HTTPException(status_code=409, detail="Partita IVA gia registrata")

    company_name = (body.company_name or "").strip() if account_type == "azienda" else (contact_name or "")

    user = User(
        email=email,
        password_hash=hash_password(body.password),
        role="reseller",
        account_type=account_type,
        company_name=company_name,
        vat_number=vat,
        contact_name=contact_name,
        phone=(body.phone or "").strip() or None,
        address=(body.address or "").strip() or None,
        wallet_balance=0.0,
        status="active",
        self_registered=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    send_signup_email(user)
    _set_session(response, user)
    return user_public(user)


def issue_password_token(user: User, kind: str = "invite") -> str:
    """Genera un link monouso (invito o reset) e salva solo l'hash nel database."""
    raw, hashed = create_password_token()
    user.password_token_hash = hashed
    user.password_token_kind = kind
    user.password_token_expires = datetime.now(timezone.utc) + timedelta(seconds=PASSWORD_TOKEN_MAX_AGE)
    return raw


def _user_for_token(db: Session, token: str) -> User:
    user = db.scalar(select(User).where(User.password_token_hash == hash_password_token(token)))
    if user is None or user.password_token_expires is None:
        raise HTTPException(status_code=404, detail="Link non valido o scaduto")
    expires = user.password_token_expires
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail="Link scaduto: richiedine uno nuovo")
    return user


@router.get("/password-token/{token}", response_model=PasswordTokenInfo)
def password_token_info(token: str, db: Session = Depends(get_db)):
    user = _user_for_token(db, token)
    kind = user.password_token_kind if user.password_token_kind in ("invite", "reset") else "reset"
    return PasswordTokenInfo(email=user.email, company_name=user.company_name, kind=kind)


@router.post("/password-token/{token}", response_model=UserPublic)
def set_password_with_token(
    token: str,
    body: SetPasswordBody,
    response: Response,
    db: Session = Depends(get_db),
):
    user = _user_for_token(db, token)
    if user.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account sospeso")
    user.password_hash = hash_password(body.password)
    user.must_set_password = False
    user.password_token_hash = None
    user.password_token_kind = None
    user.password_token_expires = None
    db.commit()
    db.refresh(user)
    _set_session(response, user)
    return user_public(user)


@router.post("/forgot-password")
def forgot_password(
    body: ForgotPasswordBody,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if user is not None and user.role == "reseller" and user.status == "active":
        raw = issue_password_token(user, "reset")
        db.commit()
        background.add_task(send_password_link_email, user, raw, "reset")
    # Risposta identica anche se l'email non esiste (evita enumerazione account).
    return {"ok": True}


@router.post("/change-password")
def change_password(
    body: ChangePasswordBody,
    user: User = Depends(get_active_user),
    db: Session = Depends(get_db),
):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Password attuale non corretta")
    user.password_hash = hash_password(body.new_password)
    user.must_set_password = False
    db.commit()
    return {"ok": True}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/", samesite=SESSION_SAMESITE, secure=COOKIE_SECURE)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
