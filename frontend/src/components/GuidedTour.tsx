"use client";

import { driver } from "driver.js";
import "driver.js/dist/driver.css";

export function startZeiaTour() {
  const candidates = [
    {
      element: '[data-tour="bill-panel"]',
      popover: {
        title: "1 · Efecto Mercado vs. Desperdicio",
        description:
          "Compara tu factura en soles contra el consumo real en MWh y descubre si subió por tarifa externa o por consumo evitable.",
      },
    },
    {
      element: '[data-tour="opportunities"]',
      popover: {
        title: "2 · Aprobación en 1 clic",
        description:
          "Cada recomendación muestra el ahorro mensual en soles. Puedes inspeccionar el piso responsable o aprobar la medida al instante.",
      },
    },
    {
      element: '[data-tour="nav-infrastructure"]',
      popover: {
        title: "3 · Edificio isométrico y mapa de calor",
        description:
          "Explora cada piso del plano, abre el zoom interactivo para ver nodos críticos en rojo y revisa qué pasa si apagas un circuito.",
      },
    },
    {
      element: '[data-tour="ask-agent"]',
      popover: {
        title: "4 · Copiloto Ejecutivo IA",
        description:
          "Pregunta en lenguaje natural sobre picos de demanda, consumo de madrugada o proyecciones (también con Ctrl+K).",
      },
    },
    {
      element: '[data-tour="tools-menu"]',
      popover: {
        title: "5 · Recibos, Planos, Histórico y Simulador",
        description:
          "Sube nuevos recibos PDF, planos CAD (.dwg/.dxf), históricos CSV o proyecta el ahorro de 1 a 300 locales.",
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
