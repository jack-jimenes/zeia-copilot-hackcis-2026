"""Gestión de sedes incorporadas dinámicamente (cualquier recibo PDF/imagen + plano opcional)
y persistencia de medidas aprobadas desde la web.
"""

from __future__ import annotations

import io
import json
import math
import re
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import pdfplumber
from PIL import Image

from app.core.config import settings

if str(settings.root_dir) not in sys.path:
    sys.path.insert(0, str(settings.root_dir))

from pipelines.parse_kallpa_pdf import parse_kallpa_pdf  # noqa: E402

_STATE_LOCK = threading.Lock()
CUSTOM_SITES_PATH = settings.data_gold / "custom_sites.json"
APPROVED_ACTIONS_PATH = settings.data_gold / "approved_actions.json"
SITE_PLANS_DIR = settings.data_gold / "site_plans"

ARCHETYPE_BENCHMARKS = {
    "grande": {"label": "Formato Grande", "multiplier": 1.24},
    "mediano": {"label": "Formato Estándar", "multiplier": 1.00},
    "compacto": {"label": "Formato Compacto", "multiplier": 0.76},
}

ALLOWED_BILL_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
IMAGE_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
MONTHS = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
RECEIPT_STATUS = "RECIBO EXTRAÍDO · AHORRO ESTIMADO"


def _billing_period(label: str) -> str | None:
    match = re.fullmatch(r"([a-z]+)\.?\s+(20\d{2})", label.strip().lower())
    if not match:
        return None
    name, year = match.groups()
    if name in ("set", "setiembre"):
        name = "sep"
    for idx, month in enumerate(MONTHS, 1):
        if name in (month, month[:3]):
            return f"{year}-{idx:02d}"
    return None


def _validate_document(content: bytes, extension: str) -> None:
    if extension == ".pdf" and content.startswith(b"%PDF-"):
        return
    if extension in IMAGE_FORMATS:
        try:
            with Image.open(io.BytesIO(content), formats=[IMAGE_FORMATS[extension]]) as image:
                if image.width * image.height <= 20_000_000:
                    image.load()
                    return
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
    raise ValueError("El contenido no coincide con el formato del archivo o excede las dimensiones permitidas.")


def _slugify(value: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", value.lower().strip()).strip("-")
    return clean[:32] or "nueva-sede"


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_custom_sites() -> list[dict[str, Any]]:
    with _STATE_LOCK:
        rows = _read_json(CUSTOM_SITES_PATH, [])
        return [{**row, "source_badge": RECEIPT_STATUS} for row in rows] if isinstance(rows, list) else []


def get_custom_site(site_id: str) -> dict[str, Any] | None:
    for site in load_custom_sites():
        if site.get("site_id") == site_id:
            return site
    return None


def get_custom_plan_path(site_id: str) -> Path | None:
    site = get_custom_site(site_id)
    if not site:
        return None
    rel_name = site.get("plan_filename_saved")
    if not rel_name:
        return None
    candidate = (SITE_PLANS_DIR / rel_name).resolve()
    if SITE_PLANS_DIR.resolve() not in candidate.parents:
        return None
    return candidate if candidate.exists() else None


def load_approved_actions() -> dict[str, dict[str, bool]]:
    with _STATE_LOCK:
        data = _read_json(APPROVED_ACTIONS_PATH, {})
        return data if isinstance(data, dict) else {}


def toggle_approved_action(site_id: str, action_id: str, approved: bool) -> dict[str, Any]:
    with _STATE_LOCK:
        data = _read_json(APPROVED_ACTIONS_PATH, {})
        if not isinstance(data, dict):
            data = {}
        site_map = data.get(site_id)
        if not isinstance(site_map, dict):
            site_map = {}
        site_map[action_id] = bool(approved)
        data[site_id] = site_map
        _write_json(APPROVED_ACTIONS_PATH, data)
        return {
            "ok": True,
            "site_id": site_id,
            "action_id": action_id,
            "approved": bool(approved),
            "site_actions": site_map,
        }


def reset_custom_state() -> None:
    with _STATE_LOCK:
        if CUSTOM_SITES_PATH.exists():
            CUSTOM_SITES_PATH.unlink()
        if APPROVED_ACTIONS_PATH.exists():
            APPROVED_ACTIONS_PATH.unlink()
        if SITE_PLANS_DIR.exists():
            for f in SITE_PLANS_DIR.iterdir():
                if f.is_file():
                    f.unlink()


def _parse_number(raw: str) -> float:
    cleaned = raw.replace(" ", "").strip()
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts[-1]) == 2:
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    return float(cleaned)


