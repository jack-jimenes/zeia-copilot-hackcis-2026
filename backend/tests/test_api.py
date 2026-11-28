"""Tests end-to-end de la API FastAPI sobre datos reales Medallón."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402

client = TestClient(app)


def test_health_and_reset_seed():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    # Asegurar seed inicial de 5 meses (Abr-Ago)
    reset = client.post("/api/invoices/reset-demo?tc=3.75")
    assert reset.status_code == 200
    data = reset.json()
    assert len(data["active_months"]) == 5
    assert data["selected_month"] == "2026-08"
    assert data["has_september"] is False
    assert 82.0 <= data["current_kpis"]["covered_pct"] <= 86.0
    assert data["current_kpis"]["base_operativa_pen"] > 0
    for a in data["anomalies"]:
        assert "Setiembre" not in a["business_summary"]
        assert "Abr - Set" not in a["event_date"]


def test_simulate_and_agents_and_voice():
    sim = client.post(
        "/api/simulate",
        json={
            "tc": 3.75,
            "month": "2026-08",
            "peak_shaving_kw": 50,
            "night_reduction_pct": 80,
            "reactive_fix_pct": 100,
            "num_sites": 50,
        },
    )
    assert sim.status_code == 200
    s = sim.json()
    assert s["multi_site"]["num_sites"] == 50
    assert s["multi_site"]["annual_savings_pen"] > s["breakdown_1_site"]["annual_savings_pen"] * 49
    assert abs(s["forecast_30d"]["projected_savings_30d_pen"] - s["breakdown_1_site"]["monthly_savings_pen"]) < 0.05

    chat = client.post(
        "/api/agent/chat",
        json={"question": "¿Por qué subió tanto la factura y qué podemos recuperar?", "tc": 3.75},
    )
    assert chat.status_code == 200
    c = chat.json()
    assert c["mode"] in ("gemini", "deterministic_gold")
    assert "S/" in c["answer"]

    wo = client.post("/api/agent/work-order", json={"target_id": c["suggested_work_order_id"], "tc": 3.75})
    assert wo.status_code == 200
    assert "wa.me" in wo.json()["whatsapp_url"]

    voice = client.post("/api/voice/briefing", json={"tc": 3.75})
    assert voice.status_code == 200
    assert voice.json()["provider"] in ("web_speech_fallback", "sol_ai")
    assert len(voice.json()["script"]) > 50


def test_live_upload_september_and_restore():
    sep_pdf = ROOT_DIR / "data_raw" / "recibos" / "SET 2026 - Kallpa (Salaverry) (1).pdf"
    assert sep_pdf.exists()

    with sep_pdf.open("rb") as f:
        up = client.post(
            "/api/invoices/upload",
            data={"tc": "3.75"},
            files={"file": (sep_pdf.name, f, "application/pdf")},
        )
    assert up.status_code == 200
    payload = up.json()
    assert payload["ingested_invoice"]["ym"] == "2026-09"
    assert payload["ingested_invoice"]["total_usd"] == 39209.65
    assert payload["ingested_invoice"]["total_pen"] == 57354.45
    assert len(payload["pipeline_steps"]) == 4
    assert payload["dashboard"]["has_september"] is True
    assert payload["dashboard"]["current_kpis"]["efecto_mercado_pen"] > 50000
    assert "101.0%" not in payload["agent_insight"]

    # Restaurar a seed de 5 meses para dejar lista la demo en vivo
    reset = client.post("/api/invoices/reset-demo?tc=3.75")
    assert reset.status_code == 200
    assert reset.json()["has_september"] is False
