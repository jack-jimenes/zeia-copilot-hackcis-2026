"use client";

import { driver } from "driver.js";
import "driver.js/dist/driver.css";
import type { AgentGuide, AgentTarget } from "@/lib/types";

export const DEMO_TOUR_PENDING_KEY = "zeia_demo_tour_pending";

const destinations: Record<AgentTarget, [string, string, string]> = {
  period: ["report-period", "Periodo consultado", "Zeia seleccionó el mes que pediste."],
  bill: ["agent-bill", "Total del recibo", "Aquí se muestra el importe facturado para el periodo."],
  consumption: ["agent-consumption", "Consumo del mes", "Aquí aparece la energía del período seleccionado y su fuente."],
  reactive: ["agent-reactive", "Cargo por reactiva", "Revisa el exceso facturado y su impacto en el gasto."],
  equipment: ["agent-infrastructure", "Equipo medido", "Este punto del plano está vinculado a las lecturas consultadas."],
  infrastructure: ["agent-infrastructure", "Infraestructura", "Explora pisos y circuitos de la sede."],
  peak: ["agent-peak", "Pico en hora punta", "Revisa la demanda simultánea y los equipos identificados en ese corte."],
  night: ["agent-night", "Consumo con la tienda cerrada", "Aquí se estima el costo de la operación fuera del horario de atención."],
  anomalies: ["agent-anomalies", "Consumo fuera de lo habitual", "Revisa cuándo ocurrió, dónde y cuál fue el impacto estimado."],
  opportunities: ["opportunities", "Oportunidades de ahorro", "Revisa las medidas y el ahorro estimado de la sede."],
  simulator: ["simulate-savings", "Simular ahorro", "Prueba cambios de consumo y compara el impacto estimado."],
};

export function startAgentTour(guide: AgentGuide, finish: () => void, advance?: () => void) {
  const [anchor, title, description] = destinations[guide.kind];
  const selector = '[data-tour="' + anchor + '"]';
  const equipment = guide.kind === "equipment" && guide.circuit;
  const equipmentSelector = equipment ? '[data-agent-equipment="' + CSS.escape(equipment) + '"]' : null;
  let tour: ReturnType<typeof driver> | undefined;
  let dismissed = false;
  let timeout = 0;
  const observer = new MutationObserver(() => show(false));
  function show(allowFallback: boolean) {
    const exact = equipmentSelector ? document.querySelector(equipmentSelector) : document.querySelector(selector);
    const target = exact || (allowFallback ? document.querySelector(selector) : null);
    if (!target) {
      if (allowFallback) (advance ?? finish)();
      return;
    }
    observer.disconnect();
    for (let node = target.parentElement; node; node = node.parentElement) {
      if (node instanceof HTMLDetailsElement) node.open = true;
      if (node instanceof HTMLDialogElement && !node.open) {
        // El cuadro queda en la capa superior y contiene su propio foco y cierre.
        node.showModal();
        (advance ?? finish)();
        return;
      }
    }
    window.clearTimeout(timeout);
    tour = driver({
      nextBtnText: "Siguiente",
      doneBtnText: advance ? "Siguiente" : "Listo",
      popoverClass: "zeia-driver-popover",
      onDestroyed: () => { if (!dismissed) finish(); },
      steps: [{
        element: target,
        popover: {
          title: exact && equipment ? guide.label || title : title,
          description: exact ? description : "El equipo está medido en el histórico. Su ubicación exacta en este plano está pendiente de confirmar.",
          onDoneClick: () => {
            dismissed = Boolean(advance);
            tour?.destroy();
            advance?.();
          },
        },
      }],
    });
    tour.drive();
  }
  observer.observe(document.body, { childList: true, subtree: true });
  timeout = window.setTimeout(() => show(true), 3500);
  show(false);
  return () => {
    dismissed = true;
    observer.disconnect();
    window.clearTimeout(timeout);
    if (tour?.isActive()) tour.destroy();
  };
}

