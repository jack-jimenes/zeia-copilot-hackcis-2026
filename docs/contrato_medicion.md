# Contrato de medición (Persona 1 → agente)

El backend arma este contrato solo, a partir del diagrama unifilar (DWG/DXF) de la sede y de los puntos de su CSV de telemetría. No hay archivos que editar: si se sube otro plano u otra sede, el contrato se rehace.

## Dónde leerlo

- En cada consulta al chat: `dashboard["agent_data"]["contrato_medicion"]` (lo llena `_chat_dashboard` en `backend/app/main.py`).
- Para calcularlo a mano: `network_answers.measurement_contract(agent_data, months, selected_month)`.
- Vale `None` cuando la sede no tiene un unifilar procesado.

## Formato

```json
{
  "version": 1,
  "source": "Diagrama unifilar (DWG/DXF) de la sede y puntos de su telemetría",
  "nodes": [
    {
      "id": "tgtr2:c1",
      "meter_id": "chiller1",
      "punto_csv": "Chiller 1",
      "friendly_name": "Aire Acondicionado Central — Equipo 1",
      "tablero": "TG-TR2",
      "role": "submedidor",
      "path": ["Red de media tensión 22.9 kV", "TR-2 (1250 kVA)", "TG-TR2", "C-1"],
      "aliases": ["Chiller 1", "CHILLER1", "C-1 de TG-TR2", "chiller", "enfriadora", "aire central"],
      "mapping_status": "confirmed",
      "verification_note": "El plano rotula «CHILLER1» en la salida C-1 de TG-TR2."
    }
  ],
  "meters": [
    {"meter_id": "tgtr1", "element": "TG-TR1", "model": "PM 820", "ct": "1250/5 A",
     "main_breaker": "3x1600 A", "in_plan": true, "has_telemetry": true}
  ],
  "unmetered_loads": {
    "period": "julio de 2026", "site_total_kwh": 10011, "unmetered_kwh": 3500, "unmetered_pct": 35.0,
    "method": "Por cada tablero medido: su energía menos la de sus salidas medidas. ...",
    "boards": [
      {"board": "TG-TR2", "energy_kwh": 5977, "measured_outputs_kwh": 4056, "unmetered_kwh": 1921,
       "unmetered_pct": 32.1, "outputs_without_meter": ["C-3 → TF-BAHP"], "status": "parcial"}
    ]
  },
  "validation_summary": {
    "points": 18, "confirmed": 17, "doubtful": 1, "unconfirmed": 0,
    "meters_in_plan": 4, "points_with_drawn_meter": 3, "unmetered_pct": 35.0, "period": "julio de 2026"
  }
}
```

Las cifras del ejemplo son ilustrativas.

## Cómo se decide `mapping_status`

| Estado | Regla |
|---|---|
| `confirmed` | El código del punto coincide exacto con un tablero o con el rótulo de una salida del plano, o es la entrada normal o de emergencia de una transferencia. |
| `doubtful` | Se ubicó solo por una coincidencia parcial del nombre (por ejemplo, `SUBTD TG-TR2 (TF-AA1)` → `SUBTD-TG-TR2`), **o** es un tablero cuyas salidas medidas suman más energía que él en el período (medidor, TC o conexión por revisar). |
| `unconfirmed` | El nombre del punto no coincide con nada del plano. |

`verification_note` explica el motivo en español y cita la evidencia del plano (medidor dibujado, TC, salida rotulada).

## `aliases`

Se juntan, sin escribirlos a mano:

- El nombre amigable y el nombre del punto en el CSV.
- El código y el nombre del elemento en el plano, y la salida (`C-1 de TG-TR2`).
- Sinónimos generales según el tipo de tablero o equipo: `TG` → «tablero general», `TD-A` → «alumbrado», `TF-VM` o «ventilación» → «extractores», «chiller» → «enfriadora», «aire central», etc.
- El piso cuando el nombre lo dice («Primer piso» → «piso 1»).

Un mismo sinónimo puede apuntar a varios puntos (por ejemplo, «aire central» al tablero de climatización y a los chillers). En ese caso el agente debe preguntar o elegir el más específico.

## `unmetered_loads`

Se calcula con el balance del unifilar. Para cada tablero medido se resta, de su energía, la que suman sus salidas medidas. Los tableros con estado `inconsistente` (salidas mayores que el tablero) no se suman al total. Si el porcentaje de la Persona 2 usa otra definición, hay que acordar una sola antes de mostrarlo.
