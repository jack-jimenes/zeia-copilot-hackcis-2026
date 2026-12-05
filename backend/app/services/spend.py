"""Gasto y oportunidades con fundamento: cada sol sale del recibo o de la telemetría medida.

- El recibo aporta montos, precios, la energía facturada, la demanda coincidente y el recargo por reactiva.
- La telemetría aporta cuánto, dónde y cuándo se consume. El reparto por áreas es proporcional a la energía medida.
- Una oportunidad solo se cuantifica si hay una referencia medida: las noches más eficientes del propio circuito,
  la carga habitual en el intervalo de la demanda coincidente o el recargo impreso de reactiva.
"""

from __future__ import annotations

from typing import Any

from app.services.plan_extractor import EQUIPMENT_LABELS

AREA_NAMES = {**EQUIPMENT_LABELS, "no_medido": "Sin medición propia"}
IGV = 1.18
_PRICE_LINES = (
    # (etiqueta, precio actual - precio base, volumen del mes, factor a soles)
    ("Energía en hora punta", "pu_efectivo_hp_usd_mwh", "hp_mwh", "usd"),
    ("Energía fuera de punta", "pu_efectivo_hfp_usd_mwh", "hfp_mwh", "usd"),
    ("Potencia", "potencia_pu_usd_kw", "potencia_hp_kw", "usd"),
    ("Peaje principal", "peaje_principal_pu_pen_kw", "peaje_principal_kw", "pen"),
    ("VAD en hora punta", "vad_hp_pu_pen_kw", "vad_hp_kw", "pen"),
)


def price_effect(invoice: dict, base: dict, tc: float) -> tuple[float, list[dict[str, Any]]]:
    """Cuánto del recibo se explica solo por cambios de precio frente al recibo base, al volumen del mes."""
    if not (invoice.get("format") == "kallpa" or "brg_factor" in invoice) or "brg_factor" not in base:
        return 0.0, []
    lines = []
    for label, price, volume, currency in _PRICE_LINES:
        if invoice.get(price) is None or base.get(price) is None or invoice.get(volume) is None:
            continue
        delta = (float(invoice[price]) - float(base[price])) * float(invoice[volume]) * IGV
        lines.append({"label": label, "pen": round(delta * (tc if currency == "usd" else 1), 2)})
    ad_now = float(invoice.get("ad15_pu_ctm_kwh") or 0) + float(invoice.get("ad6_pu_ctm_kwh") or 0)
    ad_base = float(base.get("ad15_pu_ctm_kwh") or 0) + float(base.get("ad6_pu_ctm_kwh") or 0)
    if invoice.get("medidor_kwh"):
        lines.append({"label": "Peajes secundarios", "pen": round((ad_now - ad_base) / 100 * invoice["medidor_kwh"] * IGV, 2)})
    if invoice.get("fise_pu_ctm_kwh") is not None and base.get("fise_pu_ctm_kwh") is not None and invoice.get("energia_brg_mwh"):
        lines.append({"label": "FISE", "pen": round((invoice["fise_pu_ctm_kwh"] - base["fise_pu_ctm_kwh"]) / 100
                                                      * invoice["energia_brg_mwh"] * 1000, 2)})
    lines = [line for line in lines if abs(line["pen"]) >= 0.01]
    return round(sum(line["pen"] for line in lines), 2), lines


