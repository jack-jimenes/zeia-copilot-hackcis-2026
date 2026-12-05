"""Lectura de recibos y persistencia por sede sin enviar documentos a servicios externos."""

from __future__ import annotations

import io
import math
import re
import subprocess
import sys
from pathlib import Path
from threading import RLock
from uuid import uuid4

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException
from PIL import Image, ImageOps
from postgrest.exceptions import APIError

from app.core.config import ROOT_DIR
from app.services.storage import InvoiceExists, SiteNotFound, storage

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
from pipelines.parse_kallpa_pdf import MONTH_MAP, PARSER_VERSION, parse_kallpa_pdf

DOCUMENT_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
_IMAGE_FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
_NUMBER = r"([0-9]+(?:[.,][0-9]+)*)"
_CURRENCY = r"(US\$|USD|S\s*/\.?|PEN)"
PDFIUM_LOCK = RLock()
# Campos de texto del recibo Kallpa que el análisis usa además de los montos.
_KALLPA_TEXT = ("ym", "label", "suministro", "brg", "demanda_max_hp_ts", "demanda_max_hfp_ts", "demanda_coincidente_ts")


class InvalidDocument(ValueError):
    pass


def validate_document(filename: str, content: bytes) -> tuple[str, str]:
    ext = Path(filename).suffix.lower()
    mime = DOCUMENT_TYPES.get(ext)
    if mime == "application/pdf" and content.startswith(b"%PDF-"):
        return ext, mime
    if mime in _IMAGE_FORMATS:
        try:
            with Image.open(io.BytesIO(content)) as image:
                if image.format == _IMAGE_FORMATS[mime] and image.width * image.height <= 24_000_000:
                    image.verify()
                    return ext, mime
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
    raise InvalidDocument("El archivo debe ser un PDF, PNG, JPG o WEBP válido.")


def _number(raw: str) -> float:
    if "." in raw and "," in raw:
        decimal = "." if raw.rfind(".") > raw.rfind(",") else ","
        raw = raw.replace("," if decimal == "." else ".", "").replace(decimal, ".")
    elif "," in raw:
        # «1,250» son miles; «0,125» es decimal (un entero 0 no lleva separador de miles).
        thousands = len(raw.rsplit(",", 1)[1]) == 3 and raw.split(",", 1)[0].lstrip("0") != ""
        raw = raw.replace(",", "" if thousands else ".")
    elif raw.count(".") > 1:
        # «12.500.000» solo puede ser separador de miles; un único punto se lee como decimal.
        raw = raw.replace(".", "")
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError("El recibo contiene un importe inválido.")
    return value


def _ocr(image: Image.Image) -> str:
    image = ImageOps.exif_transpose(image)
    image.thumbnail((2400, 2400))
    stream = io.BytesIO()
    image.convert("L").save(stream, format="PNG")
    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "spa", "--psm", "6"],
            input=stream.getvalue(), capture_output=True, timeout=20, check=True,
        )
    except (FileNotFoundError, subprocess.SubprocessError) as exc:
        raise ValueError("No se pudo leer el recibo escaneado. Intenta con un PDF que contenga texto.") from exc
    return result.stdout.decode("utf-8", errors="replace")