def _extract_generic_bill_from_text(txt: str, tc: float) -> dict[str, Any] | None:
    if not txt or len(txt.strip()) < 20:
        return None

    pen_match = re.search(
        r"(?:total\s+a\s+pagar|importe\s+total|total\s+mes|total\s+facturado|total\s+recibo)\s*[:\-]?\s*(?:S\/\.?|PEN)\s*([\d,\.]+)",
        txt,
        re.IGNORECASE,
    )
    usd_match = re.search(
        r"(?:total\s+a\s+pagar|importe\s+total|sub\s*total)\s*[:\-]?\s*(?:US\$|USD|\$)\s*([\d,\.]+)",
        txt,
        re.IGNORECASE,
    )

    total_pen = 0.0
    total_usd = 0.0
    if pen_match:
        total_pen = _parse_number(pen_match.group(1))
        total_usd = round(total_pen / tc, 2)
    elif usd_match:
        total_usd = _parse_number(usd_match.group(1))
        total_pen = round(total_usd * tc, 2)

    if total_pen <= 0:
        return None

    kwh_match = re.search(
        r"(?:consumo\s+total|energ[íi]a\s+activa|total\s+energ[íi]a|consumo)\s*[:\-]?\s*([\d,\.]+)\s*(kWh|MWh)",
        txt,
        re.IGNORECASE,
    ) or re.search(r"([\d,\.]+)\s*(kWh|MWh)", txt, re.IGNORECASE)
    energy_kwh = 0.0
    if kwh_match:
        val = _parse_number(kwh_match.group(1))
        unit = kwh_match.group(2).lower()
        energy_kwh = val * 1000.0 if unit == "mwh" else val
    if energy_kwh <= 0:
        energy_kwh = round(total_pen / 0.52, 1)

    react_match = re.search(
        r"(?:energ[íi]a\s+reactiva|cargo\s+reactiva|reactiva)\s*[:\-]?\s*(?:S\/\.?|US\$)?\s*([\d,\.]+)",
        txt,
        re.IGNORECASE,
    )
    reactive_pen = _parse_number(react_match.group(1)) if react_match else round(total_pen * 0.018, 2)
    if react_match and "us$" in react_match.group(0).lower():
        reactive_pen = round(reactive_pen * tc, 2)

    month_match = re.search(
        r"(?:mes|per[ií]odo|facturaci[óo]n)\s*[:\-]?\s*([A-Za-z]+\.?\s+20\d{2})",
        txt,
        re.IGNORECASE,
    )
    month_label = month_match.group(1).strip() if month_match else ""
    period = _billing_period(month_label)
    if not period:
        return None

    supplier_match = re.search(
        r"(Kallpa|Luz del Sur|Enel|Pluz|Engie|Electroper[uú]|Celepsa|Statkraft)",
        txt,
        re.IGNORECASE,
    )
    supplier = supplier_match.group(1) if supplier_match else "Suministrador externo"

    return {
        "month_label": month_label,
        "year_month": period,
        "total_pen": round(total_pen, 2),
        "total_usd": round(total_usd, 2),
        "energy_kwh": round(energy_kwh, 1),
        "reactive_pen": round(min(reactive_pen, total_pen * 0.12), 2),
        "supplier": supplier,
    }


