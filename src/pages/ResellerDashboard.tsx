import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { motion } from "motion/react";
import { History, Loader2, PackageCheck, Plus, Send, Truck, Wallet } from "lucide-react";
import WalletHistorySheet from "@/components/WalletHistorySheet";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import DashboardShell from "@/components/DashboardShell";
import { Button, buttonVariants } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { apiGet, apiPost } from "@/lib/api";
import { errorMessage, eur, monthLabel } from "@/lib/format";
import { NOTIFICATIONS_KEY } from "@/lib/notifications";
import type { ResellerSummary } from "@/lib/types";
import { cn } from "@/lib/utils";

function StatCard({ label, value, icon: Icon, testId }: { label: string; value: string; icon: typeof Truck; testId: string }) {
  return (
    <div data-testid={testId} className="rounded-2xl border bg-card p-5 shadow-sm">
      <div className="flex items-center justify-between">
        <p className="text-sm font-medium text-muted-foreground">{label}</p>
        <Icon className="size-4 text-slate-400" />
      </div>
      <p className="mt-3 font-heading text-3xl font-bold text-navy">{value}</p>
    </div>
  );
}

export default function ResellerDashboard() {
  const qc = useQueryClient();
  const [topupOpen, setTopupOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [amount, setAmount] = useState("100");
  const [note, setNote] = useState("");

  const summary = useQuery({
    queryKey: ["reseller", "summary"],
    queryFn: () => apiGet<ResellerSummary>("/reseller/summary"),
    refetchInterval: 5_000,
  });

  const requestTopup = useMutation({
    mutationFn: () =>
      apiPost<{ ok: boolean; amount: number }>("/reseller/wallet-request", {
        amount: Number(amount),
        note: note.trim() || null,
      }),
    onSuccess: (result) => {
      toast.success(`Richiesta di ricarica di ${eur(result.amount)} inviata all'amministrazione`);
      void qc.invalidateQueries({ queryKey: NOTIFICATIONS_KEY });
      void qc.invalidateQueries({ queryKey: ["reseller"] });
      setTopupOpen(false);
      setNote("");
    },
    onError: (e) => toast.error(errorMessage(e, "Invio richiesta non riuscito")),
  });

  const sum = summary.isError ? undefined : summary.data;
  const chartData = (sum?.monthly ?? []).map((m) => ({ ...m, label: monthLabel(m.month) }));
  const validAmount = Number(amount) > 0 && Number(amount) <= 10000;

  return (
    <DashboardShell
      role="reseller"
      title={sum ? sum.company_name : "Dashboard"}
      subtitle="Gestisci spedizioni, portafoglio e lettere di vettura."
      actions={
        <Link to="/" data-testid="reseller-new-shipment-link" className={cn(buttonVariants(), "h-11 bg-brand px-5 font-semibold text-white hover:bg-brand-hover")}>
          <Plus className="size-4" /> Nuova spedizione
        </Link>
      }
    >
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <motion.div
          data-testid="reseller-wallet-balance-card"
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          className="relative overflow-hidden rounded-2xl bg-navy p-5 text-white shadow-lg md:col-span-2 xl:col-span-1"
        >
          <div className="absolute -right-8 -top-8 size-32 rounded-full bg-brand/20 blur-2xl" />
          <div className="relative flex items-center justify-between">
            <p className="text-sm font-medium text-slate-300">Saldo portafoglio</p>
            <Wallet className="size-4 text-brand" />
          </div>
          <p data-testid="reseller-wallet-balance-value" className="relative mt-3 font-heading text-4xl font-bold">
            {sum ? eur(sum.wallet_balance) : "—"}
          </p>
          <div className="relative mt-4 flex flex-wrap gap-2">
            <Button
              data-testid="reseller-topup-button"
              onClick={() => { setAmount("100"); setNote(""); setTopupOpen(true); }}
              className="h-9 bg-brand text-white hover:bg-brand-hover"
            >
              <Plus className="size-4" /> Richiedi ricarica
            </Button>
            <Button data-testid="reseller-wallet-history-button" variant="outline" onClick={() => setHistoryOpen(true)} className="h-9 border-white/25 bg-white/5 text-white hover:bg-white/10 hover:text-white">
              <History className="size-4" /> Movimenti
            </Button>
          </div>
        </motion.div>
        <StatCard testId="reseller-stat-month-shipments" label="Spedizioni questo mese" value={sum ? String(sum.shipments_this_month) : "—"} icon={Truck} />
        <StatCard testId="reseller-stat-month-spent" label="Speso questo mese" value={sum ? eur(sum.spent_this_month) : "—"} icon={Wallet} />
        <StatCard testId="reseller-stat-in-transit" label="In corso / Consegnate" value={sum ? `${sum.in_transit} / ${sum.delivered}` : "—"} icon={PackageCheck} />
      </div>

      <section data-testid="reseller-shipments-chart" className="mt-6 rounded-2xl border bg-card p-5 shadow-sm">
        <div className="flex items-baseline justify-between">
          <h2 className="font-heading text-lg font-semibold text-navy">Spedizioni mensili</h2>
          <p className="text-xs text-muted-foreground">Ultimi 6 mesi</p>
        </div>
        <div className="mt-4 h-56">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData} margin={{ left: -20 }}>
              <CartesianGrid vertical={false} stroke="#E2E8F0" />
              <XAxis dataKey="label" tickLine={false} axisLine={false} fontSize={12} />
              <YAxis allowDecimals={false} tickLine={false} axisLine={false} fontSize={12} />
              <Tooltip
                cursor={{ fill: "#FFF2EB" }}
                formatter={(value: number, name: string) => (name === "spent" ? [eur(value), "Speso"] : [value, "Spedizioni"])}
              />
              <Bar dataKey="shipments" fill="#FF5001" radius={[6, 6, 0, 0]} maxBarSize={44} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      <WalletHistorySheet open={historyOpen} onOpenChange={setHistoryOpen} />

      <Dialog open={topupOpen} onOpenChange={setTopupOpen}>
        <DialogContent data-testid="reseller-topup-dialog" className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle className="font-heading text-navy">Richiedi ricarica</DialogTitle>
            <DialogDescription>
              La richiesta viene inviata all&apos;amministrazione. Il saldo sarà accreditato dopo l&apos;approvazione.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="topup-amount">Importo (€)</Label>
              <Input
                id="topup-amount"
                data-testid="reseller-topup-amount-input"
                type="number"
                min="1"
                max="10000"
                step="1"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                className="h-11"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="topup-note">Nota <span className="font-normal text-muted-foreground">(facoltativa)</span></Label>
              <Textarea
                id="topup-note"
                data-testid="reseller-topup-note-input"
                rows={3}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Es. ricarica per le spedizioni di novembre"
              />
            </div>
          </div>
          <DialogFooter>
            <Button
              data-testid="reseller-topup-confirm-button"
              disabled={!validAmount || requestTopup.isPending}
              onClick={() => requestTopup.mutate()}
              className="h-11 w-full bg-brand text-white hover:bg-brand-hover"
            >
              {requestTopup.isPending ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />}
              Invia richiesta {validAmount ? `di ${eur(Number(amount))}` : ""}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </DashboardShell>
  );
}