def measured_areas(summary: dict, total_bill: float, covered_pct: float, savings: dict[str, float]) -> list[dict]:
    """Reparto del recibo por áreas, proporcional a la energía medida; lo no medido queda aparte."""
    areas = {area: float(stats.get("energy_kwh") or 0) for area, stats in (summary.get("areas") or {}).items()}
    measured = sum(areas.values())
    if measured <= 0 or total_bill <= 0:
        return []
    covered = min(max(covered_pct / 100, 0), 1) if covered_pct else 1.0
    budget = total_bill * covered
    rows = []
    for area, kwh in sorted(areas.items(), key=lambda item: -item[1]):
        if kwh <= 0:
            continue
        cost = round(budget * kwh / measured, 2)
        monthly = round(savings.get(area, 0.0), 2)
        rows.append({
            "area_id": area, "name": AREA_NAMES.get(area, area.capitalize()), "subtitle": "Medido",
            "cost_pen": cost, "share_pct": round(100 * cost / total_bill, 2), "energy_kwh": round(kwh, 1),
            "status": "warning" if monthly > 0 else "ok", "plain_headline": AREA_NAMES.get(area, area),
            "plain_diagnosis": f"{kwh:,.0f} kWh medidos en el período ({100 * kwh / measured:.1f} % de lo medido).",
            "plain_strategy": "", "monthly_savings_pen": monthly, "annual_savings_pen": round(monthly * 12, 2),
            "technical_ref": "", "equipment_list": [],
        })
    unmetered = round(total_bill - sum(row["cost_pen"] for row in rows), 2)
    if unmetered > 0.5:
        rows.append({
            "area_id": "no_medido", "name": AREA_NAMES["no_medido"], "subtitle": "Diferencia con el medidor del recibo",
            "cost_pen": unmetered, "share_pct": round(100 * unmetered / total_bill, 2), "status": "ok",
            "plain_headline": AREA_NAMES["no_medido"],
            "plain_diagnosis": "Energía del recibo que no pasa por un medidor propio: cargas sin submedidor y pérdidas.",
            "plain_strategy": "", "monthly_savings_pen": 0.0, "annual_savings_pen": 0.0, "technical_ref": "",
            "equipment_list": [],
        })
    return rows


def closed_doors(night: dict | None, stats: dict, energy_price: float, tc: float) -> dict[str, Any]:
    """Consumo con la tienda cerrada (23:00–07:00): lo medido y lo que excede las mejores noches de cada circuito."""
    total_kwh = float(stats.get("night_kwh") or 0)
    total_pen = round(total_kwh * energy_price, 2) if energy_price > 0 else 0.0
    circuits = []
    for row in (night or {}).get("circuits", []):
        if row["avoidable_kwh"] < 1:
            continue
        pen = row["avoidable_pen"] or 0.0
        circuits.append({
            "circuit_id": row["circuit_id"], "circuit_code": row["circuit_code"], "friendly_name": row["name"],
            "area_id": row["area_id"] or "", "area_label": AREA_NAMES.get(row["area_id"] or "", "Otras cargas"),
            "night_kwh": row["night_kwh"], "night_avg_kw": row["avg_night_kw"], "best_night_kw": row["best_night_kw"],
            "avoidable_kwh": row["avoidable_kwh"], "night_share_pct": 0.0,
            "est_night_pen": pen, "est_night_usd": round(pen / tc, 2) if tc > 0 else 0.0, "is_high": True,
        })
    avoidable_kwh = float((night or {}).get("avoidable_kwh") or 0)
    avoidable_pen = float((night or {}).get("avoidable_pen") or 0)
    lighting = any(row["area_id"] == "iluminacion" for row in circuits)
    hvac = any(row["area_id"] == "climatizacion" for row in circuits)
    if night is None:
        text = "Falta la telemetría por circuito para comparar cada noche con las mejores noches del local."
    elif circuits:
        top = circuits[0]
        text = (f"Con la tienda cerrada se consumieron {avoidable_kwh:,.0f} kWh por encima de las noches más eficientes "
                f"de cada circuito (S/ {avoidable_pen:,.2f}). Lidera {top['friendly_name']}: {top['night_avg_kw']:,.1f} kW "
                f"de noche frente a {top['best_night_kw']:,.1f} kW en sus mejores noches.")
    else:
        text = "Las noches del período se mantuvieron al nivel de las noches más eficientes de cada circuito."
    return {
        "window": "23:00 a 07:00", "window_label": "11:00 PM a 7:00 AM", "night_kwh": round(total_kwh, 1),
        "evitable_night_kwh": round(avoidable_kwh, 1), "cost_pen": round(avoidable_pen, 2),
        "cost_usd": round(avoidable_pen / tc, 2) if tc > 0 else 0.0,
        "total_night_energy_pen": total_pen, "total_night_energy_usd": round(total_pen / tc, 2) if tc > 0 else 0.0,
        "lighting_high_night": lighting, "hvac_high_night": hvac, "high_consumption_circuits": circuits,
        "nights": (night or {}).get("nights", 0), "method": (night or {}).get("method"), "summary_text": text,
    }


PEAK_EXPLANATION = (
    "Kallpa cobra la potencia y el peaje principal sobre la demanda coincidente: los 15 minutos de la hora punta "
    "(18:00 a 23:00) que el recibo indica con fecha y hora. Solo la carga de ese intervalo pesa en esos cargos."
)


