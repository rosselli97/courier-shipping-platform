from __future__ import annotations

from datetime import datetime, timezone

from .models import Contact, Notification, Shipment, Ticket, User, WalletTx
from .pricing import COURIERS
from .schemas import (
    AdminNotificationOut,
    ClientRow,
    ContactOut,
    NotificationOut,
    ResellerShipment,
    ShipmentDetailOut,
    TicketDetail,
    TicketMessageOut,
    TicketSummary,
    TrackingEventOut,
    UserPublic,
    WalletTxOut,
)


def iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def user_public(user: User) -> UserPublic:
    return UserPublic(
        id=user.id,
        email=user.email,
        role=user.role,  # type: ignore[arg-type]
        company_name=user.company_name,
        account_type=user.account_type if user.account_type in ("privato", "azienda") else "azienda",  # type: ignore[arg-type]
        wallet_balance=round(user.wallet_balance, 2),
        status=user.status,  # type: ignore[arg-type]
    )


def shipment_source(shipment: Shipment) -> str:
    if shipment.tracking_code.upper().startswith("TBC-"):
        return "travelbox"
    if getattr(shipment, "provider", "local") == "moovexpress":
        return "moovexpress"
    return "local"


def shipment_out(shipment: Shipment) -> ResellerShipment:
    source = shipment_source(shipment)
    return ResellerShipment(
        id=shipment.id,
        tracking_code=shipment.tracking_code,
        courier=shipment.courier,  # type: ignore[arg-type]
        origin_cap=shipment.origin_cap,
        origin_city=shipment.origin_city,
        dest_cap=shipment.dest_cap,
        dest_city=shipment.dest_city,
        recipient_name=shipment.recipient_name,
        weight_kg=shipment.weight_kg,
        price=round(shipment.price, 2),
        status=shipment.status,  # type: ignore[arg-type]
        created_at=iso(shipment.created_at),
        email_status=shipment.email_status,  # type: ignore[arg-type]
        is_pallet=shipment.is_pallet,
        source=source,  # type: ignore[arg-type]
        label_available=(
            source != "travelbox"
            or bool(shipment.label_token)
            or shipment.status != "creata"
        ),
    )


HIDDEN_EVENT_PREFIXES = ("Spedizione creata sul portale corrieri",)


def visible_events(shipment: Shipment):
    return [
        event
        for event in shipment.events
        if not event.description.startswith(HIDDEN_EVENT_PREFIXES)
    ]


def shipment_detail_out(shipment: Shipment) -> ShipmentDetailOut:
    courier = COURIERS.get(shipment.courier, {})
    owner = shipment.owner
    source = shipment_source(shipment)
    return ShipmentDetailOut(
        id=shipment.id,
        tracking_code=shipment.tracking_code,
        courier=shipment.courier,  # type: ignore[arg-type]
        courier_name=courier.get("name", shipment.courier.upper()),
        status=shipment.status,  # type: ignore[arg-type]
        source=source,  # type: ignore[arg-type]
        created_at=iso(shipment.created_at),
        email_status=shipment.email_status,  # type: ignore[arg-type]
        is_pallet=shipment.is_pallet,
        price=round(shipment.price, 2),
        base_cost=round(shipment.base_cost, 2),
        fuel_surcharge=round(shipment.fuel_surcharge, 2),
        weight_kg=shipment.weight_kg,
        billable_weight_kg=shipment.billable_weight_kg,
        dimensions_cm=f"{shipment.length_cm:g} × {shipment.width_cm:g} × {shipment.height_cm:g} cm",
        origin_cap=shipment.origin_cap,
        origin_city=shipment.origin_city,
        dest_cap=shipment.dest_cap,
        dest_city=shipment.dest_city,
        recipient_name=shipment.recipient_name,
        recipient_address=shipment.recipient_address,
        recipient_email=shipment.recipient_email,
        pickup_code=shipment.pickup_code,
        label_available=(
            source != "travelbox"
            or bool(shipment.label_token)
            or shipment.status != "creata"
        ),
        owner_id=owner.id if owner else shipment.owner_id,
        owner_name=owner.company_name if owner else "",
        owner_email=owner.email if owner else "",
        owner_role=owner.role if owner else "",
        events=[
            TrackingEventOut(
                status=event.status,  # type: ignore[arg-type]
                description=event.description,
                location=event.location,
                timestamp=iso(event.timestamp),
            )
            for event in visible_events(shipment)
        ],
    )


