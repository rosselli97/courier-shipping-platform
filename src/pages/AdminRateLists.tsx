import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Percent, RefreshCw, Search } from "lucide-react";
import { toast } from "sonner";
import DashboardShell from "@/components/DashboardShell";
import PalletRates from "@/components/PalletRates";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiGet, apiPatch, apiPost, apiPut } from "@/lib/api";
import { eur, errorMessage } from "@/lib/format";
import type {
  ClientRow,
  MarkupType,
  RateList,
  RateListDetail,
  RateListImportResult,
} from "@/lib/types";
import { cn } from "@/lib/utils";

const TYPE_LABEL: Record<MarkupType, string> = { percent: "Percentuale %", fixed: "Fisso €" };

const markupText = (type: MarkupType, value: string | number) =>
  type === "percent" ? `+${value}%` : `+${Number(value).toFixed(2)} €`;

interface Row {
  list: RateList;
  standardType: MarkupType;
  standardValue: string;
  custom: boolean;
  customType: MarkupType;
  customValue: string;
}

function rowsFromLists(lists: RateList[]): Row[] {
  return lists.map((list) => {
    const standard = list.standard_markup;
    const client = list.client_markup;
    return {
      list,
      standardType: standard?.type ?? "percent",
      standardValue: standard ? String(standard.value) : "",
      custom: Boolean(client),
      customType: client?.type ?? standard?.type ?? "percent",
      customValue: client ? String(client.value) : "",
    };
  });
}

function parseMarkupValue(value: string | number): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  const normalized = String(value).trim().replace(",", ".");
  if (normalized === "") return null;
  const parsed = Number(normalized);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null;
}

function rulesPayload(items: { list: RateList; type: MarkupType; value: string }[]) {
  return items.flatMap((item) => {
    const parsed = parseMarkupValue(item.value);
    return parsed === null ? [] : [{ list_id: item.list.id, type: item.type, value: parsed }];
  });
}

function formatValidity(list: RateList) {
  const from = list.valid_from || "—";
  const to = list.valid_to && list.valid_to !== "2999-01-01" ? list.valid_to : "—";
  return `${from} → ${to}`;
}