def _extract_generic(text: str) -> dict:
    total = re.search(
        rf"(?:total\s+a\s+pagar|importe\s+total|total\s+facturado|total\s+del\s+mes)\s*[:\-]?\s*{_CURRENCY}?\s*{_NUMBER}",
        text, re.IGNORECASE,
    )
    if total is None or _number(total[2]) <= 0:
        raise ValueError("No se pudo identificar el total a pagar en el recibo.")

    month = re.search(
        r"(?:mes|per[ií]odo|facturaci[oó]n)\s*:?\s*([A-Za-z]+)(?:\s+de)?\s+(20\d{2})",
        text, re.IGNORECASE,
    )
    numeric_month = re.search(r"(?:mes|per[ií]odo)\s*:?\s*(0?[1-9]|1[0-2])[/\-](20\d{2})\b", text, re.IGNORECASE)
    if month and month[1].lower() in MONTH_MAP:
        mm, short = MONTH_MAP[month[1].lower()]
        ym, label = f"{month[2]}-{mm}", f"{short} {month[2]}"
    elif numeric_month:
        mm = int(numeric_month[1])
        ym, label = f"{numeric_month[2]}-{mm:02d}", f"{mm:02d}/{numeric_month[2]}"
    else:
        # Sin período impreso no se asume el mes actual: el recibo quedaría en un mes que no le corresponde.
        raise ValueError("No se pudo identificar el mes facturado en el recibo.")

    # Solo la energía rotulada como consumo: otros números con kWh (lecturas, tarifas) no son el consumo del mes.
    energy = re.search(
        rf"(?:consumo|energ[ií]a\s+(?:activa|consumida|facturada))[^\n\d]{{0,30}}{_NUMBER}\s*(MWh|kWh)\b",
        text, re.IGNORECASE,
    )
    reactive = re.search(rf"(?:cargo\s+(?:por\s+)?|energ[ií]a\s+)?reactiva\s*:\s*{_CURRENCY}\s*{_NUMBER}", text, re.IGNORECASE)
    total_usd = _number(total[2]) if (total[1] or "").upper() in {"US$", "USD"} else 0.0
    total_pen = 0.0 if total_usd else _number(total[2])
    energy_kwh = _number(energy[1]) * (1000 if energy[2].lower() == "mwh" else 1) if energy else 0
    payload = {"ym": ym, "label": label, "total_pen": total_pen, "total_usd": total_usd, "medidor_kwh": energy_kwh,
               "parser_version": PARSER_VERSION, "format": "generico"}
    if reactive:
        key = "reactive_usd" if reactive[1].upper() in {"US$", "USD"} else "reactiva_pen_con_igv"
        payload[key] = _number(reactive[2])
    return payload


def parse_invoice(content: bytes, filename: str, *, kallpa_only: bool = False) -> tuple[dict, str, str]:
    ext, mime = validate_document(filename, content)
    if kallpa_only and ext != ".pdf":
        raise InvalidDocument("Selecciona un recibo de Kallpa en PDF.")
    if ext != ".pdf":
        with Image.open(io.BytesIO(content)) as image:
            return _extract_generic(_ocr(image)), ext, mime
    try:
        parsed = parse_kallpa_pdf(content)
    except (ValueError, AttributeError, IndexError, PdfminerException):
        parsed = None
    if parsed and re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", parsed["ym"]):
        # Conserva los campos de análisis. El PDF original queda como un archivo privado.
        metrics = {key: value for key, value in parsed.items()
                   if isinstance(value, (int, float)) and not isinstance(value, bool)}
        if not all(math.isfinite(value) for value in metrics.values()):
            raise ValueError("El recibo contiene un importe inválido.")
        if kallpa_only and not parsed.get("suministro"):
            raise InvalidDocument("No se pudo leer el punto de suministro del recibo Kallpa.")
        texts = {key: parsed[key] for key in _KALLPA_TEXT if parsed.get(key)}
        return {**metrics, **texts, "suministro": parsed.get("suministro", ""), "format": "kallpa",
                "validation": parsed["validation"]}, ext, mime
    if kallpa_only:
        raise InvalidDocument("No se pudo leer el formato del recibo Kallpa.")
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            pages = pdf.pages[:4]
            text = "\n".join(page.extract_text() or "" for page in pages)
            try:
                return _extract_generic(text), ext, mime
            except ValueError:
                if text.strip():
                    raise
            recognized = []
            for page in pages:
                with PDFIUM_LOCK:
                    image = page.to_image(resolution=130).original
                recognized.append(_ocr(image))
            text = "\n".join(recognized)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("No se pudo leer el PDF. Comprueba que el archivo sea válido.") from exc
    return _extract_generic(text), ext, mime