def wallet_tx_out(tx: WalletTx) -> WalletTxOut:
    return WalletTxOut(
        id=tx.id,
        type=tx.type,  # type: ignore[arg-type]
        amount=round(tx.amount, 2),
        ref=tx.ref,
        note=tx.note,
        created_at=iso(tx.created_at),
        balance_after=round(tx.balance_after, 2),
    )


def contact_out(contact: Contact) -> ContactOut:
    return ContactOut(
        id=contact.id,
        name=contact.name,
        address=contact.address,
        cap=contact.cap,
        city=contact.city,
        email=contact.email,
        uses=contact.uses,
        last_used_at=iso(contact.last_used_at),
    )


def notification_out(notification: Notification, sender_name: str | None = None) -> NotificationOut:
    return NotificationOut(
        id=notification.id,
        title=notification.title,
        body=notification.body,
        created_at=iso(notification.created_at),
        read_at=iso(notification.read_at) if notification.read_at else None,
        sender_name=sender_name,
    )


def admin_notification_out(
    notification: Notification, recipient: User | None, sender_name: str | None = None
) -> AdminNotificationOut:
    base = notification_out(notification, sender_name)
    return AdminNotificationOut(
        **base.model_dump(),
        recipient_id=notification.user_id,
        recipient_name=recipient.company_name if recipient else "",
        recipient_email=recipient.email if recipient else "",
        recipient_role=recipient.role if recipient else "reseller",  # type: ignore[arg-type]
    )


def client_row(
    user: User,
    shipments: int,
    revenue: float,
    custom_markups: int,
    courier_markups=None,
    rate_list_markups=None,
) -> ClientRow:
    return ClientRow(
        id=user.id,
        email=user.email,
        company_name=user.company_name,
        vat_number=user.vat_number,
        account_type=user.account_type if user.account_type in ("privato", "azienda") else "azienda",  # type: ignore[arg-type]
        wallet_balance=round(user.wallet_balance, 2),
        status=user.status,  # type: ignore[arg-type]
        shipments=shipments,
        revenue=round(revenue, 2),
        created_at=iso(user.created_at),
        custom_markups=custom_markups,
        contact_name=user.contact_name,
        phone=user.phone,
        address=user.address,
        self_registered=user.self_registered,
        invite_pending=bool(user.must_set_password),
        courier_markups=courier_markups or [],
        rate_list_markups=rate_list_markups or [],
    )


def _last_preview(ticket: Ticket) -> str:
    if not ticket.messages:
        return ""
    body = ticket.messages[-1].body.replace("\n", " ").strip()
    return body[:90]


def ticket_summary(ticket: Ticket, role: str) -> TicketSummary:
    unread = ticket.unread_for_admin if role == "admin" else ticket.unread_for_reseller
    return TicketSummary(
        id=ticket.id,
        number=ticket.number,
        client_id=ticket.client_id,
        client_name=ticket.client.company_name,
        subject=ticket.subject,
        category=ticket.category,  # type: ignore[arg-type]
        tracking_code=ticket.tracking_code,
        status=ticket.status,  # type: ignore[arg-type]
        unread=unread,
        messages_count=len(ticket.messages),
        last_message_preview=_last_preview(ticket),
        created_at=iso(ticket.created_at),
        updated_at=iso(ticket.updated_at),
    )


def ticket_detail(ticket: Ticket, role: str) -> TicketDetail:
    base = ticket_summary(ticket, role)
    return TicketDetail(
        **base.model_dump(),
        messages=[
            TicketMessageOut(
                id=message.id,
                author_role=message.author_role,  # type: ignore[arg-type]
                author_name=message.author_name,
                body=message.body,
                created_at=iso(message.created_at),
            )
            for message in ticket.messages
        ],
    )
