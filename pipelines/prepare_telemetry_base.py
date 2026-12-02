"""Prepare the private quarter-hour dataset used by the local gateway."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.services.history_ingest import process_history_csv  # noqa: E402
from app.services.storage import storage  # noqa: E402
from app.services.telemetry_publisher import BASE_PARQUET_KEY  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    if settings.use_supabase:
        parser.error("Usa este comando con el almacenamiento privado local. En producción, carga el histórico de Salaverry.")
    with args.csv.open("rb") as source:
        _, parquet, _, _ = process_history_csv(source, [], [])
    storage.put_asset(BASE_PARQUET_KEY, parquet, "application/octet-stream", overwrite=True)
    print("Flujo de telemetría preparado en el almacenamiento privado local.")


if __name__ == "__main__":
    main()
