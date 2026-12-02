"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Headphones, Mic, Send, Square, X } from "lucide-react";
import { fetchAgentSuggestions, streamAgentChat } from "@/lib/api";
import type { AgentGuide, AgentTurn, ToolTraceStep } from "@/lib/types";
import { useAgentVoice } from "@/lib/useAgentVoice";
import { ZeiaAvatar } from "./ZeiaLoading";

interface Props {
  onClose: () => void;
  onGuide: (guide: AgentGuide) => void;
  tc: number;
  siteId: string;
  siteName: string;
  selectedMonth: string;
  monthLabel: string;
  guiding: boolean;
}

type Message = AgentTurn & { id: number; role: "user" | "assistant"; text: string; sources?: string[] };
const PHASES = { off: "", listening: "Escuchando…", thinking: "Consultando las cifras…", speaking: "Zeia está respondiendo…" };

function FormattedAnswer({ text }: { text: string }) {
  return text.split("\n").filter(Boolean).map((row, line) => (
    <p key={line}>{row.split(/(\*\*[^*]+\*\*)/g).map((part, index) =>
      part.startsWith("**") ? <strong key={index}>{part.slice(2, -2)}</strong> : part)}</p>
  ));
}

export function LinearAgentDrawer({ onClose, onGuide, tc, siteId, siteName, selectedMonth, monthLabel, guiding }: Props) {
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [suggestionAttempt, setSuggestionAttempt] = useState(0);
  const [suggestionStatus, setSuggestionStatus] = useState<"loading" | "ready" | "budget" | "unavailable">("loading");
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [loading, setLoading] = useState(false);
  const request = useRef<AbortController | null>(null);
  const context = useRef<AgentTurn>({});
  const sequence = useRef(0);
  const input = useRef<HTMLInputElement>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    input.current?.focus();
    return () => request.current?.abort();
  }, []);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [messages, loading]);
  useEffect(() => {
    if (messages.length) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      fetchAgentSuggestions({ tc, month: selectedMonth, site_id: siteId }, controller.signal)
        .then(result => {
          if (controller.signal.aborted) return;
          setSuggestions(result.questions);
          setSuggestionStatus(result.questions.length ? "ready" : result.status === "budget" ? "budget" : "unavailable");
        })
        .catch(() => { if (!controller.signal.aborted) setSuggestionStatus("unavailable"); });
    }, 180);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [siteId, selectedMonth, tc, messages.length, suggestionAttempt]);

  async function ask(value: string): Promise<string> {
    const clean = value.trim();
    if (clean.length < 2 || request.current) return "";
    const controller = new AbortController();
    request.current = controller;
    const id = ++sequence.current;
    setQuestion("");
    setLoading(true);
    setMessages(rows => [...rows, { id, role: "user", text: clean }]);
    const traces: ToolTraceStep[] = [];
    let text = "";
    let turn: AgentTurn = {};
    try {
      await streamAgentChat({
        question: clean, tc, site_id: siteId, month: selectedMonth,
        previous_topic: context.current.topic ?? undefined,
        previous_month: context.current.period ?? undefined,
        previous_targets: context.current.guide?.targets ??
          (context.current.guide ? [context.current.guide.kind] : undefined),
      }, {
        onTrace(step) { traces.push(step); },
        onDelta(delta) { text += delta; },
        onDone(meta) { turn = meta; },
      }, controller.signal);
      if (!text.trim()) throw new Error("La respuesta se interrumpió.");
      if (turn.topic) context.current = turn;
      setMessages(rows => [...rows, { ...turn, id, role: "assistant", text,
        sources: [...new Set(traces.map(trace => trace.source))] }]);
      if (turn.guide?.navigate) onGuide(turn.guide);
      return [text, ...(turn.options ?? []).map(option => option.question)].join(" ");
    } catch (error) {
      if (!controller.signal.aborted) {
        setMessages(rows => [...rows, { id, role: "assistant",
          text: error instanceof Error ? error.message : "No pudimos completar la consulta." }]);
      }
      return "";
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  const voice = useAgentVoice(ask);
  const inVoice = voice.phase !== "off";

  return (
    <aside className={"zeia-agent-panel" + (guiding ? " zeia-agent-guiding" : "")}
      aria-label="Preguntar a Zeia" onKeyDown={event => { if (event.key === "Escape" && !guiding) onClose(); }}>
      <header className="zeia-agent-header">
        <div className="flex items-center gap-3"><span className="grid size-9 shrink-0 place-items-center overflow-hidden rounded-full bg-[#e5efde]"><ZeiaAvatar decorative/></span><div><small>{siteName}</small><h2>Preguntar a Zeia</h2></div></div>
        <button type="button" onClick={onClose} aria-label="Cerrar copiloto"><X size={20}/></button>
      </header>
      <div className="zeia-agent-controls">
        <small>{monthLabel || "Mes seleccionado"}</small>
        <button type="button" className="approval-button"
          onClick={() => inVoice ? voice.stop() : voice.start(messages.length ? [] : suggestions)} disabled={loading && !inVoice}>
          {inVoice ? <Square size={16}/> : <Mic size={16}/>}
          {inVoice ? "Terminar voz" : "Conversar con Zeia"}
        </button>
      </div>
      {inVoice && (
        <div className="zeia-agent-voice" role="status">
          <Headphones size={18}/><span>{PHASES[voice.phase]}</span>
          {voice.phase === "speaking" && <button type="button" className="approval-button" onClick={voice.interrupt}>Interrumpir</button>}
        </div>
      )}
      {voice.error && <p className="zeia-agent-error" role="status">{voice.error}</p>}
      <div className="zeia-agent-messages" role="log" aria-label="Conversación" aria-live="polite">
        {!messages.length && <p>Consulta qué cargos mueven el gasto de la sede o qué equipo conviene revisar.</p>}
        {messages.map(message => (
          <article className={"zeia-agent-message " + message.role} key={message.role + "-" + message.id}>
            {message.role === "user" ? <p>{message.text}</p> : <FormattedAnswer text={message.text}/>}
            {Boolean(message.sources?.length) && (
              <details><summary>Ver respaldo</summary>{message.sources?.map(source => <p key={source}>{source}</p>)}</details>
            )}
            {message.guide && <button type="button" className="approval-button" onClick={() => onGuide(message.guide!)}>
              {message.topic === "help" ? "Iniciar recorrido" : "Ver en el panel"} <ArrowUpRight size={15}/>
            </button>}
            {message.topic === "help" && !message.guide &&
              <button type="button" className="approval-button" disabled={loading} onClick={() => void ask("Guíame por el panel según las necesidades de esta sede.")}>
                Iniciar recorrido <ArrowUpRight size={15}/>
              </button>}
            {message.options?.map(option => (
              <button type="button" className="approval-button" disabled={loading} key={option.label} onClick={() => void ask(option.question)}>
                {option.label}
              </button>
            ))}
          </article>
        ))}
        {loading && <p role="status">Consultando las cifras de la sede…</p>}
        <div ref={end}/>
      </div>
      <footer className="zeia-agent-footer">
        {!inVoice && !messages.length && suggestions.length > 0 && (
          <div className="zeia-agent-suggestions">
            {suggestions.map(item => <button type="button" key={item} disabled={loading} onClick={() => void ask(item)}>{item}</button>)}
          </div>
        )}
        {!inVoice && !messages.length && suggestionStatus === "loading" && (
          <p className="mb-2 text-sm" role="status">Preparando preguntas para este periodo…</p>
        )}
        {!inVoice && !messages.length && suggestionStatus === "budget" && (
          <p className="mb-2 text-sm" role="status">Se alcanzó el límite diario de IA. Puedes consultar datos de la sede por escrito.</p>
        )}
        {!inVoice && !messages.length && suggestionStatus === "unavailable" && (
          <div className="mb-2 text-sm">
            <p role="status">Las sugerencias no están disponibles. Puedes escribir tu consulta.</p>
            <button type="button" className="simple-link" onClick={() => {
              setSuggestionStatus("loading");
              setSuggestionAttempt(attempt => attempt + 1);
            }}>Volver a generar preguntas</button>
          </div>
        )}
        <form onSubmit={event => { event.preventDefault(); void ask(question); }}>
          <input ref={input} aria-label="Pregunta para Zeia" value={question} maxLength={500}
            onChange={event => setQuestion(event.target.value)} placeholder="Pregunta sobre el gasto de tu sede…" />
          <button type="submit" className="primary-action" disabled={question.trim().length < 2 || loading}>
            <Send size={16}/> Enviar
          </button>
        </form>
      </footer>
    </aside>
  );
}
