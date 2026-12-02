"use client";

import { driver } from "driver.js";
import "driver.js/dist/driver.css";

export function startZeiaTour() {
  const candidates = [
    {
      element: '[data-tour="bill-panel"]',
      popover: {
        title: "Factura y consumo",
        description:
          "Compara tu factura en soles contra el consumo real en MWh y descubre si subió por tarifa externa o por consumo evitable.",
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
      element: '[data-tour="tools-menu"]',
      popover: {
        title: "Herramientas",
        description: "Carga el recibo eléctrico de la sede o vuelve a abrir esta guía.",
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
