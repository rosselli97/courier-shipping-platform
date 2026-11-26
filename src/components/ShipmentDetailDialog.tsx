import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Calendar, Copy, Download, Mail, MapPin, Package, RotateCcw, Ticket, Truck, User, Wallet } from "lucide-react";
import { toast } from "sonner";
import { CourierLogo, StatusBadge } from "@/components/brand";
import { Button, buttonVariants } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { API_BASE, apiGet } from "@/lib/api";
import { dateTimeIt, eur, STATUS_LABEL } from "@/lib/format";
import type { ResellerShipment, ShipmentDetail } from "@/lib/types";
import { cn } from "@/lib/utils";

interface Props {
  shipment: ResellerShipment | null;
  role: "admin" | "reseller";
  onClose: () => void;
}

export default function ShipmentDetailDialog({ shipment, role, onClose }: Props) {
  const navigate = useNavigate();
  const detail = useQuery({
    queryKey: ["shipment-detail", role, shipment?.id],
    queryFn: () =>
      apiGet<ShipmentDetail>(`/${role === "admin" ? "admin" : "reseller"}/shipments/${shipment!.id}`),
    enabled: !!shipment,
  });
  const d = detail.data;

  const openTicket = () => {
    if (!d) return;
    const support = role === "admin" ? "/admin/assistenza" : "/dashboard/assistenza";
    const params = new URLSearchParams({
      new: "1",
      subject: `Spedizione ${d.tracking_code}`,
      tracking: d.tracking_code,
      message: `Buongiorno, in merito alla spedizione ${d.tracking_code} (${d.origin_city} → ${d.dest_city}) avrei bisogno di assistenza.`,
    });
    if (role === "admin" && d.owner_role === "reseller") params.set("client", d.owner_id);
    navigate(`${support}?${params.toString()}`);
  };

  const rebookPickup = () => {
    if (!d) return;
    const title = `Riprenota ritiro spedizione ${d.tracking_code}`;
    const body = `Buongiorno, chiediamo di riprenotare il ritiro per la spedizione ${d.tracking_code} (${d.origin_city} → ${d.dest_city}). Grazie.`;
    if (role === "admin") {
      const params = new URLSearchParams({
        title,
        body,
        audience: d.owner_role === "reseller" ? "selected" : "resellers",
      });
      if (d.owner_role === "reseller") params.set("recipient", d.owner_id);
      navigate(`/admin/notifiche?${params.toString()}`);
    } else {
      const params = new URLSearchParams({
        new: "1",
        subject: title,
        tracking: d.tracking_code,
        message: body,
      });
      navigate(`/dashboard/assistenza?${params.toString()}`);
    }
  };

  const copyPickup = async () => {
    if (!d?.pickup_code) return;
    try {
      await navigator.clipboard.writeText(d.pickup_code);
      toast.success("Codice ritiro copiato");
    } catch {
      toast.error("Copia non riuscita");
    }
  };

  return (
    <Dialog open={!!shipment} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 font-heading text-navy">
            <Package className="size-5 text-brand" /> Dettaglio spedizione
          </DialogTitle>
          <DialogDescription>Dati completi della spedizione e azioni rapide.</DialogDescription>
        </DialogHeader>

        {!d ? (
          <div className="h-48 animate-pulse rounded-xl bg-muted" />
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-muted/30 p-4">
              <div className="flex items-center gap-3">
                <CourierLogo courier={d.courier} size="md" />
                <div>
                  <p className="font-mono text-lg font-bold text-navy">{d.tracking_code}</p>
                  <p className="text-xs text-muted-foreground">{d.courier_name} · {dateTimeIt(d.created_at)}</p>
                </div>
              </div>
              <StatusBadge status={d.status} />
            </div>

            {d.pickup_code && (
              <div className="flex items-center justify-between rounded-xl border border-orange-200 bg-brand-soft px-4 py-3">
                <div>
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-[#B53900]">Codice ritiro</p>
                  <p className="font-mono text-lg font-bold text-navy">{d.pickup_code}</p>
                </div>
                <Button variant="outline" size="sm" onClick={copyPickup}>
                  <Copy className="size-4" /> Copia
                </Button>
              </div>
            )}

            <div className="grid gap-3 sm:grid-cols-2">
              <Info icon={User} label="Destinatario" value={d.recipient_name} />
              <Info icon={MapPin} label="Indirizzo" value={`${d.recipient_address}, ${d.dest_cap} ${d.dest_city}`} />
              <Info icon={Mail} label="Email destinatario" value={d.recipient_email || "—"} />
              <Info icon={Truck} label="Tratta" value={`${d.origin_cap} ${d.origin_city} → ${d.dest_cap} ${d.dest_city}`} />
              <Info icon={Wallet} label="Prezzo" value={eur(d.price)} />
              <Info icon={Calendar} label="Peso / tassabile" value={`${d.weight_kg} kg / ${d.billable_weight_kg} kg`} />
              <Info icon={Package} label="Dimensioni" value={d.dimensions_cm} />
              <Info icon={User} label="Proprietario" value={`${d.owner_name} · ${d.owner_email}`} />
            </div>

            <div className="flex flex-wrap gap-2">
              <Button onClick={openTicket} className="bg-brand text-white hover:bg-brand-hover">
                <Ticket className="size-4" /> Apri ticket
              </Button>
              <Button variant="outline" onClick={rebookPickup}>
                <RotateCcw className="size-4" /> Riprenota ritiro
              </Button>
              {d.label_available && (
                <a
                  href={`${API_BASE}/${role === "admin" ? "admin" : "reseller"}/shipments/${d.id}/label`}
                  download
                  className={cn(buttonVariants({ variant: "outline" }), "gap-1.5")}
                >
                  <Download className="size-4" /> Etichetta
                </a>
              )}
            </div>

            <div>
              <h3 className="mb-2 font-heading text-sm font-semibold text-navy">Tracking</h3>
              <ol className="space-y-2">
                {d.events.length === 0 && <li className="text-sm text-muted-foreground">Nessun evento di tracking.</li>}
                {d.events.map((event, index) => (
                  <li key={index} className="flex gap-3 rounded-lg border p-3">
                    <div className="mt-1 size-2 shrink-0 rounded-full bg-brand" />
                    <div>
                      <p className="text-sm font-semibold text-navy">{event.description}</p>
                      <p className="text-xs text-muted-foreground">
                        {event.location} · {dateTimeIt(event.timestamp)} · {STATUS_LABEL[event.status]}
                      </p>
                    </div>
                  </li>
                ))}
              </ol>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function Info({ icon: Icon, label, value }: { icon: typeof User; label: string; value: string }) {
  return (
    <div className="rounded-xl border p-3">
      <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
        <Icon className="size-3.5" /> {label}
      </p>
      <p className="mt-1 text-sm font-medium text-navy">{value}</p>
    </div>
  );
}
