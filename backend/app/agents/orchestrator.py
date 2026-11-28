"""Agente Ejecutivo (cara al Gerente) usando Gemini SDK (`google-genai`) con fallback determinístico."""

from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.services.analytics import get_dashboard_payload


def _build_gold_context(data: dict[str, Any]) -> str:
    k = data["current_kpis"]
    top_anoms = data["anomalies"][:5]
    top_circuits = [c for c in data["pareto_circuits"] if c["level"] == "subcircuit"][:6]

    anom_lines = "\n".join(
        f"- [{a['category']}] {a['title']} | Circuito {a['dwg_code']} | Ventana {a['time_window']} | Impacto S/ {a['est_impact_pen']:,.2f}/mes"
        for a in top_anoms
    )
    circ_lines = "\n".join(
        f"- {c['friendly_name']} ({c['dwg_code']}): {c['total_kwh']:,.0f} kWh/mes (S/ {c['est_cost_pen']:,.2f}), noche {c['night_avg_kw']} kW, PF {c['avg_pf']}"
        for c in top_circuits
    )

    return (
        f"SEDE: {data['site']['client']} - {data['site']['branch']} (Suministro {data['site']['supply_id']})\n"
        f"MES ANALIZADO: {k['label']} ({k['ym']}) | TC: S/ {data['exchange_rate']:.2f}\n"
        f"FACTURA TOTAL: S/ {k['total_bill_pen']:,.2f} (US$ {k['total_usd']:,.2f} + S/ {k['total_pen_raw']:,.2f})\n"
        f"EFECTO MERCADO VS ABRIL: S/ {k['efecto_mercado_pen']:,.2f} (Tarifa HP efectiva subió a US$ {k['pu_efectivo_hp_usd_mwh']:.2f}/MWh)\n"
        f"DESPERDICIO 100% RECUPERABLE: S/ {k['desperdicio_total_pen']:,.2f}/mes "
        f"(Nocturno S/ {k['desperdicio_nocturno_pen']:,.2f} + Picos HP S/ {k['desperdicio_picos_hp_pen']:,.2f} + Reactiva S/ {k['desperdicio_reactiva_pen']:,.2f})\n"
        f"COBERTURA MEDIDORES: {k['covered_pct']}% sub-medido ({k['sum3_kwh']:,.0f} kWh) / {k['unmetered_pct']}% cargas generales no sub-medidas\n"
        f"DEMANDA COINCIDENTE: {k['demanda_coincidente_kw']} kW (contratada 686 kW, costo marginal S/ {k['kw_hp_pen']}/kW-mes)\n"
        f"\nHALLAZGOS PRINCIPALES (SISTEMICOS vs PUNTUALES):\n{anom_lines}\n"
        f"\nTOP CIRCUITOS:\n{circ_lines}"
    )


