"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { AudioLines, Presentation, Sparkles } from "lucide-react";
import { fetchDemoStatus, postDemoLogin, postLogin, postRegister, saveAuthSession } from "@/lib/api";

export function ManagerAuthGate() {
  const [register, setRegister] = useState(false);
  const [busy, setBusy] = useState(false);
  const [demoEnabled, setDemoEnabled] = useState<boolean | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    fetchDemoStatus(controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setDemoEnabled(res.enabled);
      })
      .catch(() => {
        if (!controller.signal.aborted) setDemoEnabled(false);
      });
    return () => controller.abort();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const email = String(fields.get("email")).trim();
    const password = String(fields.get("password"));
    setBusy(true);
    setError("");
    try {
      const session = register
        ? await postRegister({ email, password, name: String(fields.get("name")), company: String(fields.get("company")) })
        : await postLogin({ email, password });
      saveAuthSession(session);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "No se pudo iniciar la sesión.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDemoLogin() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const session = await postDemoLogin();
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem("zeia_demo_tour_pending", "1");
      }
      saveAuthSession(session);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "La cuenta demo aún no está disponible.");
    } finally {
      setBusy(false);
    }
  }

  return <main className="energy-app grid min-h-screen place-items-center px-5 py-10">
    <section className="w-full max-w-md rounded-2xl border border-[#dce4dc] bg-white p-6 shadow-sm sm:p-9" aria-labelledby="manager-title">
      <div className="wordmark"><span><AudioLines size={24}/></span>zeia</div>
      <h1 id="manager-title" className="mt-5 text-2xl font-semibold">Acceso gerencial</h1>
      <div className="mt-6 grid grid-cols-2 gap-1 rounded-lg bg-[#eef3eb] p-1 text-sm" aria-label="Modo de acceso">
        {[false, true].map(mode => <button key={String(mode)} type="button" disabled={busy}
          aria-pressed={mode === register}
          className={mode === register ? "rounded-md bg-white px-2 py-2 font-semibold text-[#1d5c43] shadow-xs" : "px-2 py-2"}
          onClick={() => { setRegister(mode); setError(""); }}>
          {mode ? "Crear cuenta" : "Iniciar sesión"}
        </button>)}
      </div>
      <form key={String(register)} onSubmit={submit} className="mt-5 grid gap-4 text-sm">
        {register && <>
          <label className="grid gap-1.5 font-medium">Nombre<input className="auth-input" name="name" autoComplete="name" required minLength={2} maxLength={100}/></label>
          <label className="grid gap-1.5 font-medium">Empresa<input className="auth-input" name="company" autoComplete="organization" required minLength={2} maxLength={120}/></label>
        </>}
        <label className="grid gap-1.5 font-medium">Correo<input className="auth-input" type="email" name="email" autoComplete="email" required maxLength={254}/></label>
        <label className="grid gap-1.5 font-medium">Contraseña<input className="auth-input" type="password" name="password" autoComplete={register ? "new-password" : "current-password"} required minLength={register ? 6 : 1} maxLength={256}/></label>
        {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
        <button className="primary-action mt-1 justify-center" type="submit" disabled={busy}>
          {busy ? "Un momento…" : register ? "Crear cuenta" : "Iniciar sesión"}
        </button>
      </form>

      <div className="mt-6 rounded-xl border border-[#d6ded5] bg-[#eef3eb] p-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-sm font-semibold text-[#1c342c]">Explorar Demo</p>
            <p className="mt-0.5 text-xs text-[#52675d]">
              Accede en 1 clic a la sede auditada con planos interactivos e histórico cargado.
            </p>
          </div>
          <Sparkles size={18} className="mt-0.5 shrink-0 text-[#185640]" aria-hidden="true"/>
        </div>
        <button
          type="button"
          onClick={() => void handleDemoLogin()}
          disabled={busy}
          className="mt-3 flex w-full items-center justify-center gap-2 rounded-lg border border-[#185640] bg-white px-3 py-2 text-sm font-semibold text-[#185640] transition hover:bg-[#e2eee2] disabled:opacity-60"
        >
          <Sparkles size={15} aria-hidden="true"/>
          {demoEnabled === false ? "Probar Demo (requiere configurar entorno)" : "Probar Demo en 1 clic"}
        </button>
        <div className="mt-3 flex justify-center border-t border-[#d6ded5] pt-2.5">
          <Link href="/pitch" className="inline-flex items-center gap-1.5 text-xs font-medium text-[#185640] underline underline-offset-3 hover:text-[#103c2d]">
            <Presentation size={14} aria-hidden="true"/>
            Ver presentación ejecutiva (7 láminas)
          </Link>
        </div>
      </div>
    </section>
  </main>;
}