def _extract_bill_with_gemini(bill_bytes: bytes, mime_type: str, tc: float) -> dict[str, Any] | None:
    if not settings.GEMINI_API_KEY:
        return None
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=settings.GEMINI_API_KEY)
        prompt = (
            "Extrae los datos principales de este recibo eléctrico en JSON puro (sin markdown):\n"
            '{"month_label": "mes en español AAAA", "total_pen": 0.0, "total_usd": 0.0, '
            '"energy_kwh": 0.0, "reactive_pen": 0.0, "supplier": "Proveedor"}\n'
            f"Si el monto está solo en USD, convierte con tipo de cambio {tc:.2f}. "
            "Si algún dato menor falta, estima 0.0 sin inventar el total a pagar."
        )
        resp = client.models.generate_content(
            model=settings.GEMINI_MODEL,
            contents=[
                types.Part.from_bytes(data=bill_bytes, mime_type=mime_type),
                prompt,
            ],
        )
        raw_text = (resp.text or "").strip()
        json_match = re.search(r"\{.*\}", raw_text, re.DOTALL)
        if not json_match:
            return None
        parsed = json.loads(json_match.group(0))
        total_pen = float(parsed.get("total_pen") or 0)
        total_usd = float(parsed.get("total_usd") or 0)
        if total_pen <= 0 and total_usd > 0:
            total_pen = round(total_usd * tc, 2)
        if total_usd <= 0 and total_pen > 0:
            total_usd = round(total_pen / tc, 2)
        label = str(parsed.get("month_label") or "")
        period = _billing_period(label)
        if total_pen <= 0 or not period:
            return None
        energy_kwh = float(parsed.get("energy_kwh") or 0) or round(total_pen / 0.52, 1)
        return {
            "month_label": label,
            "year_month": period,
            "total_pen": round(total_pen, 2),
            "total_usd": round(total_usd, 2),
            "energy_kwh": round(energy_kwh, 1),
            "reactive_pen": round(float(parsed["reactive_pen"]) if parsed.get("reactive_pen") is not None else total_pen * 0.015, 2),
            "supplier": str(parsed.get("supplier") or "Recibo validado"),
        }
    except Exception:
        return None


