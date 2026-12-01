"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  ArrowRight,
  AudioLines,
  Building2,
  CheckCircle2,
  Cpu,
  Download,
  Flame,
  Layers3,
  Maximize2,
  MessageCircle,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  Zap,
} from "lucide-react";
import { FloorZoomModal } from "@/components/FloorZoomModal";
import { IsometricBuilding } from "@/components/IsometricBuilding";
import { DEMO_PITCH_RACK } from "@/components/iso/rackModel";
import "./pitch.css";

const TOTAL_SLIDES = 7;

export default function PitchDeckPage() {
  const [slide, setSlide] = useState(0);
  const [zoomOpen, setZoomOpen] = useState(false);
  const [selectedFloorId, setSelectedFloorId] = useState<string>("nivel:2");

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (zoomOpen) return;
      if (e.key === "ArrowRight" || e.key === " ") {
        e.preventDefault();
        setSlide((s) => Math.min(TOTAL_SLIDES - 1, s + 1));
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        setSlide((s) => Math.max(0, s - 1));
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [zoomOpen]);

  function toggleFullscreen() {
    if (!document.fullscreenElement) {
      void document.documentElement.requestFullscreen().catch(() => {});
    } else {
      void document.exitFullscreen().catch(() => {});
    }
  }

  return (
    <div className="pitch-root">
      <header className="pitch-topbar">
        <div className="pitch-brand">
          <span><AudioLines size={18} aria-hidden="true" /></span>
          FisiOps · Zeia Copilot
        </div>
        <div className="pitch-actions">
          <button type="button" className="pitch-btn" onClick={() => window.print()}>
            <Download size={15} aria-hidden="true" />
            Exportar PDF (7 láminas)
          </button>
          <button type="button" className="pitch-btn" onClick={toggleFullscreen}>
            <Maximize2 size={15} aria-hidden="true" />
            Pantalla completa
          </button>
          <Link href="/" className="pitch-btn primary">
            <Sparkles size={15} aria-hidden="true" />
            Abrir App Demo
          </Link>
        </div>
      </header>

      <main className="pitch-stage">
        {/* SLIDE 1 */}
        <section className="pitch-slide" data-hidden={slide !== 0} aria-label="Lámina 1: Portada">
          <div>
            <span className="pitch-kicker">HACK[CIS] UNI 2026 · Track IA & Energía · Sponsor Zeia</span>
            <h1 className="pitch-title">De recibos complejos a decisiones financieras en 5 segundos.</h1>
            <p className="pitch-subtitle">
              Centro de mando ejecutivo para Gerencia General y Operaciones que traduce telemetría eléctrica y planos CAD en ahorro en soles por piso, sin jerga técnica.
            </p>
          </div>
          <div className="pitch-grid-3 items-center">
            <article className="pitch-card highlight">
              <p className="text-xs font-semibold uppercase tracking-wide text-[#185640]">Caso real · Sede Salaverry</p>
              <div className="pitch-stat mt-2 text-[#185640]">-11.7%</div>
              <p className="mt-2 text-sm text-[#365446]">Reducción de consumo en medidor entre mayo y setiembre (238.4 → 210.4 MWh).</p>
            </article>
            <article className="pitch-card alert">
              <p className="text-xs font-semibold uppercase tracking-wide text-rose-800">Paradoja tarifaria</p>
              <div className="pitch-stat mt-2 text-rose-700">+154%</div>
              <p className="mt-2 text-sm text-rose-900">Salto de la factura en dólares (US$ 15.4k → US$ 39.2k · ~S/ 204,391 en setiembre).</p>
            </article>
            <article className="pitch-card">
              <p className="text-xs font-semibold uppercase tracking-wide text-[#52675d]">Nuestra respuesta</p>
              <div className="pitch-stat mt-2">1 Clic</div>
              <p className="mt-2 text-sm text-[#52675d]">Separa alza de mercado vs. desperdicio recuperable por piso y aprueba medidas desde la web.</p>
            </article>
          </div>
          <footer className="pitch-slide-footer">
            <span>Equipo FisiOps · Cliente de prueba S.A. (Kallpa 686 kW)</span>
            <span>Lámina 1 / 7</span>
          </footer>
        </section>

        {/* SLIDE 2 */}
        <section className="pitch-slide" data-hidden={slide !== 1} aria-label="Lámina 2: Hallazgos Reales">
          <div>
            <span className="pitch-kicker">Auditoría Forense · Abril – Setiembre 2026</span>
            <h2 className="pitch-title">¿Por qué subió la factura si la tienda consumió menos?</h2>
            <p className="pitch-subtitle">
              Analizamos 754.6 MB de telemetría 15-min y 6 recibos Kallpa con reconciliación matemática transparente.
            </p>
          </div>
          <div className="pitch-grid-2">
            <div className="pitch-card flex flex-col justify-between">
              <div>
                <h3 className="text-base font-bold">Disparador externo vs. Fugas internas</h3>
                <p className="mt-1 text-xs text-[#52675d]">Precio efectivo en Hora Punta (US$/MWh)</p>
              </div>
              <svg viewBox="0 0 420 170" className="my-3 w-full" role="img" aria-label="Comparativa tarifa mayo vs setiembre">
                <rect x="24" y="108" width="120" height="36" rx="6" fill="#a7c8b1" />
                <text x="84" y="100" textAnchor="middle" fontSize="13" fontWeight="700" fill="#1c342c">US$ 38.59</text>
                <text x="84" y="159" textAnchor="middle" fontSize="11.5" fill="#52675d">Mayo 2026</text>

                <path d="M162 96 L252 46" stroke="#dc2626" strokeWidth="2.5" strokeDasharray="5 4" />
                <text x="206" y="60" textAnchor="middle" fontSize="12" fontWeight="700" fill="#dc2626">+335%</text>

                <rect x="272" y="24" width="120" height="120" rx="6" fill="#dc2626" fillOpacity="0.86" />
                <text x="332" y="17" textAnchor="middle" fontSize="13" fontWeight="700" fill="#991b1b">US$ 168.07</text>
                <text x="332" y="159" textAnchor="middle" fontSize="11.5" fill="#52675d">Setiembre 2026</text>
              </svg>
              <p className="text-xs text-[#52675d]">
                Cobertura auditada: <strong>83.8%</strong> en 3 alimentadores principales + <strong>16.2%</strong> reportado explícitamente como <em>Sin medición propia</em>.
              </p>
            </div>
            <div className="grid gap-3">
              <div className="pitch-card">
                <strong className="flex items-center gap-2 text-sm text-rose-700"><Flame size={16} /> 1. Consumo Fantasma (00:00–06:59)</strong>
                <p className="mt-1 text-xs text-[#52675d]">Alumbrado TG-TR1 (Piso 2 TD-A2 y Piso 1 TD-A1) + carga base TGE-TR1 dejan picos nocturnos de hasta <strong>124.8 kW</strong>.</p>
              </div>
              <div className="pitch-card">
                <strong className="flex items-center gap-2 text-sm text-amber-700"><Zap size={16} /> 2. Picos 15-min en Hora Punta (18:00–23:00)</strong>
                <p className="mt-1 text-xs text-[#52675d]">Arranque simultáneo de Chiller 1 + Chiller 2 lleva la demanda a <strong>601 kW</strong> (cada kW cuesta &gt; S/ 75/mes inc. IGV).</p>
              </div>
              <div className="pitch-card">
                <strong className="flex items-center gap-2 text-sm text-[#185640]"><TrendingUp size={16} /> 3. Multas Crónicas por Reactiva (S/ 6,540 + IGV)</strong>
                <p className="mt-1 text-xs text-[#52675d]">Ventilación TF-VM (PF 0.14 operando 24/7) y escaleras TD-FE (PF 0.45) en 6 meses.</p>
              </div>
            </div>
          </div>
          <footer className="pitch-slide-footer">
            <span>Cero doble conteo: SUM3 = TG-TR2 + TG-TR1 + TGE-TR1</span>
            <span>Lámina 2 / 7</span>
          </footer>
        </section>

        {/* SLIDE 3 */}
        <section className="pitch-slide" data-hidden={slide !== 2} aria-label="Lámina 3: Propuesta de Valor">
          <div>
            <span className="pitch-kicker">Experiencia Gerencial</span>
            <h2 className="pitch-title">Un gerente no interpreta armónicos: decide en 4 pasos.</h2>
            <p className="pitch-subtitle">
              De un recibo PDF y un plano CAD complejo a acciones aprobadas, alertas en vivo y briefing ejecutivo por voz.
            </p>
          </div>
          <div className="pitch-grid-4">
            <article className="pitch-card">
              <Building2 className="text-[#185640]" size={24} />
              <h3 className="mt-3 text-base font-bold">1. Alta en minutos</h3>
              <p className="mt-1.5 text-xs text-[#52675d]">Sube recibo PDF/imagen, plano `.dwg/.dxf` o PDF y un CSV ligero. Progreso en vivo vía SSE.</p>
            </article>
            <article className="pitch-card">
              <Layers3 className="text-[#185640]" size={24} />
              <h3 className="mt-3 text-base font-bold">2. Mapa térmico por piso</h3>
              <p className="mt-1.5 text-xs text-[#52675d]">Vista isométrica interactiva con zoom, mapa de calor y análisis de impacto antes de apagar un circuito.</p>
            </article>
            <article className="pitch-card">
              <MessageCircle className="text-[#185640]" size={24} />
              <h3 className="mt-3 text-base font-bold">3. Copiloto + Voz Sol AI</h3>
              <p className="mt-1.5 text-xs text-[#52675d]">Tool calling directo sobre métricas agregadas en DuckDB y resumen ejecutivo escuchable en 1 clic.</p>
            </article>
            <article className="pitch-card highlight">
              <CheckCircle2 className="text-[#185640]" size={24} />
              <h3 className="mt-3 text-base font-bold">4. Aprobación & IoT vivo</h3>
              <p className="mt-1.5 text-xs text-[#365446]">Aprueba medidas en 1 clic y recibe alertas de demanda 15-min desde el Gateway IoT independiente.</p>
            </article>
          </div>
          <footer className="pitch-slide-footer">
            <span>Lenguaje 100% de negocio · Tour interactivo integrado</span>
            <span>Lámina 3 / 7</span>
          </footer>
        </section>

        {/* SLIDE 4 */}
        <section className="pitch-slide" data-hidden={slide !== 3} aria-label="Lámina 4: Demo Interactiva Isométrica">
          <div>
            <span className="pitch-kicker">Demo Interactiva Embebida · Estilo Anatomy</span>
            <h2 className="pitch-title">Bastidor físico por niveles: desliza una bandeja y haz zoom al mapa de calor.</h2>
          </div>
          <div>
            <IsometricBuilding
              rack={DEMO_PITCH_RACK}
              activeLevelId={selectedFloorId}
              onSelectLevel={(l) => setSelectedFloorId(l.id)}
              onOpenZoom={(l) => {
                setSelectedFloorId(l.id);
                setZoomOpen(true);
              }}
              fig="FIG. 04"
              title="SEDE SALAVERRY · BASTIDOR DE NIVELES"
            />
          </div>
          <footer className="pitch-slide-footer">
            <span>Motor isométrico Anatomy (4 tonos, física de resorte y calor solo sobre evidencia medida)</span>
            <span>Lámina 4 / 7</span>
          </footer>
        </section>

        {/* SLIDE 5 */}
        <section className="pitch-slide" data-hidden={slide !== 4} aria-label="Lámina 5: Arquitectura Cloud y Privacidad">
          <div>
            <span className="pitch-kicker">Arquitectura Cloud & Privacidad (RNF-01 / RNF-05)</span>
            <h2 className="pitch-title">Procesamiento Medallón ligero, aislamiento JWT y cero datos sensibles al LLM.</h2>
          </div>
          <div className="pitch-grid-2 items-center">
            <div className="pitch-card">
              <svg viewBox="0 0 460 240" className="w-full" role="img" aria-label="Diagrama de arquitectura cloud">
                <rect x="14" y="18" width="126" height="58" rx="10" fill="#e5efde" stroke="#185640" />
                <text x="77" y="42" textAnchor="middle" fontSize="12" fontWeight="700" fill="#1c342c">Vercel · Next.js</text>
                <text x="77" y="59" textAnchor="middle" fontSize="10" fill="#52675d">App Gerente + Chart.js</text>

                <rect x="14" y="148" width="126" height="58" rx="10" fill="#fef3c7" stroke="#d97706" />
                <text x="77" y="172" textAnchor="middle" fontSize="12" fontWeight="700" fill="#1c342c">Gateway IoT</text>
                <text x="77" y="189" textAnchor="middle" fontSize="10" fill="#52675d">Lecturas 15-min en vivo</text>

                <path d="M140 47 H182 M140 177 H182 V88 H182" stroke="#185640" strokeWidth="2" fill="none" />

                <rect x="182" y="54" width="136" height="122" rx="12" fill="#185640" />
                <text x="250" y="88" textAnchor="middle" fontSize="13" fontWeight="700" fill="#fff">Railway · FastAPI</text>
                <text x="250" y="108" textAnchor="middle" fontSize="10.5" fill="#d6eac9">DuckDB + Parquet</text>
                <text x="250" y="126" textAnchor="middle" fontSize="10.5" fill="#d6eac9">Parser CAD (ezdxf)</text>
                <text x="250" y="144" textAnchor="middle" fontSize="10.5" fill="#d6eac9">Copiloto Tool Calling</text>

                <path d="M318 82 H346 M318 148 H346" stroke="#185640" strokeWidth="2" fill="none" />

                <rect x="346" y="42" width="102" height="64" rx="10" fill="#ffffff" stroke="#185640" />
                <text x="397" y="68" textAnchor="middle" fontSize="12" fontWeight="700" fill="#1c342c">Supabase</text>
                <text x="397" y="86" textAnchor="middle" fontSize="10" fill="#52675d">RLS + Storage &lt;30MB</text>

                <rect x="346" y="128" width="102" height="64" rx="10" fill="#ffffff" stroke="#3b6e8c" />
                <text x="397" y="154" textAnchor="middle" fontSize="12" fontWeight="700" fill="#1c342c">Gemini + Sol AI</text>
                <text x="397" y="172" textAnchor="middle" fontSize="10" fill="#52675d">Solo métricas agregadas</text>
              </svg>
            </div>
            <div className="grid gap-3">
              <div className="pitch-card">
                <strong className="flex items-center gap-2 text-sm"><Cpu size={16} className="text-[#185640]" /> Escala eficiente (754.6 MB → 7 MB)</strong>
                <p className="mt-1 text-xs text-[#52675d]">DuckDB compacta el histórico crudo a Parquet en Storage. Consultas ejecutivas Gold en &lt; 25 ms.</p>
              </div>
              <div className="pitch-card">
                <strong className="flex items-center gap-2 text-sm"><ShieldCheck size={16} className="text-[#185640]" /> Privacidad y Multi-tenant por `owner_id`</strong>
                <p className="mt-1 text-xs text-[#52675d]">Aislamiento estricto por usuario en Supabase/JWT y cero exposición de datos corporativos al modelo de IA.</p>
              </div>
            </div>
          </div>
          <footer className="pitch-slide-footer">
            <span>Suite automatizada verificada en Windows y Docker limpio</span>
            <span>Lámina 5 / 7</span>
          </footer>
        </section>

        {/* SLIDE 6 */}
        <section className="pitch-slide" data-hidden={slide !== 5} aria-label="Lámina 6: Modelo de Escala">
          <div>
            <span className="pitch-kicker">Escalamiento Multi-Sede · Business Case</span>
            <h2 className="pitch-title">Proyección transparente de 1 a 300 locales por arquetipos.</h2>
            <p className="pitch-subtitle">
              Nunca mezclamos hechos auditados con proyecciones: cada cifra escalada exhibe su etiqueta de validación y rango conservador.
            </p>
          </div>
          <div className="pitch-grid-3">
            <article className="pitch-card">
              <span className="inline-block rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-900">20% · Formato Grande</span>
              <h3 className="mt-3 text-lg font-bold">Factor 1.24×</h3>
              <p className="mt-1 text-xs text-[#52675d]">Tiendas ancla con chillers dedicados y alta carga de climatización.</p>
            </article>
            <article className="pitch-card highlight">
              <span className="inline-block rounded-full bg-white px-2.5 py-0.5 text-xs font-semibold text-[#185640]">50% · Formato Estándar</span>
              <h3 className="mt-3 text-lg font-bold">Factor 1.00×</h3>
              <p className="mt-1 text-xs text-[#365446]">Benchmark base calibrado directamente con la auditoría de Sede Salaverry.</p>
            </article>
            <article className="pitch-card">
              <span className="inline-block rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-900">30% · Formato Compacto</span>
              <h3 className="mt-3 text-lg font-bold">Factor 0.76×</h3>
              <p className="mt-1 text-xs text-[#52675d]">Locales express donde predominan iluminación fuera de horario y reactiva.</p>
            </article>
          </div>
          <div className="pitch-card flex flex-wrap items-center justify-between gap-4">
            <div>
              <span className="rounded bg-amber-100 px-2 py-0.5 text-[11px] font-bold text-amber-900">PROYECCIÓN · POR VALIDAR</span>
              <p className="mt-1 text-sm font-semibold">Simulador en vivo con palancas de Peak Shaving (kW), Apagado Nocturno (%) y Reactiva (%).</p>
            </div>
            <Link href="/" className="pitch-btn primary">Probar Simulador 1–300</Link>
          </div>
          <footer className="pitch-slide-footer">
            <span>Cálculo de Payback en meses y toneladas de CO₂ evitadas al año</span>
            <span>Lámina 6 / 7</span>
          </footer>
        </section>

        {/* SLIDE 7 */}
        <section className="pitch-slide" data-hidden={slide !== 6} aria-label="Lámina 7: Cierre">
          <div>
            <span className="pitch-kicker">Listo para Validar en Campo</span>
            <h2 className="pitch-title">Prueba FisiOps · Zeia Copilot ahora en 1 clic.</h2>
            <p className="pitch-subtitle">
              Accede a la cuenta demo pre-cargada sin registros largos, recorre el tour guiado y audita los pisos en vivo.
            </p>
          </div>
          <div className="pitch-grid-2 items-center">
            <div className="pitch-card highlight space-y-3">
              <h3 className="text-lg font-bold">Lo que ya puedes validar hoy</h3>
              <ul className="space-y-2 text-sm text-[#2c4b3d]">
                <li>✓ Acceso Demo en 1 clic + Tour guiado interactivo (`driver.js`).</li>
                <li>✓ Gráficos combinados Factura vs. MWh / Tarifa HP (`Chart.js`).</li>
                <li>✓ Edificio isométrico con zoom modal y mapa de calor por piso.</li>
                <li>✓ Gateway IoT 15-min en vivo + Copiloto DuckDB + Voz Sol AI.</li>
              </ul>
              <div className="pt-2">
                <Link href="/" className="pitch-btn primary">
                  <Sparkles size={15} aria-hidden="true" />
                  Entrar a la Demo en vivo
                </Link>
              </div>
            </div>
            <div className="pitch-card space-y-2">
              <h3 className="text-base font-bold">Equipo FisiOps · UNMSM</h3>
              <p className="text-sm text-[#52675d]"><strong>Jack</strong> — ETL Medallón DuckDB, Parser Kallpa & Agente IA</p>
              <p className="text-sm text-[#52675d]"><strong>Eli</strong> — Frontend Ejecutivo Next.js, CAD UX & Despliegue Cloud</p>
              <p className="text-sm text-[#52675d]"><strong>Juan Pablo & Matías</strong> — Topología Eléctrica, Business Case & Pitch</p>
            </div>
          </div>
          <footer className="pitch-slide-footer">
            <span>Gracias · Preguntas del jurado</span>
            <span>Lámina 7 / 7</span>
          </footer>
        </section>
      </main>

      <nav className="pitch-controls" aria-label="Controles de presentación">
        <button
          type="button"
          className="pitch-btn"
          disabled={slide === 0}
          onClick={() => setSlide((s) => Math.max(0, s - 1))}
        >
          <ArrowLeft size={15} aria-hidden="true" />
          Anterior
        </button>
        <div className="pitch-dots" role="tablist" aria-label="Ir a lámina">
          {Array.from({ length: TOTAL_SLIDES }, (_, i) => (
            <button
              key={i}
              type="button"
              className="pitch-dot"
              aria-current={slide === i ? "true" : undefined}
              aria-label={`Lámina ${i + 1}`}
              onClick={() => setSlide(i)}
            />
          ))}
        </div>
        <button
          type="button"
          className="pitch-btn"
          disabled={slide === TOTAL_SLIDES - 1}
          onClick={() => setSlide((s) => Math.min(TOTAL_SLIDES - 1, s + 1))}
        >
          Siguiente
          <ArrowRight size={15} aria-hidden="true" />
        </button>
      </nav>

      <FloorZoomModal
        open={zoomOpen}
        rack={DEMO_PITCH_RACK}
        selectedLevelId={selectedFloorId}
        onSelectLevelId={setSelectedFloorId}
        onClose={() => setZoomOpen(false)}
      />
    </div>
  );
}