export function startZeiaTour() {
  const candidates = [
    {
      element: '[data-tour="bill-panel"]',
      popover: {
        title: "Factura y consumo",
        description:
          "Revisa el gasto facturado y cómo cambió frente al mes anterior.",
      },
    },
    {
      element: '[data-tour="opportunities"]',
      popover: {
        title: "Oportunidades de ahorro",
        description:
          "Cada recomendación muestra el ahorro mensual en soles. Puedes inspeccionar el piso responsable o aprobar la medida al instante.",
      },
    },
    {
      element: '[data-tour="nav-infrastructure"]',
      popover: {
        title: "Infraestructura",
        description:
          "Explora los pisos, el plano y los circuitos de la sede seleccionada.",
      },
    },
    {
      element: '[data-tour="ask-agent"]',
      popover: {
        title: "Preguntar a Zeia",
        description:
          "Pregunta en lenguaje natural sobre picos de demanda, consumo de madrugada o proyecciones (también con Ctrl+K).",
      },
    },
    {
      element: '[data-tour="simulate-savings"]',
      popover: {
        title: "Simular ahorro",
        description: "Proyecta el impacto de reducir el consumo en una sede o en varios locales.",
      },
    },
    {
      element: '[data-tour="quick-guide"]',
      disableActiveInteraction: true,
      popover: {
        title: "Guía rápida",
        description: "Puedes volver a abrir este recorrido desde el encabezado.",
      },
    },
  ];

  const steps = candidates.filter((step) => document.querySelector(step.element));
  if (!steps.length) return;

  const tour = driver({
    showProgress: true,
    animate: true,
    allowClose: true,
    nextBtnText: "Siguiente",
    prevBtnText: "Anterior",
    doneBtnText: "Listo",
    progressText: "{{current}} de {{total}}",
    popoverClass: "zeia-driver-popover",
    steps,
  });
  tour.drive();
}

/** Recorrido de Infraestructura: del gasto de la sede al equipo dentro del piso. */
export function startInfrastructureTour() {
  const candidates = [
    {
      element: '[data-tour="cad-metrics"]',
      popover: { title: "Lo que gasta la sede", description: "Gasto del mes, proyección y costo por hora, calculados con el recibo y las lecturas medidas." },
    },
    {
      element: '[data-tour="cad-twin"]',
      popover: {
        title: "Gemelo eléctrico del edificio",
        description: "Zeia armó este edificio leyendo el plano unifilar. Cada losa es un piso; su brillo va del verde al coral según cuánto gasta.",
      },
    },
    {
      element: '[data-tour="cad-riser"]',
      popover: { title: "Montante eléctrico", description: "La energía entra por la acometida y sube por el montante hasta los tableros de cada piso." },
    },
    {
      element: '[data-tour="cad-floors"]',
      popover: { title: "Elige un piso", description: "Toca un piso en el edificio o en esta lista. Los pisos de arriba se separan para mostrar sus equipos." },
    },
    {
      element: '[data-tour="cad-floor-detail"]',
      popover: { title: "Plano del piso", description: "Tableros, equipos y su gasto estimado. Toca un equipo para ver de qué tablero se alimenta." },
    },
    {
      element: '[data-tour="cad-views"]',
      popover: { title: "Por revisar", description: "Lo que el plano no deja claro queda aquí para que alguien lo confirme. Con el lector actual, el plano de Salaverry quedó completo." },
    },
  ];
  const steps = candidates.filter((step) => document.querySelector(step.element));
  if (!steps.length) return;
  driver({
    showProgress: true,
    animate: true,
    allowClose: true,
    smoothScroll: true,
    stagePadding: 6,
    stageRadius: 14,
    nextBtnText: "Siguiente",
    prevBtnText: "Anterior",
    doneBtnText: "Listo",
    progressText: "{{current}} de {{total}}",
    popoverClass: "zeia-driver-popover",
    steps,
  }).drive();
}
