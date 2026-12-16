import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { CourierLogo } from "@/components/brand";
import { apiPost } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { useContacts } from "@/lib/contacts";
import { cn } from "@/lib/utils";
import { BookUser, CheckCircle2, Download } from "lucide-react";
import { eur, errorMessage } from "@/lib/format";
import { tbCheckout, tbCheckoutLabelHref, type TravelBoxCheckoutResult } from "@/lib/travelbox";
import { mxAccount, mxCheckout, mxLabelHref, mxPoints, type MoovExpressCheckoutResult } from "@/lib/moovexpress";
import type { Contact, CourierQuote, QuoteParty, QuoteRequest, ResellerShipment, ShipmentCreate } from "@/lib/types";

function nextPickupDate(): string {
  const date = new Date();
  date.setDate(date.getDate() + 1);
  while (date.getDay() === 0 || date.getDay() === 6) date.setDate(date.getDate() + 1);
  const yyyy = date.getFullYear();
  const mm = String(date.getMonth() + 1).padStart(2, "0");
  const dd = String(date.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

interface Props {
  quote: CourierQuote | null;
  request: QuoteRequest;
  onClose: () => void;
  /** admin ships internally at cost (no wallet); reseller pays from wallet */
  role?: "admin" | "reseller";
  /** stay on the current page after creating (default: go to the shipments list) */
  onCreated?: () => void;
  /** address-book contact chosen in the calculator: pre-fills the recipient */
  prefillContactId?: string | null;
  /** TravelBox sender data coming from the quote */
  sender?: QuoteParty | null;
  /** Admin override: choose the markup to apply to this shipment. */
  markup?: { apply: boolean; type: "percent" | "fixed"; value: number } | null;
}

export default function ShipmentDialog({ quote, request, onClose, role = "reseller", onCreated, prefillContactId, sender, markup = null }: Props) {
  const isAdmin = role === "admin";
  const me = useMe();
  const insufficient = !isAdmin && !!me.data && (quote?.price ?? 0) > me.data.wallet_balance;
  const originLabel = [request.origin_cap, request.origin_city].filter(Boolean).join(" ");
  const destLabel = [request.dest_cap, request.dest_city].filter(Boolean).join(" ");
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [contact, setContact] = useState("");
  const [senderName, setSenderName] = useState("");
  const [senderAddress, setSenderAddress] = useState("");
  const [senderEmail, setSenderEmail] = useState("");
  const [senderPhone, setSenderPhone] = useState("");
  const [senderContact, setSenderContact] = useState("");
  const [description, setDescription] = useState("");
  const [pickupDate, setPickupDate] = useState(nextPickupDate);
  const [pickupSlot, setPickupSlot] = useState<"9-12" | "12-15" | "15-18" | "18-21">("9-12");
  const [pickupAtSender, setPickupAtSender] = useState(false);
  const [tbResult, setTbResult] = useState<TravelBoxCheckoutResult | null>(null);
  const [mxResult, setMxResult] = useState<MoovExpressCheckoutResult | null>(null);
  const [mxDropoff, setMxDropoff] = useState("");
  const [mxPointCode, setMxPointCode] = useState("");
  const [senderFocus, setSenderFocus] = useState(false);
  const [recipientFocus, setRecipientFocus] = useState(false);
  const open = quote !== null;
  const isTravelbox = quote?.source === "travelbox";
  const isMoovExpress = quote?.source === "moovexpress";
  const isExternal = isTravelbox || isMoovExpress;
  useEffect(() => {
    if (!open) {
      setTbResult(null);
      setMxResult(null);
      setMxDropoff("");
      setMxPointCode("");
    }
  }, [open]);
  useEffect(() => {
    if (!open || quote?.source !== "travelbox") return;
    setDescription("");
    setPickupDate(nextPickupDate());
    setPickupSlot("9-12");
    setPickupAtSender(false);
  }, [open, quote?.source]);
  useEffect(() => {
    if (!open || quote?.source !== "moovexpress") return;
    setDescription("");
    setMxDropoff("");
    setMxPointCode("");
  }, [open, quote?.source]);
  useEffect(() => {
    if (!open) return;
    if (isExternal) {
      setSenderName("");
      setSenderAddress("");
      setSenderEmail("");
      setSenderPhone("");
      setSenderContact("");
    }
    setName("");
    setAddress("");
    setEmail("");
    setPhone("");
    setContact("");
    setSenderFocus(false);
    setRecipientFocus(false);
  }, [open, quote?.source, isExternal]);
  const mxAccountQuery = useQuery({
    queryKey: ["moovexpress", "account"],
    queryFn: mxAccount,
    enabled: open && isMoovExpress,
    retry: false,
    refetchInterval: false,
    staleTime: 60_000,
  });
  const mxConsegna = mxAccountQuery.data?.consegna ?? {};
  const mxNeedsPoint = isMoovExpress && mxConsegna.tipo === "punto";
  const mxNeedsDropoff = isMoovExpress && Boolean(mxConsegna.deposito_obbligatorio);
  const mxPointsQuery = useQuery({
    queryKey: ["moovexpress", "points", request.dest_cap],
    queryFn: () => mxPoints(request.dest_cap),
    enabled: open && mxNeedsPoint,
    retry: false,
    refetchInterval: false,
    staleTime: 300_000,
  });
  const mxPointsList = mxPointsQuery.data?.points ?? [];
  const selectedPoint = mxPointsList.find((p) => p.code === mxPointCode) ?? null;
  useEffect(() => {
    if (!mxNeedsDropoff || mxDropoff) return;
    const first = mxConsegna.tipi_deposito?.[0];
    if (first) setMxDropoff(first);
  }, [mxNeedsDropoff, mxDropoff, mxConsegna.tipi_deposito]);
  const contacts = useContacts(open);
  // only recipients at the quoted destination CAP can be used (the price depends on it)
  const allContacts = contacts.isError ? [] : contacts.data ?? [];
  const book = allContacts.filter((c) => c.cap === request.dest_cap);
  const senderBook = allContacts.filter((c) => c.cap === request.origin_cap);
  const senderQuery = senderName.trim().toLowerCase();
  const senderMatches =
    senderFocus && senderQuery.length >= 2
      ? senderBook.filter((c) => c.name.toLowerCase().includes(senderQuery)).slice(0, 6)
      : [];
  const recipientQuery = name.trim().toLowerCase();
  const recipientMatches =
    recipientFocus && recipientQuery.length >= 2
      ? allContacts
          .filter((c) => c.name.toLowerCase().includes(recipientQuery))
          .sort((a, b) => Number(b.cap === request.dest_cap) - Number(a.cap === request.dest_cap))
          .slice(0, 8)
      : [];
  const fill = (c: Contact) => {
    setName(c.name);
    setAddress(c.address);
    setEmail(c.email ?? "");
    setRecipientFocus(false);
  };
  const fillSender = (c: Contact) => {
    setSenderName(c.name);
    setSenderAddress(c.address);
    setSenderEmail(c.email ?? "");
    setSenderContact(c.name);
    setSenderFocus(false);
  };
  const prefilled = useRef<string | null>(null);
  useEffect(() => {
    if (!open || !prefillContactId || prefilled.current === prefillContactId) return;
    const c = contacts.data?.find((x) => x.id === prefillContactId);
    if (c) {
      prefilled.current = prefillContactId;
      fill(c);
    }
  }, [open, prefillContactId, contacts.data]);
  useEffect(() => {
    if (!open) prefilled.current = null;
  }, [open]);
  const qc = useQueryClient();
  const navigate = useNavigate();

  const create = useMutation({
    mutationFn: (body: ShipmentCreate) => apiPost<ResellerShipment>(isAdmin ? "/admin/shipments" : "/reseller/shipments", body),
    onSuccess: (s) => {
      qc.invalidateQueries({ queryKey: [isAdmin ? "admin" : "reseller"] });
      qc.invalidateQueries({ queryKey: ["me"] });
      qc.invalidateQueries({ queryKey: ["contacts"] });
      toast.success(`Spedizione ${s.tracking_code} creata`, { description: "Scarica l'etichetta PDF dall'elenco spedizioni." });
      onClose();
      if (onCreated) onCreated();
      else navigate(isAdmin ? "/admin/spedizioni" : "/dashboard");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  const createTravelBox = useMutation({
    mutationFn: (body: Parameters<typeof tbCheckout>[0]) => tbCheckout(body),
    onSuccess: (result) => {
      setTbResult(result);
      qc.invalidateQueries({ queryKey: ["tb"] });
      qc.invalidateQueries({ queryKey: [isAdmin ? "admin" : "reseller"] });
      toast.success(`Spedizione ${result.reference ?? ""} registrata`, {
        description: "Riceverai un'email con il riepilogo e l'etichetta.",
      });
    },
    onError: (e) => toast.error(errorMessage(e, "Creazione spedizione non riuscita")),
  });

  const createMoovExpress = useMutation({
    mutationFn: (body: Parameters<typeof mxCheckout>[0]) => mxCheckout(body),
    onSuccess: (result) => {
      setMxResult(result);
      qc.invalidateQueries({ queryKey: [isAdmin ? "admin" : "reseller"] });
      qc.invalidateQueries({ queryKey: ["me"] });
      qc.invalidateQueries({ queryKey: ["contacts"] });
      toast.success(`Spedizione ${result.tracking_number ?? ""} creata`, {
        description: "Riceverai l'email con l'etichetta.",
      });
    },
    onError: (e) => toast.error(errorMessage(e, "Creazione spedizione non riuscita")),
  });

  const resultReference = tbResult?.reference ?? mxResult?.reference ?? null;
  const resultTracking = tbResult?.tracking_number ?? mxResult?.tracking_number ?? null;
  const resultLabelHref = tbResult
    ? tbCheckoutLabelHref(tbResult)
    : mxResult
      ? mxLabelHref(mxResult, role)
      : null;

  return (
    <Dialog open={quote !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent data-testid="shipment-create-dialog" className="max-h-[90vh] overflow-y-auto sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="font-heading text-navy">
            {isExternal ? "Dati mittente e destinatario" : "Dati destinatario"}
          </DialogTitle>
          {!isExternal && (
            <DialogDescription>Completa i dati per generare la lettera di vettura.</DialogDescription>
          )}
        </DialogHeader>
        {tbResult || mxResult ? (
          <div className="space-y-4">
            <div className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
              <CheckCircle2 className="mt-0.5 size-5 shrink-0" />
              <div>
                <p className="font-semibold">Spedizione registrata</p>
                <p>Riceverai un&apos;email con il riepilogo e l&apos;etichetta.</p>
              </div>
            </div>
            {(resultReference || resultTracking) && (
              <div className="rounded-xl bg-muted p-4 text-sm">
                {resultReference && <p className="font-semibold text-navy">{resultReference}</p>}
                {resultTracking && (
                  <p className="text-muted-foreground">Tracking: <span className="font-mono">{resultTracking}</span></p>
                )}
              </div>
            )}
            <DialogFooter className="gap-2">
              {resultLabelHref && (
                <a href={resultLabelHref} download className={cn(buttonVariants(), "h-11 gap-2 bg-navy text-white hover:bg-navy-light")}>
                  <Download className="size-4" /> Etichetta PDF
                </a>
              )}
              <Button variant="outline" onClick={onClose} className="h-11">Chiudi</Button>
            </DialogFooter>
          </div>
        ) : (
          <>
        {quote && (
          <div className="flex items-center gap-3 rounded-xl bg-muted p-3">
            <CourierLogo courier={quote.courier} size="sm" />
            <div className="flex-1 text-sm">
              <p className="font-semibold text-navy">{quote.courier_name}</p>
              <p className="text-muted-foreground">{originLabel} → {destLabel} · {request.pieces} colli - {request.weight_kg} kg</p>
            </div>
            <div className="text-right">
              <p className="font-heading text-lg font-bold text-navy">{eur(quote.price)}</p>
              <p className="text-[11px] text-muted-foreground">{quote.price_includes_vat ? "IVA inclusa" : "IVA esclusa"}</p>
            </div>
          </div>
        )}
        {book.length > 0 && (
          <div data-testid="shipment-contact-chips">
            <p className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              <BookUser className="size-3.5" /> Destinatari frequenti · {request.dest_cap}
            </p>
            <div className="flex flex-wrap gap-2">
              {book.slice(0, 6).map((c) => {
                const active = name === c.name && address === c.address;
                return (
                  <button
                    type="button"
                    key={c.id}
                    data-testid="shipment-contact-chip"
                    onClick={() => fill(c)}
                    className={cn(
                      "rounded-xl border px-3 py-1.5 text-left text-xs transition-[border-color,background-color,transform] active:scale-[0.97]",
                      active ? "border-brand bg-brand-soft" : "bg-white hover:border-slate-300",
                    )}
                  >
                    <span className="block font-semibold text-navy">{c.name}</span>
                    <span className="block text-muted-foreground">{c.address} · {c.uses}×</span>
                  </button>
                );
              })}
            </div>
          </div>
        )}
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (!quote) return;
            if (quote.source === "moovexpress") {
              if (mxNeedsPoint && !selectedPoint) {
                toast.error("Seleziona l'ufficio postale di ritiro per il destinatario");
                return;
              }
              if (mxNeedsDropoff && !mxDropoff) {
                toast.error("Seleziona dove depositare il pacco");
                return;
              }
              createMoovExpress.mutate({
                origin_cap: request.origin_cap,
                origin_city: request.origin_city ?? null,
                dest_cap: request.dest_cap,
                dest_city: request.dest_city ?? null,
                weight_kg: request.weight_kg,
                length_cm: request.length_cm,
                width_cm: request.width_cm,
                height_cm: request.height_cm,
                pieces: request.pieces,
                is_pallet: request.is_pallet,
                source: "travelbox",
                sender_name: senderName.trim(),
                sender_address: senderAddress.trim(),
                sender_email: senderEmail.trim() || null,
                sender_phone: senderPhone.trim() || null,
                recipient_name: name.trim(),
                recipient_address: address.trim(),
                recipient_email: email.trim() || null,
                recipient_phone: phone.trim() || null,
                description: description.trim() || null,
                delivery_point: mxNeedsPoint ? selectedPoint : null,
                dropoff_type: mxNeedsDropoff ? mxDropoff || null : null,
              });
              return;
            }
            if (quote.source === "travelbox") {
              if (!quote.id) {
                toast.error("Offerta senza identificativo: ricalcola il preventivo");
                return;
              }
              createTravelBox.mutate({
                origin_cap: request.origin_cap,
                dest_cap: request.dest_cap,
                origin_city: request.origin_city ?? null,
                dest_city: request.dest_city ?? null,
                weight_kg: request.weight_kg,
                length_cm: request.length_cm,
                width_cm: request.width_cm,
                height_cm: request.height_cm,
                pieces: request.pieces,
                is_pallet: request.is_pallet,
                offer_id: quote.id,
                recipient_name: name,
                recipient_address: address,
                recipient_email: email.trim() || null,
                recipient_phone: phone.trim() || null,
                recipient_contact: contact.trim() || null,
                sender_name: senderName.trim() || null,
                sender_address: senderAddress.trim() || null,
                sender_email: senderEmail.trim() || null,
                sender_phone: senderPhone.trim() || null,
                sender_contact: senderContact.trim() || null,
                description: description.trim() || null,
                pickup_date: pickupAtSender ? pickupDate || null : null,
                pickup_slot: pickupAtSender ? pickupSlot : null,
                pickup_at_sender: pickupAtSender,
                apply_markup: markup?.apply ?? null,
                markup_type: markup?.type ?? null,
                markup_value: markup?.value ?? null,
                confirm: true,
              });
              return;
            }
            create.mutate({
              ...request, courier: quote.courier, recipient_name: name, recipient_address: address,
              recipient_email: email.trim() || null,
            });
          }}
        >
          {isExternal && (
            <div className="space-y-3 rounded-2xl border bg-muted/30 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Dati mittente</p>
                <span className="text-[11px] text-muted-foreground">
                  CAP {request.origin_cap}
                  {request.origin_city ? ` · ${request.origin_city}` : sender?.city ? ` · ${sender.city}` : ""}
                  {sender?.province ? ` ${sender.province}` : ""}
                </span>
              </div>
              <div className="grid grid-cols-[110px_1fr] gap-3">
                <div className="space-y-1.5">
                  <Label htmlFor="snd-cap">CAP</Label>
                  <Input id="snd-cap" readOnly value={request.origin_cap} className="h-10 bg-muted font-mono" />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="snd-city">Paese / Città</Label>
                  <Input id="snd-city" readOnly value={request.origin_city ?? ""} className="h-10 bg-muted" placeholder="—" />
                </div>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="snd-name">Cognome e nome / Ragione sociale</Label>
                <div className="relative">
                  <Input id="snd-name" required minLength={2} maxLength={35} data-testid="shipment-sender-name-input" value={senderName} onChange={(e) => setSenderName(e.target.value)} onFocus={() => setSenderFocus(true)} onBlur={() => setTimeout(() => setSenderFocus(false), 120)} placeholder="Luca Bianchi" />
                  {senderMatches.length > 0 && (
                    <div className="absolute left-0 right-0 top-full z-40 mt-1 max-h-56 overflow-auto rounded-xl border bg-white shadow-lg">
                      {senderMatches.map((c) => (
                        <button key={c.id} type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => fillSender(c)} className="flex w-full flex-col items-start gap-0.5 px-3 py-2 text-left text-sm hover:bg-muted">
                          <span className="font-medium text-navy">{c.name}</span>
                          <span className="text-xs text-muted-foreground">{c.address} · {c.cap} {c.city}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="snd-addr">Indirizzo</Label>
                <Input id="snd-addr" required minLength={4} maxLength={35} data-testid="shipment-sender-address-input" value={senderAddress} onChange={(e) => setSenderAddress(e.target.value)} placeholder="Via Roma 1" />
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="snd-email">Email</Label>
                  <Input id="snd-email" type="email" maxLength={50} data-testid="shipment-sender-email-input" value={senderEmail} onChange={(e) => setSenderEmail(e.target.value)} placeholder="mittente@email.it" />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="snd-phone">Telefono</Label>
                  <Input id="snd-phone" type="tel" required minLength={8} maxLength={13} data-testid="shipment-sender-phone-input" value={senderPhone} onChange={(e) => setSenderPhone(e.target.value)} placeholder="333 1234567" />
                </div>
              </div>
            </div>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Dati destinatario</p>
            <span className="text-[11px] text-muted-foreground">CAP {request.dest_cap}{request.dest_city ? ` · ${request.dest_city}` : ""}</span>
          </div>
          <div className="grid grid-cols-[110px_1fr] gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="rcp-cap">CAP</Label>
              <Input id="rcp-cap" readOnly value={request.dest_cap} className="h-10 bg-muted font-mono" />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="rcp-city">Paese / Città</Label>
              <Input id="rcp-city" readOnly value={request.dest_city ?? ""} className="h-10 bg-muted" placeholder="—" />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="rcp-name">Nome e cognome / Ragione sociale</Label>
            <div className="relative">
              <Input id="rcp-name" data-testid="shipment-recipient-name-input" required minLength={2} maxLength={35} value={name} onChange={(e) => setName(e.target.value)} onFocus={() => setRecipientFocus(true)} onBlur={() => setTimeout(() => setRecipientFocus(false), 120)} placeholder="Mario Rossi" />
              {recipientMatches.length > 0 && (
                <div className="absolute left-0 right-0 top-full z-40 mt-1 max-h-56 overflow-auto rounded-xl border bg-white shadow-lg">
                  {recipientMatches.map((c) => (
                    <button key={c.id} type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => fill(c)} className="flex w-full flex-col items-start gap-0.5 px-3 py-2 text-left text-sm hover:bg-muted">
                      <span className="font-medium text-navy">{c.name}</span>
                      <span className="text-xs text-muted-foreground">{c.address} · {c.cap} {c.city}{c.cap !== request.dest_cap ? " · CAP diverso" : ""}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="rcp-addr">Indirizzo</Label>
            <Input id="rcp-addr" data-testid="shipment-recipient-address-input" required minLength={4} maxLength={35} value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Via Roma 1" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="rcp-email">Email destinatario <span className="font-normal text-muted-foreground">(facoltativa)</span></Label>
            <Input id="rcp-email" type="email" maxLength={50} data-testid="shipment-recipient-email-input" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="mario.rossi@email.it" />
            <p className="text-xs text-muted-foreground">Riceverà il codice e il link di tracciamento appena creata la spedizione.</p>
          </div>
          {quote?.source === "travelbox" && (
            <>
              <div className="space-y-1.5">
                <Label htmlFor="rcp-phone">Telefono destinatario</Label>
                <Input id="rcp-phone" type="tel" required minLength={8} maxLength={13} data-testid="shipment-recipient-phone-input" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="333 1234567" />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="rcp-contact">Contatto</Label>
                <Input id="rcp-contact" maxLength={35} data-testid="shipment-recipient-contact-input" value={contact} onChange={(e) => setContact(e.target.value)} placeholder="Referente" />
              </div>
              <div className="space-y-3 rounded-2xl border bg-muted/30 p-4">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Dettagli spedizione</p>
                <div className="space-y-1.5">
                  <Label htmlFor="tb-description">Descrizione beni</Label>
                  <Textarea id="tb-description" rows={2} required maxLength={25} data-testid="shipment-description-input" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Documenti, abbigliamento, ricambi…" />
                </div>
                <label className="flex cursor-pointer items-start gap-3 rounded-xl border bg-white px-3 py-2.5">
                  <Checkbox
                    data-testid="shipment-pickup-at-sender-checkbox"
                    checked={pickupAtSender}
                    onCheckedChange={(v) => setPickupAtSender(!!v)}
                  />
                  <span>
                    <span className="block text-sm font-semibold text-navy">Ritiro presso il mittente</span>
                    <span className="block text-xs text-muted-foreground">Prenota il ritiro all'indirizzo del mittente nella data e fascia scelte.</span>
                  </span>
                </label>
                {pickupAtSender && (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <Label htmlFor="tb-pickup-date">Data ritiro</Label>
                      <Input id="tb-pickup-date" type="date" required min={nextPickupDate()} data-testid="shipment-pickup-date-input" value={pickupDate} onChange={(e) => setPickupDate(e.target.value)} />
                    </div>
                    <div className="space-y-1.5">
                      <Label>Fascia oraria</Label>
                      <Select value={pickupSlot} onValueChange={(v: string) => setPickupSlot(v as typeof pickupSlot)}>
                        <SelectTrigger data-testid="shipment-pickup-slot-select" className="h-10 w-full">
                          <SelectValue>{(v) => v}</SelectValue>
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="9-12">9:00 - 12:00</SelectItem>
                          <SelectItem value="12-15">12:00 - 15:00</SelectItem>
                          <SelectItem value="15-18">15:00 - 18:00</SelectItem>
                          <SelectItem value="18-21">18:00 - 21:00</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
          {isMoovExpress && (
            <>
              <div className="space-y-1.5">
                <Label htmlFor="rcp-mx-phone">Telefono destinatario *</Label>
                <Input id="rcp-mx-phone" type="tel" required minLength={8} maxLength={13} data-testid="shipment-recipient-phone-input" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="333 1234567" />
              </div>
              <div className="space-y-3 rounded-2xl border bg-muted/30 p-4">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Dettagli spedizione</p>
                <div className="space-y-1.5">
                  <Label htmlFor="mx-description">Descrizione beni</Label>
                  <Textarea id="mx-description" rows={2} maxLength={100} data-testid="shipment-description-input" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Documenti, abbigliamento, ricambi…" />
                </div>
                {mxNeedsDropoff && (
                  <div className="space-y-1.5">
                    <Label>Dove depositi il pacco *</Label>
                    <Select value={mxDropoff} onValueChange={setMxDropoff}>
                      <SelectTrigger data-testid="mx-dropoff-select" className="h-10 w-full bg-white">
                        <SelectValue>
                          {(value) =>
                            value === "ufficio_postale"
                              ? "Ufficio Postale"
                              : value === "punto_poste"
                                ? "Punto Poste"
                                : "Scegli il punto di deposito"
                          }
                        </SelectValue>
                      </SelectTrigger>
                      <SelectContent>
                        {(mxConsegna.tipi_deposito ?? []).map((tipo) => (
                          <SelectItem key={tipo} value={tipo}>
                            {tipo === "ufficio_postale" ? "Ufficio Postale" : tipo === "punto_poste" ? "Punto Poste" : tipo}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                )}
                {mxNeedsPoint && (
                  <div className="space-y-1.5">
                    <Label>Ufficio Postale di ritiro per il destinatario *</Label>
                    {mxPointsQuery.isPending && (
                      <p className="text-xs text-muted-foreground">Caricamento punti di ritiro…</p>
                    )}
                    {mxPointsQuery.isError && (
                      <p className="text-xs text-destructive">Impossibile caricare i punti di ritiro per questo CAP.</p>
                    )}
                    {!mxPointsQuery.isPending && !mxPointsQuery.isError && mxPointsList.length === 0 && (
                      <p className="text-xs text-muted-foreground">Nessun punto di ritiro disponibile per questo CAP.</p>
                    )}
                    {mxPointsList.length > 0 && (
                      <>
                        <Select value={mxPointCode} onValueChange={setMxPointCode}>
                          <SelectTrigger data-testid="mx-point-select" className="h-auto min-h-10 w-full bg-white py-2">
                            <SelectValue>
                              {(value) => {
                                const point = mxPointsList.find((p) => p.code === value);
                                if (!point) return "Scegli l'ufficio postale";
                                return `${point.name ?? point.code} · ${point.address ?? ""}${point.city ? `, ${point.city}` : ""}`;
                              }}
                            </SelectValue>
                          </SelectTrigger>
                          <SelectContent>
                            {mxPointsList.map((point) => (
                              <SelectItem key={point.code} value={point.code}>
                                {(point.name ?? point.code)}
                                {point.address ? ` · ${point.address}` : ""}
                                {point.city ? `, ${point.city}` : ""}
                                {typeof point.distanceKm === "number" ? ` (${point.distanceKm.toFixed(1)} km)` : ""}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                        <p className="text-xs text-muted-foreground">Il destinatario ritira il pacco in questo ufficio postale.</p>
                      </>
                    )}
                  </div>
                )}
              </div>
              <p className="rounded-xl bg-brand-soft px-3 py-2 text-xs text-brand">
                Spedizione gestita da Poste Italiane V con etichetta generata alla creazione.
              </p>
            </>
          )}
          {insufficient && (
            <p data-testid="shipment-insufficient-balance" className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
              Saldo insufficiente: richiedi una ricarica all&apos;amministrazione dalla dashboard.
            </p>
          )}
          <DialogFooter>
            <Button
              type="submit"
              data-testid="shipment-create-submit-button"
              disabled={create.isPending || createTravelBox.isPending || createMoovExpress.isPending || insufficient}
              className="h-11 w-full bg-brand font-semibold text-white hover:bg-brand-hover"
            >
              {create.isPending || createTravelBox.isPending || createMoovExpress.isPending
                ? "Creazione…"
                : quote?.source === "travelbox" || quote?.source === "moovexpress"
                  ? `Crea spedizione · ${quote ? eur(quote.price) : ""}`
                  : isAdmin
                    ? `Crea spedizione · costo ${quote ? eur(quote.price) : ""}`
                    : `Conferma e paga ${quote ? eur(quote.price) : ""}`}
            </Button>
          </DialogFooter>
        </form>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
