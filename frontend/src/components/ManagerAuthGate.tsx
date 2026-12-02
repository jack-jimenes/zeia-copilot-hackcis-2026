"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { AudioLines, Presentation, Sparkles } from "lucide-react";
import { fetchDemoStatus, postLogin, postRegister, saveAuthSession } from "@/lib/api";
import { DEMO_TOUR_PENDING_KEY } from "./GuidedTour";
import { ZeiaAvatar, ZeiaLoading } from "./ZeiaLoading";

const DEMO_EMAIL = "pablovera@oeschle.com";

export function ManagerAuthGate() {
  const [registerRequested, setRegister] = useState(false);
  const [allowRegistration, setAllowRegistration] = useState(false);
  const register = registerRequested && allowRegistration;
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [activity, setActivity] = useState<"login" | "register">();
  const busy = Boolean(activity);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    fetchDemoStatus(controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setAllowRegistration(!res.managed_onboarding);
        }
      })
      .catch(() => {});
    return () => controller.abort();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const fields = new FormData(event.currentTarget);
    const trimmedEmail = email.trim();
    setActivity(register ? "register" : "login");
    setError("");
    try {
      const session = register
        ? await postRegister({ email: trimmedEmail, password, name: String(fields.get("name")), company: String(fields.get("company")) })
        : await postLogin({ email: trimmedEmail, password });
      if (!register && (session.is_demo || session.user.email.toLowerCase() === DEMO_EMAIL)) {
        window.sessionStorage.setItem(DEMO_TOUR_PENDING_KEY, session.user.id);
      } else {
        window.sessionStorage.removeItem(DEMO_TOUR_PENDING_KEY);
      }
      saveAuthSession(session);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "No se pudo iniciar la sesión.");
    } finally {
      setActivity(undefined);
    }
  }

  function fillManagerCredentials() {
    if (busy) return;
    setRegister(false);
    setEmail(DEMO_EMAIL);
    setPassword("12345678");
    setError("");
  }

  return <main className="energy-app zeia-auth">
    <div className="zeia-auth-layout">
      <div className="wordmark zeia-auth-brand"><span><AudioLines size={24} aria-hidden="true"/></span>zeia</div>
      <section className="zeia-auth-card" aria-labelledby="manager-title">
        <h1 id="manager-title">{register ? "Crea tu cuenta" : "Acceso gerencial"}</h1>
        {allowRegistration && <div className="mt-5 grid grid-cols-2 gap-1 rounded-lg bg-[#eef3eb] p-1 text-sm" role="group" aria-label="Modo de acceso">
          {[false, true].map(mode => <button key={String(mode)} type="button" disabled={busy}
            aria-pressed={mode === register}
            className={mode === register ? "rounded-md bg-white px-2 py-2 font-semibold text-[#1d5c43] shadow-xs" : "px-2 py-2"}
            onClick={() => { setRegister(mode); setError(""); }}>
            {mode ? "Crear cuenta" : "Iniciar sesión"}
          </button>)}
        </div>}
        <form key={String(register)} onSubmit={submit} className="mt-5 grid gap-4 text-sm">
          {register && <>
            <label className="grid gap-1.5 font-medium">Nombre<input className="auth-input" name="name" autoComplete="name" required minLength={2} maxLength={100}/></label>
            <label className="grid gap-1.5 font-medium">Empresa<input className="auth-input" name="company" autoComplete="organization" required minLength={2} maxLength={120}/></label>
          </>}
          <label className="grid gap-1.5 font-medium">Correo<input className="auth-input" type="email" name="email" value={email} onChange={event => setEmail(event.target.value)} autoComplete="email" required maxLength={254}/></label>
          <label className="grid gap-1.5 font-medium">Contraseña<input className="auth-input" type="password" name="password" value={password} onChange={event => setPassword(event.target.value)} autoComplete={register ? "new-password" : "current-password"} required minLength={register ? 6 : 1} maxLength={256}/></label>
          {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
          {activity === "register" && <ZeiaLoading layout="inline" title="Creando tu cuenta…"/>}
          <button className="primary-action mt-1 justify-center" type="submit" disabled={busy}>
            {register ? "Crear cuenta" : activity === "login" ? "Iniciando sesión…" : "Iniciar sesión"}
          </button>
        </form>

        <div className="zeia-auth-demo">
          <button
            type="button"
            onClick={fillManagerCredentials}
            disabled={busy}
            className="flex w-full items-center justify-center gap-2 rounded-lg border border-[#185640] bg-white px-3 py-2 text-sm font-semibold text-[#185640] transition hover:bg-[#e2eee2] disabled:opacity-60"
          >
            <Sparkles size={15} aria-hidden="true"/>
            Probar cuenta demo
          </button>
          <div className="mt-3 flex justify-center">
            <Link href="/pitch" className="inline-flex items-center gap-1.5 text-xs font-medium text-[#185640] underline underline-offset-3 hover:text-[#103c2d]">
              <Presentation size={14} aria-hidden="true"/>
              Ver presentación ejecutiva (7 láminas)
            </Link>
          </div>
        </div>
      </section>
      <div className="zeia-auth-portrait"><ZeiaAvatar/></div>
    </div>
  </main>;
}
