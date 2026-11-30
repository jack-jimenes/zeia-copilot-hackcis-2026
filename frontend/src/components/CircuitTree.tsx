"use client";
import Script from "next/script";
import { useEffect, useRef } from "react";
import type { CircuitPareto } from "@/lib/types";

export function CircuitTree({ circuits }: { circuits: CircuitPareto[] }) {
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = document.createElement("zeia-circuit-map") as HTMLElement & { circuits: CircuitPareto[] };
    host.current?.replaceChildren(element);
    customElements.whenDefined("zeia-circuit-map").then(() => {
      if (element.isConnected) element.circuits = circuits;
    });
    return () => element.remove();
  }, [circuits]);
  return <><Script src="/demo/circuit-map.js" /><div ref={host} /></>;
}
