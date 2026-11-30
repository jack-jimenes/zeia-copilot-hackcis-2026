"use client";

import { useState, type FormEvent } from "react";
import { AudioLines } from "lucide-react";
import { postLogin, postRegister, saveAuthSession } from "@/lib/api";

export function ManagerAuthGate() {
  const [register, setRegister] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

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
    </section>
  </main>;
}
