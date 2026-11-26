import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import { Mail } from "lucide-react";
import { BrandLogo, Chevrons } from "@/components/brand";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiPost } from "@/lib/api";
import { errorMessage } from "@/lib/format";

export default function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);

  const request = useMutation({
    mutationFn: () => apiPost<{ ok: boolean }>("/auth/forgot-password", { email }),
    onSuccess: () => setSent(true),
    onError: (e) => toast.error(errorMessage(e, "Richiesta non riuscita")),
  });

  return (
    <div className="grid min-h-screen bg-page lg:grid-cols-2">
      <section className="relative hidden overflow-hidden bg-navy-dark p-12 text-white lg:flex lg:flex-col">
        <Chevrons className="pointer-events-none absolute -bottom-10 -right-20 w-[560px] text-brand/10" />
        <BrandLogo variant="white" className="h-6" />
        <div className="relative mt-auto max-w-md">
          <h2 className="font-heading text-4xl font-extrabold leading-tight">Password dimenticata?</h2>
          <p className="mt-4 text-slate-200">
            Ti inviamo un link sicuro per scegliere una nuova password. Il link scade dopo 48 ore.
          </p>
        </div>
      </section>

      <section className="flex flex-col justify-center px-5 py-10 sm:px-12">
        <div className="mx-auto w-full max-w-sm">
          <div className="lg:hidden"><BrandLogo className="h-6" /></div>
          <h1 className="mt-8 font-heading text-3xl font-bold text-navy lg:mt-0">Recupera password</h1>

          {sent ? (
            <div data-testid="forgot-password-sent" className="mt-6 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
              Se l&apos;indirizzo è registrato riceverai a breve un&apos;email con il link per impostare la
              nuova password.
            </div>
          ) : (
            <>
              <p className="mt-1 text-muted-foreground">
                Inserisci l&apos;email del tuo account Business.
              </p>
              <form
                className="mt-8 space-y-4"
                onSubmit={(e) => {
                  e.preventDefault();
                  request.mutate();
                }}
              >
                <div className="space-y-1.5">
                  <Label htmlFor="forgot-email">Email</Label>
                  <Input
                    id="forgot-email"
                    type="email"
                    required
                    autoComplete="email"
                    data-testid="forgot-password-email-input"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="h-12 bg-white"
                  />
                </div>
                <Button
                  type="submit"
                  data-testid="forgot-password-submit-button"
                  disabled={request.isPending}
                  className="h-12 w-full bg-brand text-base font-semibold text-white hover:bg-brand-hover"
                >
                  <Mail className="size-4" />
                  {request.isPending ? "Invio…" : "Invia link"}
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
