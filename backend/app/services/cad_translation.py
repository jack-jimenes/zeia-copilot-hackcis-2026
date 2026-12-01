"""Redacción gerencial estructurada con datos agregados del dibujo."""

from collections import Counter
import json
import logging
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings
from app.services.cad_executive import classify

logger = logging.getLogger(__name__)
Category = Literal["climatizacion", "iluminacion", "emergencia", "tomas", "fuerza", "seguridad", "reserva"]


class CategoryCopy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    categoria: Category
    impacto: str = Field(min_length=1, max_length=150)


class ManagerCopy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resumen: str = Field(min_length=1, max_length=250)
    categorias: list[CategoryCopy] = Field(max_length=7)


def clustered_counts(islands: list) -> list[dict]:
    """Cada isla se representa con su tipo y conteos de usos. El archivo CAD permanece local."""
    groups = Counter()
    for island in islands:
        counts = Counter(category for row in island["rows"] if (category := classify(row.text)))
        if counts:
            groups[(island["tipo"], tuple(sorted(counts.items())))] += 1
    return [{"tipo": kind, "grupos_con_ese_perfil": occurrences, "conteo_por_uso": dict(counts)}
            for (kind, counts), occurrences in groups.items()]


def apply_manager_copy(document: dict, islands: list) -> None:
    if not settings.GEMINI_API_KEY:
        return
    aggregate = clustered_counts(islands)
    if not aggregate:
        return
    try:
        from google import genai
        from google.genai import types

        with genai.Client(api_key=settings.GEMINI_API_KEY, http_options=types.HttpOptions(
            timeout=12_000, retry_options=types.HttpRetryOptions(attempts=1),
        )) as client:
            response = client.models.generate_content(
                model=settings.GEMINI_MODEL, contents=json.dumps(aggregate, ensure_ascii=False),
                config=types.GenerateContentConfig(
                    system_instruction=(
                        "Redacta en español para gerencia un resumen breve de los usos de la energía. "
                        "Describe impactos generales por categoría. Usa solo categorías presentes en los conteos. "
                        "Omite montos, marcas, ubicaciones, maniobras y conexiones específicas."
                    ),
                    response_mime_type="application/json", response_json_schema=ManagerCopy.model_json_schema(),
                ),
            )
        copy = ManagerCopy.model_validate_json(response.text or "")
        allowed = {category for row in aggregate for category in row["conteo_por_uso"]}
        impacts = {row.categoria: row.impacto for row in copy.categorias if row.categoria in allowed}
        document["resumen_gerencial"].update(contexto=copy.resumen, redaccion="gemini")
        for route in document["conexiones_identificadas"]:
            if route["categoria"] in impacts:
                route["contexto"] = impacts[route["categoria"]]
    except Exception as exc:
        logger.warning("Se usó la redacción local del CAD (%s).", type(exc).__name__)
