"""Envía un perfil predecible por la API de gateway, sin cargar un CSV."""

from argparse import ArgumentParser
from datetime import datetime, timedelta, timezone
from getpass import getpass
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

LIMA = timezone(timedelta(hours=-5))
PROFILE_KW = (8, 8, 12, 24, 32, 46, 125, 41, 27, 16)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True, help="URL del backend de ZEIA")
    parser.add_argument("--site", required=True, type=UUID)
    parser.add_argument("--device", required=True, action="append", help="Identificador IoT. Repite la opción por medidor.")
    parser.add_argument("--blocks", type=int, default=96)
    parser.add_argument("--seconds", type=float, default=3)
    args = parser.parse_args()
    url = urlsplit(args.api)
    local = url.hostname in {"localhost", "127.0.0.1", "::1"}
    if (url.scheme != "https" and not (local and url.scheme == "http")) or url.username or url.password or url.path not in {"", "/"} or url.query or url.fragment:
        parser.error("Usa la dirección HTTPS del backend o una dirección local.")
    if not 1 <= args.blocks <= 10000 or not 0.1 <= args.seconds <= 300:
        parser.error("Indica entre 1 y 10000 cortes y entre 0.1 y 300 segundos de espera.")
    token = os.getenv("ZEIA_GATEWAY_CREDENTIAL") or getpass("Credencial del gateway: ")
    if not token.strip():
        parser.error("Ingresa una credencial del gateway.")
    transport = build_opener(NoRedirect())
    now = datetime.now(LIMA)
    stamp = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
    for index in range(args.blocks):
        block = {"site_id": str(args.site), "virtual_timestamp": stamp.isoformat(), "interval_minutes": 15,
                 "readings": [{"circuit_code": device, "active_kw_or_mw": PROFILE_KW[(index + pos) % len(PROFILE_KW)],
                               "unit": "kW"} for pos, device in enumerate(args.device)]}
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        request = Request(args.api.rstrip("/") + "/api/gateways/ingest", json.dumps(block).encode(), headers=headers)
        try:
            with transport.open(request, timeout=15) as response:
                result = json.load(response)
        except HTTPError as exc:
            raise SystemExit(f"ZEIA devolvió HTTP {exc.code}. Verifica la credencial, el local y la hora del último corte.") from None
        except URLError:
            raise SystemExit("No se pudo conectar con el servidor de ZEIA.") from None
        message = "aceptado" if result.get("accepted") else "esperando vinculación o corte ya recibido"
        print(f"{stamp.isoformat()}  {message}", flush=True)
        stamp += timedelta(minutes=15)
        if index + 1 < args.blocks:
            time.sleep(args.seconds)


if __name__ == "__main__":
    main()
