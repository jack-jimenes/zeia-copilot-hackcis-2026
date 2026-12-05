"""Parser de recibos PDF de Kallpa Generación (Cliente de prueba S.A. — Salaverry).

Reutilizado tanto por el pipeline batch Medallón (`run_medallion.py`) como por el
endpoint de ingesta en vivo de FastAPI (`POST /api/invoices/upload`).
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

import pdfplumber

MONTH_MAP = {
    "enero": ("01", "Ene"),
    "febrero": ("02", "Feb"),
    "marzo": ("03", "Mar"),
    "abril": ("04", "Abr"),
    "mayo": ("05", "May"),
    "junio": ("06", "Jun"),
    "julio": ("07", "Jul"),
    "agosto": ("08", "Ago"),
    "setiembre": ("09", "Sep"),
    "septiembre": ("09", "Sep"),
    "octubre": ("10", "Oct"),
    "noviembre": ("11", "Nov"),
    "diciembre": ("12", "Dic"),
}


def _to_float(val: str) -> float:
    return float(val.replace(",", "").strip())


def _extract_text(source: str | Path | bytes) -> str:
    if isinstance(source, (bytes, bytearray)):
        stream = io.BytesIO(source)
        with pdfplumber.open(stream) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages)
    with pdfplumber.open(str(source)) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages)


def parse_kallpa_pdf(source: str | Path | bytes, filename: str = "") -> dict[str, Any]:
    """Extrae todos los campos contractuales, de consumo y tarifarios de un recibo Kallpa."""
    txt = _extract_text(source)
    if not txt.strip():
        raise ValueError("El PDF no contiene texto extraíble.")

    def search(pattern: str, flags: int = 0) -> re.Match[str]:
        m = re.search(pattern, txt, flags)
        if not m:
            raise ValueError(f"No se encontró el patrón esperado en el recibo: {pattern}")
        return m

    def opt(pattern: str, default: str = "") -> str:
        m = re.search(pattern, txt)
        return m.group(1).strip() if m else default

    mes_raw = search(r"Mes:\s*([A-Za-zÁÉÍÓÚáéíóúñÑ]+\s+\d{4})").group(1).strip()
    mes_word, year_str = mes_raw.split()[:2]
    mm, mes_short = MONTH_MAP.get(mes_word.lower(), ("00", mes_word[:3]))
    ym = f"{year_str}-{mm}"
    label = f"{mes_short} {year_str}"

    cliente = opt(r"Cliente:\s*(.+)")
    sede_label = opt(r"Facturación al Cliente:\s*(.+)")
    suministro = opt(r"Punto de Suministro:\s*(\d+)")
    pot_cont_hp = _to_float(opt(r"Potencia Contratada en HP:\s*([\d,\.]+)", "686"))
    pot_cont_hfp = _to_float(opt(r"Potencia Contratada en HFP:\s*([\d,\.]+)", "686"))

    dm_hp_m = search(r"Demanda Máxima en HP \(kW\):\s*([\d,\.]+)\s+([\d/]+\s+[\d:]+)")
    dm_hfp_m = search(r"Demanda Máxima en HFP \(kW\):\s*([\d,\.]+)\s+([\d/]+\s+[\d:]+)")
    dm_coinc_m = search(r"Demanda Mensual Coincidente \(kW\):\s*([\d,\.]+)\s+([\d/]+\s+[\d:]+)")

    energia_brg_mwh = _to_float(search(r"Energía Activa - BRG \(MWh\):\s*([\d,\.]+)").group(1))
    factor_carga = _to_float(search(r"Factor de carga del mes:\s*([\d\.]+)").group(1))

    hp_m = search(r"Horas Punta \(HP\)\s+([\d,\.]+)\s+MWh\s+([\d,\.]+)\s+US\$/MWh\s+([\d,\.]+)")
    hfp_m = search(r"Horas Fuera de Punta \(HFP\)\s+([\d,\.]+)\s+MWh\s+([\d,\.]+)\s+US\$/MWh\s+([\d,\.]+)")
    sub_e_m = search(r"Sub Total Energía\s+([\d,\.]+)\s+MWh\s+([\d,\.]+)\s+US\$/MWh\s+([\d,\.]+)")
    pot_m = search(r"Potencia HP\s+([\d,\.]+)\s+kW\s+([\d,\.]+)\s+US\$/kW\s+([\d,\.]+)")

    subtotal_usd = _to_float(search(r"Sub Total US\$\s*([\d,\.]+)").group(1))
    igv_usd = _to_float(search(r"IGV \(18%\)\s*US\$\s*([\d,\.]+)").group(1))
    total_usd = _to_float(search(r"Total a pagar US\$\s*([\d,\.]+)").group(1))

    peaje_p_m = search(r"Peaje Principal\s+([\d,\.]+)\s+kW\s+([\d,\.]+)\s+S/\./kW\s+([\d,\.]+)")
    medidor_kwh = _to_float(search(r"Peaje Secundario \(AD15-MT\)\s+([\d,\.]+)\s+kWh").group(1))
    ad15_pu_ctm = _to_float(search(r"Peaje Secundario \(AD15-MT\)\s+[\d,\.]+\s+kWh\s+([\d,\.]+)\s+ctm").group(1))
    ad6_pu_ctm = _to_float(search(r"Peaje Secundario \(AD6-MT\)\s+[\d,\.]+\s+kWh\s+([\d,\.]+)\s+ctm").group(1))

    vad_hp_m = search(r"VAD - Horas Punta\s+([\d,\.]+)\s+kW\s+([\d,\.]+)\s+S/\./kW\s+([\d,\.]+)")
    vad_hfp_m = search(r"VAD - Horas Fuera de Punta\s+([\d,\.]+)\s+kW\s+([\d,\.]+)\s+S/\./kW\s+([\d,\.]+)")
    reac_m = search(
        r"Exceso de Energía Reactiva Inductiva\s+([\d,\.]+)\s+kVArh\s+([\d,\.]+)\s+ctm\.\s*S/\./kVarh\s+([\d,\.]+)"
    )

    subtotal_peajes_pen = _to_float(search(r"Sub Total Peajes\s+S/\.\s*([\d,\.]+)").group(1))
    total_peajes_pen = _to_float(
        search(r"Sub Total Peajes[\s\S]*?\n[ \t]*Total[ \t]+S/\.[ \t]*([\d,\.]+)").group(1)
    )
    fose_total_pen = _to_float(
        search(r"FOSE[\s\S]*?Total\s+S/\.\s*([\d,\.]+)").group(1)
    )
    ler_total_pen = _to_float(search(r"LER\s+[\d,\.]+\s+[\d,\.]+\s+([\d,\.]+)").group(1))
    fise_m = search(r"FISE\s+[\d,\.]+\s+([\d,\.]+)\s+([\d,\.]+)")
    fise_pu_ctm = _to_float(fise_m.group(1))
    fise_total_pen = _to_float(fise_m.group(2))
    total_pen = _to_float(search(r"Total a pagar S/\s*([\d,\.]+)").group(1))

    hp_mwh = _to_float(hp_m.group(1))
    hfp_mwh = _to_float(hfp_m.group(1))
    hp_usd = _to_float(hp_m.group(3))
    hfp_usd = _to_float(hfp_m.group(3))
    pu_tabla_usd_mwh = _to_float(sub_e_m.group(2))

    # Desde julio 2026 Kallpa factura costo marginal diferenciado HP/HFP aunque imprima un promedio en la tabla
    pu_efectivo_hp_usd_mwh = round(hp_usd / hp_mwh, 4) if hp_mwh else pu_tabla_usd_mwh
    pu_efectivo_hfp_usd_mwh = round(hfp_usd / hfp_mwh, 4) if hfp_mwh else pu_tabla_usd_mwh
    pu_efectivo_avg_usd_mwh = (
        round(_to_float(sub_e_m.group(3)) / energia_brg_mwh, 4)
        if energia_brg_mwh
        else pu_tabla_usd_mwh
    )

    reac_kvarh = _to_float(reac_m.group(1))
    reac_pu_ctm = _to_float(reac_m.group(2))
    reac_pen_sin_igv = _to_float(reac_m.group(3))
    reac_pen_con_igv = round(reac_pen_sin_igv * 1.18, 2)

    pot_pu_usd_kw = _to_float(pot_m.group(2))
    peaje_principal_pu_pen_kw = _to_float(peaje_p_m.group(2))
    vad_hp_pu_pen_kw = _to_float(vad_hp_m.group(2))

    # Costo variable por kWh fuera de punta (energía BRG*1.0151 + peajes secundarios + FISE + LER/MWh + IGV)
    brg_factor = round((energia_brg_mwh * 1000.0) / medidor_kwh, 5) if medidor_kwh else 1.0151
    peajes_var_pen_kwh = (ad15_pu_ctm + ad6_pu_ctm) / 100.0
    fise_pen_kwh = (fise_pu_ctm / 100.0) * brg_factor
    ler_pen_kwh = 0.011 * brg_factor

    return {
        "ym": ym,
        "mes": mes_raw,
        "label": label,
        "filename": filename or (Path(source).name if isinstance(source, (str, Path)) else "recibo.pdf"),
        "cliente": cliente,
        "sede": sede_label,
        "suministro": suministro,
        "potencia_contratada_kw": pot_cont_hp,
        "potencia_contratada_hfp_kw": pot_cont_hfp,
        "demanda_max_hp_kw": _to_float(dm_hp_m.group(1)),
        "demanda_max_hp_ts": dm_hp_m.group(2).strip(),
        "demanda_max_hfp_kw": _to_float(dm_hfp_m.group(1)),
        "demanda_max_hfp_ts": dm_hfp_m.group(2).strip(),
        "demanda_coincidente_kw": _to_float(dm_coinc_m.group(1)),
        "demanda_coincidente_ts": dm_coinc_m.group(2).strip(),
        "energia_brg_mwh": energia_brg_mwh,
        "medidor_kwh": medidor_kwh,
        "brg_factor": brg_factor,
        "factor_carga": factor_carga,
        "hp_mwh": hp_mwh,
        "hfp_mwh": hfp_mwh,
        "pu_tabla_usd_mwh": pu_tabla_usd_mwh,
        "pu_efectivo_hp_usd_mwh": pu_efectivo_hp_usd_mwh,
        "pu_efectivo_hfp_usd_mwh": pu_efectivo_hfp_usd_mwh,
        "pu_efectivo_avg_usd_mwh": pu_efectivo_avg_usd_mwh,
        "hp_usd": hp_usd,
        "hfp_usd": hfp_usd,
        "subtotal_energia_usd": _to_float(sub_e_m.group(3)),
        "potencia_hp_kw": _to_float(pot_m.group(1)),
        "potencia_pu_usd_kw": pot_pu_usd_kw,
        "potencia_usd": _to_float(pot_m.group(3)),
        "subtotal_usd": subtotal_usd,
        "igv_usd": igv_usd,
        "total_usd": total_usd,
        "peaje_principal_kw": _to_float(peaje_p_m.group(1)),
        "peaje_principal_pu_pen_kw": peaje_principal_pu_pen_kw,
        "peaje_principal_pen": _to_float(peaje_p_m.group(3)),
        "ad15_pu_ctm_kwh": ad15_pu_ctm,
        "ad6_pu_ctm_kwh": ad6_pu_ctm,
        "vad_hp_kw": _to_float(vad_hp_m.group(1)),
        "vad_hp_pu_pen_kw": vad_hp_pu_pen_kw,
        "vad_hp_pen": _to_float(vad_hp_m.group(3)),
        "vad_hfp_kw": _to_float(vad_hfp_m.group(1)),
        "vad_hfp_pu_pen_kw": _to_float(vad_hfp_m.group(2)),
        "vad_hfp_pen": _to_float(vad_hfp_m.group(3)),
        "reactiva_kvarh": reac_kvarh,
        "reactiva_pu_ctm": reac_pu_ctm,
        "reactiva_pen_sin_igv": reac_pen_sin_igv,
        "reactiva_pen_con_igv": reac_pen_con_igv,
        "subtotal_peajes_pen": subtotal_peajes_pen,
        "total_peajes_pen": total_peajes_pen,
        "fose_total_pen": fose_total_pen,
        "ler_total_pen": ler_total_pen,
        "fise_pu_ctm_kwh": fise_pu_ctm,
        "fise_total_pen": fise_total_pen,
        "total_pen": total_pen,
        "peajes_var_pen_kwh": round(peajes_var_pen_kwh, 5),
        "fise_ler_pen_kwh": round(fise_pen_kwh + ler_pen_kwh, 5),
    }


def marginal_kw_hp_pen(inv: dict[str, Any], tc: float, include_vad: bool = False) -> float:
    """Costo marginal mensual por kW de demanda coincidente en Hora Punta (S/ con IGV)."""
    base = inv["potencia_pu_usd_kw"] * tc + inv["peaje_principal_pu_pen_kw"]
    if include_vad:
        base += inv["vad_hp_pu_pen_kw"]
    return round(base * 1.18, 2)


def marginal_kwh_hfp_pen(inv: dict[str, Any], tc: float) -> float:
    """Costo marginal por kWh en Fuera de Punta / madrugada (S/ con IGV)."""
    energia_pen = (inv["pu_efectivo_hfp_usd_mwh"] / 1000.0) * tc * inv["brg_factor"]
    cargos_con_igv = (energia_pen + inv["peajes_var_pen_kwh"]) * 1.18
    return round(cargos_con_igv + inv["fise_ler_pen_kwh"], 4)


def marginal_kwh_hp_pen(inv: dict[str, Any], tc: float) -> float:
    """Costo marginal por kWh en Hora Punta (S/ con IGV)."""
    energia_pen = (inv["pu_efectivo_hp_usd_mwh"] / 1000.0) * tc * inv["brg_factor"]
    cargos_con_igv = (energia_pen + inv["peajes_var_pen_kwh"]) * 1.18
    return round(cargos_con_igv + inv["fise_ler_pen_kwh"], 4)
