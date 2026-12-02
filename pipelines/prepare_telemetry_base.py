"""Prepara el histórico privado de Salaverry y el flujo de 15 minutos."""

import argparse
import sys
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.services.history_ingest import ingest_history_csv, process_history_csv  # noqa: E402
from app.services.storage import storage  # noqa: E402
from app.services.telemetry_publisher import BASE_PARQUET_KEY  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--salaverry-site", type=UUID, help="UUID de la sede Salaverry autorizada.")
    args = parser.parse_args()
    if args.salaverry_site:
        site_id = str(args.salaverry_site)
        configured = settings.IOT_BASE_SITE_ID.strip()
        candidates = (storage.telemetry_sites(frozenset({configured})) if configured else
                      [site for site in storage.dataset_sites() if "salaverry" in site["name"].casefold()])
        if len(candidates) != 1 or candidates[0]["site_id"] != site_id:
            parser.error("Indica el UUID de la sede Salaverry. Si hay varias, configura IOT_BASE_SITE_ID.")
        with args.csv.open("rb") as source:
            ingest_history_csv(candidates[0]["owner_id"], site_id, source)
        print("Histórico y flujo base preparados para Salaverry en el almacenamiento privado.")
        return
    if settings.use_supabase:
        parser.error("En producción, indica la sede Salaverry con --salaverry-site.")
    with args.csv.open("rb") as source:
        _, parquet, _, _ = process_history_csv(source, [], [])
    storage.put_asset(BASE_PARQUET_KEY, parquet, "application/octet-stream", overwrite=True)
    print("Flujo de telemetría preparado en el almacenamiento privado local.")


if __name__ == "__main__":
    main()