def onboard_new_site(
    site_name: str,
    archetype: str,
    bill_bytes: bytes,
    bill_filename: str,
    bill_content_type: str,
    plan_bytes: bytes | None = None,
    plan_filename: str | None = None,
    tc: float = 3.75,
) -> dict[str, Any]:
    clean_name = site_name.strip()
    if len(clean_name) < 2:
        raise ValueError("Ingresa un nombre válido para la sede.")

    bill_ext = Path(bill_filename or "").suffix.lower()
    if bill_ext not in ALLOWED_BILL_EXTS:
        raise ValueError("El recibo debe ser un archivo PDF o imagen (PNG, JPG, WEBP).")
    _validate_document(bill_bytes, bill_ext)
    plan_ext = Path(plan_filename or "").suffix.lower()
    if plan_filename:
        _validate_document(plan_bytes or b"", plan_ext)

    arch_key = archetype.lower().strip()
    if arch_key not in ARCHETYPE_BENCHMARKS:
        arch_key = "mediano"

    extracted: dict[str, Any] | None = None

    if bill_ext == ".pdf":
        if not bill_bytes.startswith(b"%PDF-"):
            raise ValueError("El archivo PDF seleccionado no tiene un formato válido.")
        try:
            k_data = parse_kallpa_pdf(bill_bytes, filename=bill_filename)
            total_pen = round(float(k_data["total_usd"]) * tc + float(k_data["total_pen"]), 2)
            extracted = {
                "month_label": k_data["label"],
                "year_month": k_data["ym"],
                "total_pen": total_pen,
                "total_usd": round(float(k_data["total_usd"]), 2),
                "energy_kwh": round(float(k_data["medidor_kwh"]), 1),
                "reactive_pen": round(float(k_data["reactiva_pen_con_igv"]), 2),
                "supplier": "Kallpa Generación",
            }
        except Exception:
            try:
                with pdfplumber.open(io.BytesIO(bill_bytes)) as pdf:
                    raw_txt = "\n".join((p.extract_text() or "") for p in pdf.pages)
                extracted = _extract_generic_bill_from_text(raw_txt, tc=tc)
            except Exception:
                extracted = None
            if not extracted:
                extracted = _extract_bill_with_gemini(bill_bytes, "application/pdf", tc=tc)
    else:
        if not settings.GEMINI_API_KEY:
            raise ValueError("La lectura de imágenes requiere habilitar Gemini. Puedes cargar un PDF con texto seleccionable.")
        mime = f"image/{IMAGE_FORMATS[bill_ext].lower()}"
        extracted = _extract_bill_with_gemini(bill_bytes, mime, tc=tc)

    if not extracted or extracted["total_pen"] <= 0 or any(
        not math.isfinite(extracted[key]) or extracted[key] < 0
        for key in ("total_pen", "total_usd", "energy_kwh", "reactive_pen")
    ):
        raise ValueError(
            "No pudimos verificar el importe o período de facturación. Comprueba que ambos sean legibles."
        )

    has_plan = bool(plan_bytes and plan_filename)

    total_pen = extracted["total_pen"]
    # Escala proporcional frente a Salaverry base (~S/ 75,000)
    ratio = max(0.35, min(2.5, total_pen / 75320.0))
    reactive_pen = extracted["reactive_pen"]
    monthly_savings_pen = round(total_pen * 0.145 + reactive_pen * 0.65, 2)
    status_badge = RECEIPT_STATUS

    record: dict[str, Any] = {
        "name": f"Tienda {clean_name}" if not clean_name.lower().startswith("tienda") else clean_name,
        "district": clean_name,
        "archetype": arch_key,
        "archetype_label": ARCHETYPE_BENCHMARKS[arch_key]["label"],
        "status": "real",
        "source_badge": status_badge,
        "has_plan": has_plan,
        "supplier": extracted["supplier"],
        "month_label": extracted["month_label"],
        "year_month": extracted["year_month"],
        "total_pen": total_pen,
        "total_usd": extracted["total_usd"],
        "energy_kwh": extracted["energy_kwh"],
        "reactive_pen": reactive_pen,
        "scale_vs_salaverry": round(ratio, 3),
        "monthly_savings_pen": monthly_savings_pen,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }

    with _STATE_LOCK:
        rows = _read_json(CUSTOM_SITES_PATH, [])
        if not isinstance(rows, list):
            rows = []
        base_id = f"custom-{_slugify(clean_name)}"
        site_id = base_id
        suffix = 2
        existing_ids = {row["site_id"] for row in rows}
        while site_id in existing_ids:
            site_id = f"{base_id}-{suffix}"
            suffix += 1
        record["site_id"] = site_id
        plan_path = SITE_PLANS_DIR / f"{site_id}{plan_ext}" if has_plan else None
        record["plan_filename_saved"] = plan_path.name if plan_path else None
        rows.append(record)
        try:
            if plan_path and plan_bytes:
                plan_path.parent.mkdir(parents=True, exist_ok=True)
                plan_path.write_bytes(plan_bytes)
            _write_json(CUSTOM_SITES_PATH, rows)
        except OSError:
            if plan_path:
                plan_path.unlink(missing_ok=True)
            raise

    return {
        "ok": True,
        "site": record,
        "message": (
            f"Sede '{record['name']}' activada con recibo de S/ {total_pen:,.2f} "
            f"({'con plano cargado' if has_plan else 'con mapa de zonas estándar'})."
        ),
    }