def peak_section(measured: dict | None, names: dict[str, dict], coincident: dict | None, invoice: dict | None,
                 kw_hp_pen: float, tc: float) -> dict[str, Any]:
    """Pico medido en hora punta y lo evitable en el intervalo de la demanda coincidente del recibo."""
    devices = []
    peak_kw, peak_ts = 0.0, None
    if measured and measured.get("peak_kw", 0) > 0:
        peak_kw, peak_ts = round(float(measured["peak_kw"]), 2), measured.get("peak_timestamp")
        for device in measured.get("devices", []):
            code = device.get("circuit_code") or ""
            info = names.get(code, {})
            devices.append({"circuit_id": code, "circuit_code": info.get("raw_code", code),
                            "friendly_name": info.get("friendly_name", code), "area_id": device.get("area_id", ""),
                            "kw": round(float(device["kw"]), 2), "share_pct": float(device.get("share_pct") or 0)})
    inv = invoice or {}
    recoverable_kw = float((coincident or {}).get("excess_kw") or 0)
    recoverable_pen = round(recoverable_kw * kw_hp_pen, 2)
    billed_kw = None if inv.get("estimated") else inv.get("demanda_coincidente_kw")
    if coincident is not None:
        culprits = [row for row in coincident["circuits"] if (row["excess_kw"] or 0) >= 0.5]
        if recoverable_kw > 0:
            names_text = ", ".join(f"{row['name']} (+{row['excess_kw']:,.1f} kW)" for row in culprits[:3])
            basis = (f"En el intervalo de la demanda coincidente la sede midió {coincident['site_kw']:,.1f} kW, "
                     f"{recoverable_kw:,.1f} kW sobre lo habitual a esa hora"
                     + (f", sobre todo {names_text}." if names_text else "."))
        else:
            basis = (f"En el intervalo de la demanda coincidente la sede midió {coincident['site_kw']:,.1f} kW, dentro de "
                     f"lo habitual a esa hora ({coincident['expected_kw'] or 0:,.1f} kW): no hubo un pico evitable.")
    elif inv.get("demanda_coincidente_ts") and not inv.get("estimated"):
        basis = "No hay telemetría del intervalo de la demanda coincidente para separar lo evitable."
    else:
        basis = "La parte evitable del cargo de potencia se calcula con la hora de demanda coincidente del recibo."
    return {
        "window": "18:00 a 23:00", "window_label": "6:00 PM a 11:00 PM (hora punta)",
        "peak_kw": peak_kw, "peak_timestamp": peak_ts,
        "contracted_kw": inv.get("potencia_contratada_kw"),
        "billed_demand_kw": billed_kw, "billed_demand_at": None if inv.get("estimated") else inv.get("demanda_coincidente_ts"),
        "kw_hp_pen": round(kw_hp_pen, 2), "kw_hp_usd": round(kw_hp_pen / tc, 2) if tc > 0 else 0.0,
        "est_peak_billing_pen": round(float(billed_kw) * kw_hp_pen, 2) if billed_kw and kw_hp_pen else 0.0,
        "est_peak_billing_usd": round(float(billed_kw) * kw_hp_pen / tc, 2) if billed_kw and kw_hp_pen and tc else 0.0,
        "recoverable_peak_kw": round(recoverable_kw, 1), "recoverable_peak_pen": recoverable_pen,
        "recoverable_peak_usd": round(recoverable_pen / tc, 2) if tc > 0 else 0.0,
        "coincident": coincident, "devices": devices, "basis": basis, "impact_explanation": PEAK_EXPLANATION,
    }


def reactive_sources(circuits: dict[str, dict], names: dict[str, dict], parents: set[str]) -> list[dict[str, Any]]:
    """Circuitos con más energía reactiva inductiva medida (solo circuitos sin submedidores, sin duplicar)."""
    rows = []
    for code, stats in circuits.items():
        kvarh = float(stats.get("reactive_kvarh") or 0)
        if code in parents or kvarh <= 0 or code.startswith("ttatr1"):
            continue
        kwh = float(stats.get("energy_kwh") or 0)
        info = names.get(code, {})
        rows.append({"circuit_id": code, "name": info.get("friendly_name", code), "area_id": info.get("area_id", ""),
                     "kvarh": round(kvarh, 1), "ratio": round(kvarh / kwh, 2) if kwh > 0 else None})
    total = sum(row["kvarh"] for row in rows)
    for row in rows:
        row["share_pct"] = round(100 * row["kvarh"] / total, 1) if total else 0.0
    return sorted(rows, key=lambda row: -row["kvarh"])[:5]