function PriceDialog({ list, onClose }: { list: RateList | null; onClose: () => void }) {
  const [query, setQuery] = useState("");
  const detail = useQuery({
    queryKey: ["admin", "rate-list-detail", list?.id],
    queryFn: () => apiGet<RateListDetail>(`/travelbox/rate-lists/${list!.id}`),
    enabled: list !== null,
  });

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const listRows = detail.data?.rows ?? [];
    if (!q) return listRows;
    return listRows.filter((row) =>
      `${row.shipment_type} ${row.tariff_type} ${row.notes}`.toLowerCase().includes(q),
    );
  }, [detail.data, query]);

  return (
    <Dialog open={list !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-5xl">
        <DialogHeader>
          <DialogTitle className="font-heading text-navy">{list?.name}</DialogTitle>
          <DialogDescription>
            {list?.carrier} · {list?.type} · {list?.row_count ?? 0} fasce di prezzo
          </DialogDescription>
        </DialogHeader>
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Cerca nazione, tipologia o fascia..."
            className="pl-9"
          />
        </div>
        <div className="max-h-[60vh] overflow-auto rounded-xl border">
          <Table>
            <TableHeader className="sticky top-0 z-10 bg-white">
              <TableRow>
                <TableHead>Tipologia / Nazione</TableHead>
                <TableHead>Fascia</TableHead>
                <TableHead className="text-right">Peso (kg)</TableHead>
                <TableHead className="text-right">Prezzo</TableHead>
                <TableHead>Note</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {detail.isPending ? (
                <TableRow>
                  <TableCell colSpan={5} className="py-10 text-center text-sm text-muted-foreground">
                    <Loader2 className="mx-auto mb-2 size-5 animate-spin" />
                    Caricamento prezzi...
                  </TableCell>
                </TableRow>
              ) : rows.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={5} className="py-8 text-center text-sm text-muted-foreground">
                    Nessuna fascia trovata.
                  </TableCell>
                </TableRow>
              ) : (
                rows.map((row, index) => (
                  <TableRow key={`${row.shipment_type}-${row.tariff_type}-${index}`}>
                    <TableCell className="font-medium text-navy">{row.shipment_type || "—"}</TableCell>
                    <TableCell className="text-xs text-muted-foreground">{row.tariff_type || "—"}</TableCell>
                    <TableCell className="text-right font-mono text-xs">
                      {row.weight_max ? `${row.weight_min} - ${row.weight_max}` : "—"}
                    </TableCell>
                    <TableCell className="text-right font-semibold text-navy">{eur(row.price)}</TableCell>
                    <TableCell className="text-xs text-muted-foreground">{row.notes || "—"}</TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        </div>
        <p className="text-xs text-muted-foreground">
          {rows.length} fasce visualizzate{detail.data ? ` su ${detail.data.rows.length}` : ""}.
        </p>
      </DialogContent>
    </Dialog>
  );
}

function Editor({
  lists,
  clientId,
  clientName,
  onSaved,
}: {
  lists: RateList[];
  clientId: string;
  clientName?: string;
  onSaved: () => void;
}) {
  const [rows, setRows] = useState<Row[]>(() => rowsFromLists(lists));
  const [detailFor, setDetailFor] = useState<RateList | null>(null);
  const [bulkType, setBulkType] = useState<MarkupType>("percent");
  const [bulkValue, setBulkValue] = useState("");
  const savedByList = lists
    .filter((list) => list.client_markup && list.client_markup.value > 0)
    .map((list) => ({ list, markup: list.client_markup! }));

  const update = (id: string, patch: Partial<Row>) =>
    setRows((current) => current.map((row) => (row.list.id === id ? { ...row, ...patch } : row)));

  const applyBulk = () => {
    if (bulkValue.trim() === "") {
      toast.error("Inserisci il valore del ricarico");
      return;
    }
    if (parseMarkupValue(bulkValue) === null) {
      toast.error("Valore del ricarico non valido");
      return;
    }
    const targets = clientId
      ? rows.filter((row) => row.custom)
      : rows.filter((row) => row.list.active);
    if (targets.length === 0) {
      toast.error(
        clientId ? "Seleziona prima i listini da abilitare al cliente" : "Nessun listino attivo",
      );
      return;
    }
    const normalized = bulkValue.trim().replace(",", ".");
    setRows((current) =>
      current.map((row) => {
        const included = clientId ? row.custom : row.list.active;
        if (!included) return row;
        return clientId
          ? { ...row, customType: bulkType, customValue: normalized }
          : { ...row, standardType: bulkType, standardValue: normalized };
      }),
    );
    toast.success(`Ricarico applicato a ${targets.length} listini: premi Salva modifiche`);
  };

  const toggleActive = useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) =>
      apiPatch<RateList>(`/travelbox/rate-lists/${id}`, { active }),
    onSuccess: (updated) =>
      setRows((current) =>
        current.map((row) =>
          row.list.id === updated.id
            ? { ...row, list: { ...row.list, active: updated.active } }
            : row,
        ),
      ),
    onError: (error) => toast.error(errorMessage(error)),
  });

  const saveAll = useMutation({
    mutationFn: async () => {
      if (clientId) {
        const enabled = rows.filter((row) => row.custom);
        const missing = enabled.find((row) => row.customValue.trim() === "");
        if (missing) {
          throw new Error(`Inserisci un ricarico per il listino "${missing.list.name}"`);
        }
        const invalid = enabled.find((row) => parseMarkupValue(row.customValue) === null);
        if (invalid) {
          throw new Error(`Valore non valido per il listino "${invalid.list.name}"`);
        }
        await apiPut<RateList[]>("/travelbox/rate-lists/markups", {
          client_id: clientId,
          rules: rulesPayload(
            enabled.map((row) => ({
              list: row.list,
              type: row.customType,
              value: row.customValue,
            })),
          ),
        });
        return;
      }
      const items = rows.map((row) => ({ row, value: row.standardValue.trim() }));
      const invalid = items.find(
        (item) => item.value !== "" && parseMarkupValue(item.value) === null,
      );
      if (invalid) {
        throw new Error(`Valore non valido per il listino "${invalid.row.list.name}"`);
      }
      await apiPut<RateList[]>("/travelbox/rate-lists/markups", {
        client_id: null,
        rules: rulesPayload(
          items
            .filter((item) => item.value !== "")
            .map((item) => ({ list: item.row.list, type: item.row.standardType, value: item.value })),
        ),
      });
    },
    onSuccess: () => {
      toast.success(
        clientId
          ? `Listini e ricarichi salvati per ${clientName ?? "il cliente"}`
          : "Ricarichi standard salvati",
      );
      onSaved();
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  const columnLabel = clientId
    ? `Ricarico per ${clientName ?? "cliente"}`
    : "Ricarico standard";

  return (
    <>
      {clientId && (
        <div
          data-testid="rate-lists-saved-client-markups"
          className="mb-4 rounded-xl border border-brand/30 bg-brand-soft/40 p-3"
        >
          <p className="text-xs font-semibold uppercase tracking-wide text-brand">
            Listini attivati per {clientName ?? "questo cliente"}
          </p>
          {savedByList.length === 0 ? (
            <p className="mt-1.5 text-xs text-muted-foreground">
              Nessun listino abilitato per questo cliente.
            </p>
          ) : (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {savedByList.map(({ list, markup }) => (
                <span
                  key={list.id}
                  data-testid={`rate-list-saved-markup-${list.id}`}
                  title={list.name}
                  className="inline-flex max-w-full items-center gap-1 rounded-full border border-brand/30 bg-white px-2.5 py-1 text-xs font-semibold text-brand"
                >
                  <span className="max-w-40 truncate">{list.name}</span>
                  <span className="font-mono">{markupText(markup.type, markup.value)}</span>
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      <section
        data-testid="rate-lists-bulk-markup"
        className="mb-4 flex flex-col gap-3 rounded-xl border bg-slate-50/80 p-3 sm:flex-row sm:items-center"
      >
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            {clientId
              ? `Applica a tutti i listini selezionati per ${clientName ?? "questo cliente"}`
              : "Applica a tutti i listini attivi"}
          </p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            {clientId
              ? "Imposta la stessa percentuale o lo stesso fisso sui listini spuntati qui sotto."
              : "Imposta la stessa percentuale o lo stesso fisso su tutti i listini attivi."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 sm:ml-auto">
          <Select value={bulkType} onValueChange={(value: string) => setBulkType(value as MarkupType)}>
            <SelectTrigger data-testid="bulk-markup-type" className="h-9 w-32 bg-white">
              <SelectValue>{(value) => TYPE_LABEL[value as MarkupType]}</SelectValue>
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="percent">Percentuale %</SelectItem>
              <SelectItem value="fixed">Fisso €</SelectItem>
            </SelectContent>
          </Select>
          <Input
            type="number"
            min="0"
            step="0.5"
            value={bulkValue}
            onChange={(event) => setBulkValue(event.target.value)}
            placeholder="Valore"
            aria-label="Valore ricarico per tutti i listini attivi"
            data-testid="bulk-markup-value"
            className="h-9 w-24 bg-white text-right font-mono"
          />
          <Button
            type="button"
            data-testid="bulk-markup-apply"
            onClick={applyBulk}
            className="h-9 bg-navy px-3 text-white hover:bg-navy-light"
          >
            Applica a tutti
          </Button>
          {clientId && (
            <>
              <Button
                type="button"
                variant="outline"
                data-testid="rate-lists-select-all"
                onClick={() => setRows((current) => current.map((row) => ({ ...row, custom: true })))}
                className="h-9 px-3"
              >
                Seleziona tutti
              </Button>
              <Button
                type="button"
                variant="ghost"
                data-testid="rate-lists-deselect-all"
                onClick={() => setRows((current) => current.map((row) => ({ ...row, custom: false })))}
                className="h-9 px-3"
              >
                Deseleziona
              </Button>
            </>
          )}
        </div>
      </section>

      <div className="overflow-x-auto rounded-2xl border bg-card shadow-sm">
        <Table className="min-w-[860px]">
          <TableHeader className="bg-slate-50">
            <TableRow>
              <TableHead className="w-16">{clientId ? "Abilitato" : "Attivo"}</TableHead>
              <TableHead>Listino</TableHead>
              <TableHead>Validità</TableHead>
              <TableHead>Fasce</TableHead>
              <TableHead className="w-64">{columnLabel}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => {
              const type = clientId ? row.customType : row.standardType;
              const value = clientId ? row.customValue : row.standardValue;
              return (
                <TableRow
                  key={row.list.id}
                  className={cn(
                    (clientId ? !row.custom : !row.list.active) && "bg-slate-50/60",
                  )}
                >
                  <TableCell>
                    <Checkbox
                      checked={clientId ? row.custom : row.list.active}
                      onCheckedChange={(checked) => {
                        const on = checked === true;
                        if (clientId) update(row.list.id, { custom: on });
                        else toggleActive.mutate({ id: row.list.id, active: on });
                      }}
                      aria-label={
                        clientId
                          ? `Abilita ${row.list.name} per il cliente`
                          : `Attiva ${row.list.name}`
                      }
                    />
                  </TableCell>
                  <TableCell>
                    <p className="font-semibold text-navy">{row.list.name}</p>
                    <p className="text-xs text-muted-foreground">
                      {row.list.carrier} · {row.list.type}
                    </p>
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-xs text-muted-foreground">
                    {formatValidity(row.list)}
                  </TableCell>
                  <TableCell>
                    {row.list.row_count > 0 ? (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setDetailFor(row.list)}
                        className="h-8"
                      >
                        {row.list.row_count} fasce
                      </Button>
                    ) : (
                      <span className="text-xs text-muted-foreground">Prezzo unico</span>
                    )}
                  </TableCell>
                  <TableCell data-testid={`rate-list-markup-${row.list.id}`}>
                    <div className="flex items-center gap-2">
                      <Select
                        value={type}
                        disabled={Boolean(clientId) && !row.custom}
                        onValueChange={(next: string) =>
                          update(
                            row.list.id,
                            clientId
                              ? { customType: next as MarkupType }
                              : { standardType: next as MarkupType },
                          )
                        }
                      >
                        <SelectTrigger className="h-8 w-32">
                          <SelectValue>{(v) => TYPE_LABEL[v as MarkupType]}</SelectValue>
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="percent">Percentuale %</SelectItem>
                          <SelectItem value="fixed">Fisso €</SelectItem>
                        </SelectContent>
                      </Select>
                      <Input
                        type="number"
                        min="0"
                        step="0.5"
                        value={value}
                        disabled={Boolean(clientId) && !row.custom}
                        placeholder={clientId ? "Abilita il listino" : "Nessun ricarico"}
                        aria-label={`Ricarico ${row.list.name}`}
                        onChange={(event) =>
                          update(
                            row.list.id,
                            clientId
                              ? { customValue: event.target.value }
                              : { standardValue: event.target.value },
                          )
                        }
                        className="h-8 w-28 text-right font-mono"
                      />
                    </div>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </div>

      <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-end">
        <p className="text-xs text-muted-foreground sm:mr-auto">
          {clientId
            ? `Spunta i listini da abilitare a ${clientName ?? "questo cliente"} e inserisci accanto a ciascuno la percentuale o il fisso. I listini non spuntati non sono disponibili per il cliente.`
            : "Imposta il ricarico standard accanto a ogni listino. Lascia vuoto per nessun ricarico."}
        </p>
        <Button
          type="button"
          data-testid="rate-lists-save-all"
          onClick={() => saveAll.mutate()}
          disabled={saveAll.isPending}
          className="bg-brand font-semibold text-white hover:bg-brand-hover"
        >
          {saveAll.isPending && <Loader2 className="mr-2 size-4 animate-spin" />}
          Salva modifiche
        </Button>
      </div>

      <PriceDialog key={detailFor?.id ?? "none"} list={detailFor} onClose={() => setDetailFor(null)} />
    </>
  );
}

export default function AdminRateLists() {
  const qc = useQueryClient();
  const [clientId, setClientId] = useState("");
  const clients = useQuery({
    queryKey: ["admin", "clients"],
    queryFn: () => apiGet<ClientRow[]>("/admin/clients"),
  });
  const lists = useQuery({
    queryKey: ["admin", "rate-lists", clientId],
    queryFn: () =>
      apiGet<RateList[]>(
        `/travelbox/rate-lists${clientId ? `?client_id=${encodeURIComponent(clientId)}` : ""}`,
      ),
    staleTime: 60_000,
    refetchInterval: false,
    refetchOnWindowFocus: false,
  });

  const importMutation = useMutation({
    mutationFn: () => apiPost<RateListImportResult>("/travelbox/rate-lists/import"),
    onSuccess: (result) => {
      void qc.invalidateQueries({ queryKey: ["admin", "rate-lists"] });
      toast.success(
        `Importati ${result.lists} listini e ${result.rows} fasce` +
          (result.failed ? ` (${result.failed} con errori)` : ""),
      );
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  const importedAt = useMemo(() => {
    const dates = (lists.data ?? [])
      .map((list) => new Date(list.imported_at).getTime())
      .filter((value) => Number.isFinite(value));
    if (!dates.length) return null;
    return new Date(Math.max(...dates)).toLocaleString("it-IT");
  }, [lists.data]);

  const selectedClient = clients.data?.find((client) => client.id === clientId);

  return (
    <DashboardShell
      role="admin"
      title="Listini e ricarichi"
      subtitle="Attiva i listini, scegli il cliente e imposta accanto a ogni listino una percentuale o un prezzo fisso."
      actions={
        <Button
          type="button"
          data-testid="rate-lists-import-button"
          onClick={() => importMutation.mutate()}
          disabled={importMutation.isPending}
          className="bg-brand text-white hover:bg-brand-hover"
        >
          {importMutation.isPending ? (
            <Loader2 className="mr-2 size-4 animate-spin" />
          ) : (
            <RefreshCw className="mr-2 size-4" />
          )}
          {importMutation.isPending ? "Importazione..." : "Importa dai corrieri"}
        </Button>
      }
    >
      <div className="space-y-5">
        <PalletRates />
        <section className="rounded-2xl border bg-card p-5 shadow-sm">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
            <div className="flex-1">
              <p className="flex items-center gap-2 text-sm font-semibold text-navy">
                <Percent className="size-4 text-brand" />
                A chi dare i listini
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                Scegli il cliente, poi accanto a ogni listino imposta una percentuale o un prezzo fisso.
                Con "Standard" imposti i valori validi per tutti i clienti.
              </p>
            </div>
            <div className="w-full sm:w-72">
              <Select
                value={clientId || "standard"}
                onValueChange={(value: string) => setClientId(value === "standard" ? "" : value)}
              >
                <SelectTrigger data-testid="rate-lists-client-select" className="h-10">
                  <SelectValue>
                    {(value) => {
                      if (value === "standard") return "Standard (tutti i clienti)";
                      return clients.data?.find((client) => client.id === value)?.company_name ?? "Cliente";
                    }}
                  </SelectValue>
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="standard">Standard (tutti i clienti)</SelectItem>
                  {(clients.data ?? []).map((client) => (
                    <SelectItem key={client.id} value={client.id}>
                      {client.company_name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
            <span>Listini importati: {lists.data?.length ?? 0}</span>
            <span>Attivi: {(lists.data ?? []).filter((list) => list.active).length}</span>
            {importedAt && <span>Ultimo import: {importedAt}</span>}
            {selectedClient && <span>Cliente: {selectedClient.company_name}</span>}
          </div>
          {clientId && (
            <p className="mt-2 text-xs text-muted-foreground">
              Spunta i listini da abilitare a {selectedClient?.company_name ?? "questo cliente"} e inserisci
              il ricarico accanto a ciascuno. I listini non spuntati non sono disponibili per il cliente.
            </p>
          )}
        </section>

        {lists.isPending ? (
          <div className="grid gap-3">
            {[0, 1, 2].map((index) => (
              <div key={index} className="h-20 animate-pulse rounded-2xl border bg-muted/40" />
            ))}
          </div>
        ) : lists.isError ? (
          <div className="rounded-2xl border border-dashed bg-card p-8 text-center text-sm text-muted-foreground">
            Impossibile caricare i listini. Riprova tra poco.
          </div>
        ) : (lists.data?.length ?? 0) === 0 ? (
          <div className="rounded-2xl border border-dashed bg-card p-8 text-center">
            <h2 className="font-heading text-lg font-semibold text-navy">Nessun listino importato</h2>
            <p className="mx-auto mt-2 max-w-lg text-sm text-muted-foreground">
              Premi "Importa dai corrieri" per scaricare tutti i listini con le fasce di peso e
              prezzo. L'operazione può richiedere 30-60 secondi.
            </p>
          </div>
        ) : (
          <Editor
            key={clientId || "standard"}
            lists={lists.data ?? []}
            clientId={clientId}
            clientName={selectedClient?.company_name}
            onSaved={() => {
              void qc.invalidateQueries({ queryKey: ["admin", "rate-lists"] });
              void qc.invalidateQueries({ queryKey: ["quote"] });
            }}
          />
        )}
      </div>
    </DashboardShell>
  );
}