def refresh_invoices(rows: list[dict]) -> list[dict]:
    """Relee desde su PDF original los recibos guardados con un lector anterior, sin cambiar el archivo."""
    refreshed = []
    for row in rows:
        payload = row["payload"]
        if payload.get("parser_version") == PARSER_VERSION or not row.get("asset_key"):
            refreshed.append(row)
            continue
        content = storage.get_asset(row["asset_key"])
        try:
            parsed = parse_invoice(content, Path(row["asset_key"]).name)[0] if content else None
        except ValueError:
            parsed = None
        if parsed is None or parsed["ym"] != row["ym"]:
            # Si el PDF ya no se lee igual, se conserva lo guardado.
            refreshed.append(row)
            continue
        updated = {**row, "payload": parsed}
        try:
            storage.put_invoice(updated, replace=True)
        except (SiteNotFound, APIError, OSError):
            pass
        refreshed.append(updated)
    return refreshed


def invoice_record(owner: str, site_id: str, payload: dict, ext: str) -> dict:
    return {
        "owner_id": owner, "site_id": site_id, "ym": payload["ym"], "payload": payload,
        "asset_key": f"{owner}/{site_id}/bill-{uuid4().hex}{ext}",
    }


def ingest_invoice_pdf(owner: str, site_id: str, file_bytes: bytes, filename: str, tc: float) -> dict:
    from app.services.analytics import get_dashboard_payload

    storage.get_site(owner, site_id)
    payload, ext, mime = parse_invoice(file_bytes, filename)
    save_invoice(owner, site_id, payload, ext, mime, file_bytes)
    dashboard = get_dashboard_payload(tc=tc, month=payload["ym"], site_id=site_id, owner_id=owner)
    total = dashboard["current_kpis"]["total_bill_pen"]
    insight = f"Recibo de {payload['label']} procesado. El total registrado es S/ {total:,.2f}."
    return {
        "ingested_invoice": {key: payload[key] for key in ("ym", "label", "total_usd", "total_pen")},
        "pipeline_steps": [
            {"stage": stage, "status": "done", "detail": detail}
            for stage, detail in (
                ("Lectura de recibo", "Período e importe registrados."),
                ("Cruce por zonas", "Distribución de referencia por área actualizada."),
                ("Cálculo de ahorro", "Oportunidades del período recalculadas."),
                ("Diagnóstico listo", insight),
            )
        ],
        "agent_insight": insight, "dashboard": dashboard,
    }


def save_invoice(owner: str, site_id: str, payload: dict, ext: str, mime: str, file_bytes: bytes,
                 *, replace: bool = True) -> None:
    invoice = invoice_record(owner, site_id, payload, ext)
    key = invoice["asset_key"]
    storage.put_asset(key, file_bytes, mime)
    try:
        old_key = storage.put_invoice(invoice, replace=replace)
    except (InvoiceExists, SiteNotFound, APIError, OSError):
        storage.discard_replaced_asset(key)
        raise
    if old_key:
        storage.discard_replaced_asset(old_key)


def import_kallpa(owner: str, filename: str, content: bytes, sites: dict[str, str],
                  supplies: dict[str, set[str]], selected_site: str | None) -> dict:
    result = {"filename": filename}
    try:
        payload, ext, mime = parse_invoice(content, filename, kallpa_only=True)
    except ValueError as exc:
        return {**result, "status": "invalid", "message": str(exc)}
    supply = payload["suministro"]
    result.update(month=payload["ym"], supply=supply)
    matches = [site for site, known in supplies.items() if site in sites and supply in known]
    if len(matches) == 1:
        site = matches[0]
    elif not matches and selected_site and not supplies.get(selected_site):
        site = selected_site
    else:
        return {**result, "status": "review", "message": "Verifica el punto de suministro y la sede."}
    result.update(site_id=site, site_name=sites[site])
    try:
        save_invoice(owner, site, payload, ext, mime, content, replace=False)
    except InvoiceExists:
        return {**result, "status": "duplicate", "message": "Ya existe un recibo de esa sede y mes."}
    supplies.setdefault(site, set()).add(supply)
    return {**result, "status": "saved", "message": "Recibo guardado."}