def _deterministic_answer(question: str, data: dict[str, Any]) -> tuple[str, str]:
    q = question.lower()
    k = data["current_kpis"]
    anoms = data["anomalies"]

    if any(w in q for w in ("subi", "factura", "mercado", "tarifa", "kallpa", "por qué", "por que", "caro")):
        ans = (
            f"**Diagnóstico Forense ({k['label']}):** La factura cerró en **S/ {k['total_bill_pen']:,.2f}** "
            f"(US$ {k['total_usd']:,.2f} + S/ {k['total_pen_raw']:,.2f}). "
            f"Frente a abril, **S/ {k['efecto_mercado_pen']:,.2f}** del aumento se debe al **Efecto Mercado externo** "
            f"(el precio efectivo de energía en Hora Punta pasó de US$ 38.59 a **US$ {k['pu_efectivo_hp_usd_mwh']:.2f}/MWh**), "
            f"no a un mayor consumo de la tienda.\n\n"
            f"Lo importante para gerencia: aún tenemos **S/ {k['desperdicio_total_pen']:,.2f}/mes** "
            f"(**S/ {k['desperdicio_total_pen']*12:,.2f}/año**) en desperdicio 100% recuperable dentro de la tienda."
        )
        return ans, anoms[0]["anomaly_id"]

    if any(w in q for w in ("noche", "madrugada", "puerta", "alumbrado", "luz", "luces", "fantasma")):
        night_anom = next((a for a in anoms if "NOCTURNO" in a["anomaly_id"] or "INCIDENCIA" in a["anomaly_id"]), anoms[0])
        sep_note = " y en setiembre Piso 1 (`TD-A1`) repuntó a 4.6 kW" if data.get("has_september") else ""
        ans = (
            f"**Consumo a Puertas Cerradas (00:00–06:59 h):** Detectamos un desperdicio recuperable de "
            f"**S/ {k['desperdicio_nocturno_pen']:,.2f}/mes** (~{k['evitable_night_kwh']:,.0f} kWh/mes evitables).\n\n"
            f"• **Problema sistémico:** Iluminación Piso 2 (`TD-A2`) y Servicios (`TGE-TR1`) mantienen carga base de madrugada{sep_note}.\n"
            f"• **Incidencias puntuales:** Noches como el 19/05 y 20/06 dejaron iluminación comercial encendida hasta 6.7 horas seguidas (hasta 124.8 kW).\n\n"
            f"**Acción recomendada:** Enviar orden técnica al tablero `{night_anom['dwg_code']}` para automatizar el corte a las 22:00 h."
        )
        return ans, night_anom["anomaly_id"]

    if any(w in q for w in ("pico", "punta", "chiller", "hvac", "aire", "demanda")):
        peak_anom = next((a for a in anoms if "PICO_HP" in a["anomaly_id"]), anoms[0])
        ans = (
            f"**Picos de Demanda en Hora Punta (18:00–23:00 h):** En {k['label']} la demanda coincidente facturada fue "
            f"**{k['demanda_coincidente_kw']} kW** (cada kW adicional cuesta **S/ {k['kw_hp_pen']:.2f}/mes** con IGV).\n\n"
            f"• **Hallazgo clave:** En eventos puntuales (como el 03/07 y 25/07), **Chiller 1 y Chiller 2 (`CHILL1` + `CHILL2`)** "
            f"arrancaron simultáneamente en Hora Punta, disparando la demanda total por encima de 525–601 kW.\n"
            f"• **Potencial de ahorro:** Escalonando ambos chillers y pre-enfriando la tienda antes de las 18:00 h se recuperan "
            f"**S/ {k['desperdicio_picos_hp_pen']:,.2f}/mes**."
        )
        return ans, peak_anom["anomaly_id"]

    if any(w in q for w in ("reactiv", "multa", "penal", "factor", "banco", "condensador")):
        reac_anom = next((a for a in anoms if "REACTIVA" in a["anomaly_id"]), anoms[0])
        period_lbl = "abril–setiembre acumula **S/ 7,717.62 con IGV**" if data.get("has_september") else "abril–agosto acumula **S/ 6,565.80 con IGV**"
        ans = (
            f"**Multa por Energía Reactiva (Problema Sistémico):** En {k['label']} Kallpa cobró **S/ {k['desperdicio_reactiva_pen']:,.2f}** (inc. IGV) "
            f"por exceso de energía reactiva inductiva. En el periodo {period_lbl}.\n\n"
            f"• **Culpables exactos en nuestros tableros:** Ventilación Mecánica (`TF-VM`, factor de potencia 0.14 operando 24/7), "
            f"Chillers/UMAS en `TG-TR2` y Fuerza Especial (`TD-FE`, PF 0.45). El alumbrado (`TG-TR1`) no genera multa.\n\n"
            f"**Acción:** Revisar banco de condensadores en `TG-TR2` y colocar compensación/timer en `TF-VM`."
        )
        return ans, reac_anom["anomaly_id"]

    # Respuesta ejecutiva integral por defecto
    top = anoms[0]
    ans = (
        f"**Resumen Ejecutivo Salaverry — {k['label']}:**\n"
        f"• **Factura Total:** S/ {k['total_bill_pen']:,.2f} (TC S/ {data['exchange_rate']:.2f}).\n"
        f"• **Efecto Mercado Externo:** S/ {k['efecto_mercado_pen']:,.2f} por alza tarifaria de Kallpa.\n"
        f"• **Ahorro 100% Recuperable Hoy:** **S/ {k['desperdicio_total_pen']:,.2f}/mes** (**S/ {k['desperdicio_total_pen']*12:,.2f}/año** en 1 sede): "
        f"S/ {k['desperdicio_nocturno_pen']:,.2f} nocturno + S/ {k['desperdicio_picos_hp_pen']:,.2f} picos HP + S/ {k['desperdicio_reactiva_pen']:,.2f} reactiva.\n"
        f"• **Prioridad #1 ({top['category']}):** {top['title']} (`{top['dwg_code']}`)."
    )
    return ans, top["anomaly_id"]


def chat_executive(
    question: str,
    tc: float | None = None,
    month: str | None = None,
) -> dict[str, Any]:
    data = get_dashboard_payload(tc=tc, month=month)
    context = _build_gold_context(data)
    _, suggested_id = _deterministic_answer(question, data)

    if settings.GEMINI_API_KEY:
        try:
            from google import genai

            client = genai.Client(api_key=settings.GEMINI_API_KEY)
            system_prompt = (
                "Eres Zeia Copilot, asesor ejecutivo de eficiencia energética para el Gerente General de Cliente de prueba S.A. (sin formación eléctrica). "
                "REGLAS: 1) Responde en español conciso, directo y cuantificado en Soles (S/). "
                "2) Prohibido usar jerga eléctrica sin traducirla a impacto de negocio y acción concreta. "
                "3) Diferencia explícitamente entre 'Problema sistémico' e 'Incidencia puntual'. "
                "4) Usa exclusivamente los datos reales entregados en el contexto."
            )
            interaction = client.interactions.create(
                model=settings.GEMINI_MODEL,
                system_instruction=system_prompt,
                input=f"CONTEXTO REAL GOLD:\n{context}\n\nPREGUNTA DEL GERENTE:\n{question}",
            )
            if interaction.output_text:
                return {
                    "mode": "gemini",
                    "model": settings.GEMINI_MODEL,
                    "answer": interaction.output_text.strip(),
                    "suggested_work_order_id": suggested_id,
                    "month": data["selected_month"],
                }
        except Exception:
            pass

    answer, suggested_id = _deterministic_answer(question, data)
    return {
        "mode": "deterministic_gold",
        "model": "gold-duckdb-engine",
        "answer": answer,
        "suggested_work_order_id": suggested_id,
        "month": data["selected_month"],
    }