def ledger(*, night: dict | None, peak: dict, reactive_pen: float, reactive_kvarh: float | None,
           reactive_top: list[dict], approvals: dict, data_status: str, rate_note: str) -> list[dict[str, Any]]:
    """Acciones con su ahorro mensual y la evidencia medida que lo respalda."""
    items = []

    def add(action: str, area: str, title: str, axis: str, badge: str, evidence: str, control: str,
            monthly: float, ref: str) -> None:
        if monthly <= 0:
            return
        items.append({"action_id": action, "area_id": area, "area_name": AREA_NAMES.get(area, area), "title": title,
                      "tariff_axis": axis, "tariff_badge": badge, "event_impact_text": evidence,
                      "automation_control": control, "monthly_savings_pen": round(monthly, 2),
                      "annual_savings_pen": round(monthly * 12, 2), "technical_ref": ref, "data_status": data_status,
                      "approved": bool(approvals.get(action, False))})

    groups = {"iluminacion": "ACT_NOCTURNO_PISOS", "climatizacion": "ACT_NOCTURNO_CLIMA"}
    by_action: dict[str, list[dict]] = {}
    for row in (night or {}).get("circuits", []):
        if row["avoidable_kwh"] >= 1 and row["avoidable_pen"]:
            by_action.setdefault(groups.get(row["area_id"], "ACT_SERVICIOS_BASE"), []).append(row)
    titles = {"ACT_NOCTURNO_PISOS": ("iluminacion", "Apagar la iluminación que queda encendida de madrugada"),
              "ACT_NOCTURNO_CLIMA": ("climatizacion", "Apagar la climatización que queda encendida de madrugada"),
              "ACT_SERVICIOS_BASE": ("servicios", "Apagar cargas de servicio que no se usan de madrugada")}
    for action, rows in by_action.items():
        area, title = titles[action]
        top = rows[0]
        evidence = (f"{top['name']}: {top['avg_night_kw']:,.1f} kW promedio de noche frente a {top['best_night_kw']:,.1f} kW "
                    f"en sus mejores noches ({sum(r['avoidable_kwh'] for r in rows):,.0f} kWh de más en el mes).")
        add(action, area, title, "ENERGIA_NOCTURNA", "Energía fuera de horario (23–07 h)", evidence,
            "Programar el apagado de 23:00 a 07:00 y dejar solo lo que sostiene las mejores noches.",
            sum(r["avoidable_pen"] for r in rows), ", ".join(r["circuit_code"] for r in rows[:4]))
    if peak["recoverable_peak_pen"] > 0:
        coincident = peak.get("coincident") or {}
        culprits = [row for row in coincident.get("circuits", []) if (row["excess_kw"] or 0) >= 0.5]
        area = culprits[0]["area_id"] if culprits else "climatizacion"
        add("ACT_PEAK_CHILLERS", area or "climatizacion", "Evitar carga extra en la hora de demanda coincidente",
            "DEMANDA_HORA_PUNTA_15M", "Cargo de potencia (hora punta)", peak["basis"],
            "Escalonar los arranques de mayor carga entre 18:00 y 23:00.",
            peak["recoverable_peak_pen"], ", ".join(row["circuit_code"] for row in culprits[:3]))
    if reactive_pen > 0:
        sources = ", ".join(f"{row['name']} ({row['share_pct']:.0f} %)" for row in reactive_top[:3])
        evidence = (f"Recargo del recibo: S/ {reactive_pen:,.2f}"
                    + (f" por {reactive_kvarh:,.0f} kVArh de exceso" if reactive_kvarh else "") + "."
                    + (f" Mayor reactiva medida: {sources}." if sources else ""))
        add("ACT_REACTIVA_VENT", reactive_top[0]["area_id"] if reactive_top and reactive_top[0]["area_id"] else "climatizacion",
            "Compensar la energía reactiva para eliminar el recargo", "MULTA_ENERGIA_DESPERDICIADA",
            "Recargo del recibo", evidence,
            "Revisar el banco de condensadores y los equipos con bajo factor de potencia.",
            reactive_pen, ", ".join(row["circuit_id"] for row in reactive_top[:3]))
    for item in items:
        item["rate_note"] = rate_note
    items.sort(key=lambda row: -row["monthly_savings_pen"])
    return items
