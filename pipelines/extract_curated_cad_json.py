"""Extractor offline de DXF a JSON curado para la sede demo y subida opcional vía API.

Uso:
  python pipelines/extract_curated_cad_json.py --dxf "C:\\ruta\\Diagrama unifilar.dxf"
  python pipelines/extract_curated_cad_json.py --dxf "..." --upload-url https://... --site-id <UUID> --demo-auth
  python pipelines/extract_curated_cad_json.py --dxf "..." --upload-url https://... --site-id <UUID> --demo-auth --history-csv output/demo_slices/corte_a_historico.csv
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import httpx

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.plan_extractor import _plain, normalize_code  # noqa: E402
from app.services.unifilar import import_unifilar  # noqa: E402

STANDARD_METERS = (
    ("tgtr1", r"\btg[\s_-]*tr1\b"),
    ("tgtr2", r"\btg[\s_-]*tr2\b"),
    ("tgetr1", r"\btge[\s_-]*tr1\b"),
    ("tda1", r"\btd[\s_-]*a1\b"),
    ("tda2", r"\btd[\s_-]*a2\b"),
    ("tda3", r"\btd[\s_-]*a3\b"),
    ("tdfe", r"\btd[\s_-]*fe\b"),
    ("tfvm", r"\btf[\s_-]*vm\b"),
    ("chiller1", r"\bchiller[\s_-]*1\b"),
    ("chiller2", r"\bchiller[\s_-]*2\b"),
    ("umas1", r"\bumas?[\s_-]*1\b"),
    ("umas2", r"\bumas?[\s_-]*2\b"),
)


def _match_meter(*texts: str | None) -> str | None:
    joined = " ".join(_plain(t) for t in texts if t)
    if not joined:
        return None
    for code, pattern in STANDARD_METERS:
        if re.search(pattern, joined):
            return code
    return None


def enrich_executive(topology: dict) -> dict:
    """Normaliza códigos de medidor conocidos para vincular el plano con telemetría."""
    executive = topology.get("executive", {})
    boards_by_id = {b["id"]: b["codigo"] for b in executive.get("tableros", []) if "id" in b and "codigo" in b}

    for floor in executive.get("pisos", []):
        for area in floor.get("areas", []):
            if not area.get("meter_code"):
                area["meter_code"] = _match_meter(area.get("nombre"), area.get("ambiente"))

    for conn in executive.get("conexiones_identificadas", []):
        if not conn.get("meter_code"):
            board_code = boards_by_id.get(conn.get("tablero_id"))
            dest_code = boards_by_id.get(conn.get("tablero_destino_id"))
            matched = _match_meter(conn.get("codigo"), conn.get("nombre"), dest_code, board_code)
            if matched:
                conn["meter_code"] = matched
            elif dest_code:
                norm = normalize_code(dest_code)
                if norm in {code for code, _ in STANDARD_METERS}:
                    conn["meter_code"] = norm

    return {
        **executive,
        "boards": topology.get("boards", []),
        "outlets": topology.get("outlets", []),
    }


def upload_curated_json(
    api_base: str,
    site_id: str,
    payload: dict,
    *,
    demo_auth: bool = False,
    email: str = "",
    password: str = "",
    history_csv: Path | None = None,
) -> dict:
    base = api_base.rstrip("/")
    with httpx.Client(timeout=90.0) as client:
        if demo_auth:
            login_res = client.post(f"{base}/api/auth/demo")
        else:
            login_res = client.post(f"{base}/api/auth/login", json={"email": email, "password": password})
        login_res.raise_for_status()
        token = login_res.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        put_res = client.put(f"{base}/api/sites/{site_id}/cad/executive", headers=headers, json=payload)
        put_res.raise_for_status()
        result = {"cad": put_res.json()}

        if history_csv is not None:
            with history_csv.open("rb") as fh:
                hist_res = client.post(
                    f"{base}/api/sites/{site_id}/ingest-history",
                    headers=headers,
                    data={"tc": "3.75"},
                    files={"file": (history_csv.name, fh, "text/csv")},
                )
            hist_res.raise_for_status()
            result["history"] = {"ok": hist_res.json().get("ok"), "message": hist_res.json().get("message")}

        return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Extrae un DXF a JSON curado para la vista ejecutiva Zeia.")
    parser.add_argument("--dxf", required=True, help="Ruta al archivo .dxf local.")
    parser.add_argument("--out", default=str(ROOT_DIR / "output" / "curated_salaverry_cad.json"),
                        help="Archivo JSON de salida (por defecto output/curated_salaverry_cad.json).")
    parser.add_argument("--upload-url", default="", help="URL base del backend FastAPI para subir el JSON.")
    parser.add_argument("--site-id", default="", help="UUID de la sede destino en Supabase/local.")
    parser.add_argument("--demo-auth", action="store_true", help="Autenticarse vía POST /api/auth/demo.")
    parser.add_argument("--history-csv", default="", help="Opcional: CSV histórico ligero para subir en el mismo paso.")
    parser.add_argument("--email", default=os.getenv("DEMO_EMAIL", ""), help="Correo de la cuenta destino.")
    parser.add_argument("--password", default=os.getenv("DEMO_PASSWORD", ""), help="Contraseña de la cuenta destino.")
    args = parser.parse_args()

    dxf_path = Path(args.dxf)
    if not dxf_path.is_file():
        print(f"Error: no se encontró el archivo DXF: {dxf_path}", file=sys.stderr)
        return 1

    raw = dxf_path.read_bytes()
    topology, _ = import_unifilar(raw, dxf_path.suffix.lower())
    curated = enrich_executive(topology)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(curated, ensure_ascii=False, indent=2), encoding="utf-8")

    metrics = curated.get("metricas_auditoria", {})
    summary = {
        "out": str(out_path),
        "pisos": len(curated.get("pisos", [])),
        "tableros": len(curated.get("tableros", [])),
        "conexiones_identificadas": len(curated.get("conexiones_identificadas", [])),
        "por_revisar": len(curated.get("por_revisar", [])),
        "metricas_auditoria": metrics,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))

    if args.upload_url:
        if not args.site_id or (not args.demo_auth and not (args.email and args.password)):
            print("Error: --upload-url requiere --site-id y (--demo-auth o --email/--password).", file=sys.stderr)
            return 2
        history_path = Path(args.history_csv) if args.history_csv else None
        if history_path is not None and not history_path.is_file():
            print(f"Error: no se encontró el CSV histórico: {history_path}", file=sys.stderr)
            return 3
        res = upload_curated_json(
            args.upload_url,
            args.site_id,
            curated,
            demo_auth=args.demo_auth,
            email=args.email,
            password=args.password,
            history_csv=history_path,
        )
        print("Upload OK:", json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
