import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { KeyRound } from "lucide-react";
import { BrandLogo, Chevrons } from "@/components/brand";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiGet, apiPost } from "@/lib/api";
import { beginSession } from "@/lib/session";
import { errorMessage } from "@/lib/format";
import type { UserPublic } from "@/lib/types";

interface TokenInfo {
  email: string;
  company_name: string;
  kind: "invite" | "reset";
}

export default function SetPassword() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const navigate = useNavigate();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");

  const info = useQuery({
    queryKey: ["password-token", token],
    queryFn: () => apiGet<TokenInfo>(`/auth/password-token/${encodeURIComponent(token)}`),
    enabled: token.length > 0,
    retry: false,
  });

  const save = useMutation({
    mutationFn: () =>
      apiPost<UserPublic>(`/auth/password-token/${encodeURIComponent(token)}`, { password }),
    onSuccess: (u) => {
      beginSession();
      toast.success("Password impostata");
      navigate(u.role === "admin" ? "/admin" : "/dashboard", { replace: true });
    },
    onError: (e) => toast.error(errorMessage(e, "Impossibile impostare la password")),
  });

  const tooShort = password.length > 0 && password.length < 8;
  const mismatch = confirm.length > 0 && password !== confirm;
  const invalid = !token || info.isError;

  return (
    <div className="grid min-h-screen bg-page lg:grid-cols-2">
      <section className="relative hidden overflow-hidden bg-navy-dark p-12 text-white lg:flex lg:flex-col">
        <Chevrons className="pointer-events-none absolute -bottom-10 -right-20 w-[560px] text-brand/10" />
        <BrandLogo variant="white" className="h-6" />
        <div className="relative mt-auto max-w-md">
          <h2 className="font-heading text-4xl font-extrabold leading-tight">
            {info.data?.kind === "invite" ? "Attiva il tuo account." : "Scegli una nuova password."}
          </h2>
          <p className="mt-4 text-slate-200">
            La password viene scelta da te: nessuno in MUVPACK può vederla.
          </p>
        </div>
      </section>

      <section className="flex flex-col justify-center px-5 py-10 sm:px-12">
        <div className="mx-auto w-full max-w-sm">
          <div className="lg:hidden"><BrandLogo className="h-6" /></div>
          <h1 className="mt-8 font-heading text-3xl font-bold text-navy lg:mt-0">Imposta password</h1>

          {!token && (
            <p className="mt-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
              Link non valido. Richiedine uno nuovo dalla pagina di accesso.
            </p>
          )}

          {info.isPending && token && (
            <p className="mt-4 text-sm text-muted-foreground">Verifica del link…</p>
          )}

          {info.isError && (
            <p data-testid="set-password-invalid" className="mt-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
              Link non valido o scaduto.{" "}
              <Link to="/password-dimenticata" className="font-semibold underline">
                Richiedi un nuovo link
              </Link>
              .
            </p>
          )}

          {info.data && (
            <>
              <p className="mt-1 text-muted-foreground">
                {info.data.company_name} · {info.data.email}
              </p>
              <form
                className="mt-8 space-y-4"
                onSubmit={(e) => {
                  e.preventDefault();
                  save.mutate();
                }}
              >
                <div className="space-y-1.5">
                  <Label htmlFor="new-password">Nuova password</Label>
                  <Input
                    id="new-password"
                    type="password"
                    required
                    autoComplete="new-password"
                    data-testid="set-password-input"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="h-12 bg-white"
                  />
                  <p className={tooShort ? "text-xs text-destructive" : "text-xs text-muted-foreground"}>
                    Almeno 8 caratteri.
                  </p>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="confirm-password">Conferma password</Label>
                  <Input
                    id="confirm-password"
                    type="password"
                    required
                    autoComplete="new-password"
                    data-testid="set-password-confirm-input"
                    value={confirm}
                    onChange={(e) => setConfirm(e.target.value)}
                    className="h-12 bg-white"
                  />
                  {mismatch && <p className="text-xs text-destructive">Le password non coincidono.</p>}
                </div>
                <Button
                  type="submit"
                  data-testid="set-password-submit-button"
                  disabled={invalid || save.isPending || password.length < 8 || password !== confirm}
                  className="h-12 w-full bg-brand text-base font-semibold text-white hover:bg-brand-hover"
                >
                  <KeyRound className="size-4" />
                  {save.isPending ? "Salvataggio…" : "Imposta password e accedi"}
                </Button>
              </form>
            </>
          )}

          <p className="mt-6 text-center text-sm text-muted-foreground">
            <Link to="/login" className="font-semibold text-brand hover:underline">
              Torna al login
            </Link>
          </p>
        </div>
      </section>
    </div>
  );
}
