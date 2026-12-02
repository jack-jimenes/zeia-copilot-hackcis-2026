"use client";

import { useEffect, useRef, useState } from "react";

type RecognitionResult = { isFinal: boolean; 0: { transcript: string } };
type Recognition = {
  lang: string;
  interimResults: boolean;
  onresult: ((event: { results: ArrayLike<RecognitionResult> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  abort: () => void;
};

function recognitionConstructor() {
  const browser = window as Window & {
    SpeechRecognition?: new () => Recognition;
    webkitSpeechRecognition?: new () => Recognition;
  };
  return browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
}

type VoicePhase = "off" | "listening" | "thinking" | "speaking";
type VoiceSession = { active: boolean; turn: number; recognition: Recognition | null };

function release(current: VoiceSession) {
  current.turn++;
  const recognition = current.recognition;
  if (recognition) {
    recognition.onend = null;
    recognition.onerror = null;
    recognition.onresult = null;
    recognition.abort();
    current.recognition = null;
  }
  window.speechSynthesis?.cancel();
}

export function useAgentVoice(submit: (text: string) => Promise<string>) {
  const submitRef = useRef(submit);
  const session = useRef<VoiceSession>({ active: false, turn: 0, recognition: null });
  const [phase, setPhase] = useState<VoicePhase>("off");
  const [error, setError] = useState("");
  useEffect(() => { submitRef.current = submit; }, [submit]);

  function stop() {
    session.current.active = false;
    release(session.current);
    setPhase("off");
  }

  useEffect(() => {
    const current = session.current;
    return () => {
      current.active = false;
      release(current);
    };
  }, []);

  function speak(answer: string, turn: number) {
    const text = answer.replace(/\*\*|\x60/g, "").replace(/S\/\s*([\d,.]+)/g, "$1 soles");
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "es-PE";
    setPhase("speaking");
    function resume() {
      if (session.current.active && session.current.turn === turn) listen();
    }
    utterance.onend = resume;
    utterance.onerror = resume;
    window.speechSynthesis.speak(utterance);
  }

  function listen() {
    const current = session.current;
    if (!current.active) return;
    const Recognizer = recognitionConstructor();
    if (!Recognizer || !window.speechSynthesis) {
      stop();
      setError("La conversación por voz requiere un navegador compatible. Puedes continuar por texto.");
      return;
    }
    const recognition = new Recognizer();
    const turn = ++current.turn;
    current.recognition = recognition;
    recognition.lang = "es-PE";
    recognition.interimResults = false;
    let transcript = "";
    setPhase("listening");
    recognition.onresult = event => {
      transcript = Array.from(event.results).filter(result => result.isFinal)
        .map(result => result[0].transcript).join(" ").trim();
    };
    recognition.onerror = event => {
      if (current.turn !== turn || event.error === "no-speech") return;
      stop();
      setError(event.error === "not-allowed" || event.error === "service-not-allowed"
        ? "Habilita el micrófono en el navegador para conversar con Zeia."
        : "No pudimos reconocer la voz. Puedes reintentar o seguir por texto.");
    };
    recognition.onend = async () => {
      if (!current.active || current.turn !== turn) return;
      current.recognition = null;
      if (!transcript) {
        listen();
        return;
      }
      setPhase("thinking");
      const answer = await submitRef.current(transcript);
      if (!current.active || current.turn !== turn) return;
      if (!answer) {
        listen();
        return;
      }
      speak(answer, turn);
    };
    try {
      recognition.start();
    } catch {
      stop();
      setError("No pudimos iniciar el micrófono. Puedes continuar por texto.");
    }
  }

  function start(suggestions: string[] = []) {
    setError("");
    session.current.active = true;
    if (suggestions.length && recognitionConstructor() && window.speechSynthesis) {
      speak("Podemos empezar por estas ideas. " + suggestions.join(" "), ++session.current.turn);
    } else listen();
  }

  function interrupt() {
    release(session.current);
    listen();
  }

  return { phase, error, start, stop, interrupt };
}
