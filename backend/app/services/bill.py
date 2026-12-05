"""Desglose del recibo por concepto, en soles con IGV, a partir de las líneas impresas.

Cada concepto se lleva a soles con el tipo de cambio de la consulta y su parte proporcional del IGV impreso, de modo que
las líneas suman exactamente el total del recibo. Solo se usan montos leídos: si falta una línea, no se reparte.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

# (clave, etiqueta, qué la mueve) · "consumo": kWh; "demanda": kW en hora punta; "reactiva": factor de potencia;
# "fijo": cargos que no dependen del uso; "regulado": recargos por ley sobre la energía.
_USD_LINES = (
    ("energia_hp", "Energía en hora punta", "consumo", ("hp_usd",)),
    ("energia_hfp", "Energía fuera de punta", "consumo", ("hfp_usd",)),
    ("energia_exceso", "Exceso de energía contratada", "consumo", ("exceso_energia_hp_usd", "exceso_energia_hfp_usd")),
    ("potencia", "Potencia en hora punta", "demanda", ("potencia_usd", "exceso_potencia_hp_usd", "exceso_potencia_hfp_usd")),
)
_PEN_LINES = (
    ("peaje_principal", "Peaje principal de transmisión", "demanda", ("peaje_principal_pen",)),
    ("peajes_secundarios", "Peajes secundarios", "consumo", ("ad15_pen", "ad6_pen", "cpsee_pen")),
    ("vad", "Distribución (VAD)", "demanda", ("vad_hp_pen", "vad_hfp_pen")),
    ("reactiva", "Energía reactiva", "reactiva", ("reactiva_pen_sin_igv", "reactiva_capacitiva_pen")),
    ("alumbrado", "Alumbrado público", "fijo", ("alumbrado_publico_pen",)),
    ("cargos_fijos", "Cargo fijo y mantenimiento", "fijo", ("cargo_fijo_pen", "mantenimiento_pen", "otros_peajes_pen")),
)
_TAXED_LINES = (
    ("fose", "FOSE (fondo de compensación social)", "regulado", "fose_total_pen"),
    ("ler", "LER (electrificación rural)", "regulado", "ler_total_pen"),
    ("fise", "FISE (inclusión social energética)", "regulado", "fise_total_pen"),
)


def _sum(invoice: dict, keys: tuple[str, ...]) -> float | None:
    values = [invoice.get(key) for key in keys]
    if values[0] is None:
        return None
    return sum(float(value or 0) for value in values)


def total_pen(invoice: dict, tc: float) -> float:
    amount = Decimal(str(invoice.get("total_pen") or 0)) + Decimal(str(invoice.get("total_usd") or 0)) * Decimal(str(tc))
    return float(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def monthly_change(invoices: list[dict], month: str, tc: float) -> dict | None:
    """Compara meses calendario. El efecto precio mantiene las cantidades actuales de cada franja."""
    billed = {row["ym"]: row for row in invoices if not row.get("estimated")}
    current = billed.get(month)
    if not current:
        return None
    previous_month = (date.fromisoformat(month + "-01") - timedelta(days=1)).isoformat()[:7]
    previous = billed.get(previous_month)
    if not previous:
        return None
    baseline = total_pen(previous, tc)
    change = round(total_pen(current, tc) - baseline, 2)
    price = volume = None
    # Precios efectivos de las dos líneas de energía. El recibo puede imprimir un precio promedio.
    if all((row.get(band + "_mwh") or 0) > 0 and row.get(band + "_usd") is not None
           for row in (previous, current) for band in ("hp", "hfp")):
        old_cost_at_new_volume = sum(previous[b + "_usd"] / previous[b + "_mwh"] * current[b + "_mwh"]
                                     for b in ("hp", "hfp"))
        conversion = tc * 1.18
        price = round((current["hp_usd"] + current["hfp_usd"] - old_cost_at_new_volume) * conversion, 2)
        volume = round((old_cost_at_new_volume - previous["hp_usd"] - previous["hfp_usd"]) * conversion, 2)
    largest_other = None
    if price is not None:
        now, old = bill_breakdown(current, tc), bill_breakdown(previous, tc)
        if now and old and now["detailed"] and old["detailed"]:
            previous_lines = {line["key"]: line["pen"] for line in old["lines"]}
            changes = [{"label": line["label"], "delta": round(line["pen"] - previous_lines[line["key"]], 2)}
                       for line in now["lines"] if line["key"] in previous_lines and line["key"] not in ("energia_hp", "energia_hfp")]
            largest_other = max(changes, key=lambda line: abs(line["delta"]), default=None)
    kwh, old_kwh = current.get("medidor_kwh"), previous.get("medidor_kwh")
    return {"previous_month": previous_month, "bill_delta": change, "bill_pct": 100 * change / baseline if baseline else None,
            "kwh_delta": round(kwh - old_kwh, 2) if kwh and old_kwh else None,
            "energy_price_pen": price, "energy_volume_pen": volume, "largest_other": largest_other,
            "other_pen": round(change - price - volume, 2) if price is not None else None}


def bill_breakdown(invoice: dict | None, tc: float) -> dict[str, Any] | None:
    """Conceptos del recibo en S/ con IGV. None si el recibo no trae detalle o es una estimación."""
    if not invoice or invoice.get("estimated"):
        return None
    total = total_pen(invoice, tc)
    if total <= 0:
        return None
    lines: list[dict[str, Any]] = []
    detailed = invoice.get("format") == "kallpa" and all(
        invoice.get(key) for key in ("subtotal_usd", "total_usd", "subtotal_peajes_pen", "total_peajes_pen"))
    if detailed:
        usd_tax = float(invoice["total_usd"]) / float(invoice["subtotal_usd"])
        pen_tax = float(invoice["total_peajes_pen"]) / float(invoice["subtotal_peajes_pen"])
        for key, label, driver, fields in _USD_LINES:
            amount = _sum(invoice, fields)
            if amount:
                lines.append({"key": key, "label": label, "driver": driver, "pen": amount * usd_tax * tc,
                              "currency": "USD", "original": round(amount * usd_tax, 2)})
        for key, label, driver, fields in _PEN_LINES:
            amount = _sum(invoice, fields)
            if amount:
                lines.append({"key": key, "label": label, "driver": driver, "pen": amount * pen_tax,
                              "currency": "PEN", "original": round(amount * pen_tax, 2)})
        for key, label, driver, field in _TAXED_LINES:
            if invoice.get(field):
                lines.append({"key": key, "label": label, "driver": driver, "pen": float(invoice[field]),
                              "currency": "PEN", "original": float(invoice[field])})
    else:
        reactive = float(invoice.get("reactiva_pen_con_igv") or 0) + float(invoice.get("reactive_usd") or 0) * tc
        if reactive > 0:
            lines.append({"key": "reactiva", "label": "Energía reactiva", "driver": "reactiva", "pen": reactive,
                          "currency": "PEN", "original": reactive})
        lines.append({"key": "resto", "label": "Resto del recibo (sin detalle por concepto)", "driver": "sin_detalle",
                      "pen": total - reactive, "currency": "PEN", "original": total - reactive})
    for line in lines:
        line["pen"] = round(line["pen"], 2)
    # El redondeo de cada línea deja céntimos: se ajustan en la línea mayor para cuadrar el total impreso.
    gap = round(total - sum(line["pen"] for line in lines), 2)
    if lines and abs(gap) <= 1.0:
        max(lines, key=lambda line: line["pen"])["pen"] += gap
    for line in lines:
        line["pen"] = round(line["pen"], 2)
        line["share_pct"] = round(100 * line["pen"] / total, 1)
    lines.sort(key=lambda line: -line["pen"])
    validation = invoice.get("validation") or []
    return {
        "ym": invoice.get("ym"), "total_pen": total, "detailed": detailed, "lines": lines,
        "checks_ok": all(check.get("ok") is not False for check in validation) if validation else None,
        "checks": validation,
        "coincident_demand": {
            "kw": invoice.get("demanda_coincidente_kw"), "at": invoice.get("demanda_coincidente_ts"),
            "max_hp_kw": invoice.get("demanda_max_hp_kw"), "max_hp_at": invoice.get("demanda_max_hp_ts"),
            "contracted_kw": invoice.get("potencia_contratada_kw"),
        } if invoice.get("demanda_coincidente_ts") else None,
    }
