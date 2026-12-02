"""Alta de gateways y resolución de identificadores dentro de una sede."""

from datetime import datetime, timezone
from threading import RLock
from uuid import UUID, uuid4
import json

import jwt
from fastapi import HTTPException

from app.core.config import settings
from app.services.iot_stream import IotBlock, ingest_iot_block
from app.services.plan_extractor import normalize_code
from app.services.storage import storage

_ISSUER = "zeia-gateway"
_locks = tuple(RLock() for _ in range(64))


def _key(owner: str, site: str) -> str:
    return f"sites/{owner}/{site}/silver/gateway.json"


def get_gateway(owner: str, site: str) -> dict:
    storage.get_site(owner, site)
    return json.loads(storage.get_asset(_key(owner, site), fresh=True) or "{}")


def _save(owner: str, site: str, config: dict) -> None:
    storage.put_asset(_key(owner, site), json.dumps(config).encode(), "application/json", overwrite=True)


def public_gateway(config: dict) -> dict:
    return {key: config[key] for key in ("mode", "bindings", "devices") if key in config}


def issue(owner: str, site: str, mode: str) -> dict:
    with _locks[hash(site) % len(_locks)]:
        old = get_gateway(owner, site)
        key_id = str(uuid4())
        config = {"id": key_id, "mode": mode, "bindings": old.get("bindings", {}), "devices": old.get("devices", {})}
        _save(owner, site, config)
        credential = jwt.encode({"iss": _ISSUER, "sub": owner, "site": site, "jti": key_id},
                                settings.jwt_signing_key, algorithm="HS256")
    return {**public_gateway(config), "credential": credential}


def bind(owner: str, site: str, device: str, circuit: str) -> dict:
    with _locks[hash(site) % len(_locks)]:
        config = get_gateway(owner, site)
        if device not in config.get("devices", {}):
            raise ValueError("El dispositivo todavía no ha enviado lecturas a este local.")
        if circuit not in {row["normalized_code"] for row in storage.circuits(owner, site)}:
            raise ValueError("Selecciona un circuito del catálogo del local.")
        if any(key != device and code == circuit for key, code in config["bindings"].items()):
            raise ValueError("Ese circuito ya tiene un dispositivo vinculado.")
        config["bindings"][device] = circuit
        _save(owner, site, config)
        return public_gateway(config)


def receive(credential: str, block: IotBlock) -> dict:
    try:
        claims = jwt.decode(credential, settings.jwt_signing_key, algorithms=["HS256"], issuer=_ISSUER,
                            options={"require": ["iss", "sub", "site", "jti"]})
        owner, site = str(UUID(claims["sub"])), str(block.site_id)
        if claims["site"] != site:
            raise ValueError
    except (jwt.InvalidTokenError, TypeError, ValueError) as exc:
        raise HTTPException(401, detail="Credencial de gateway inválida para este local.") from exc
    with _locks[hash(site) % len(_locks)]:
        config = get_gateway(owner, site)
        if config.get("id") != claims["jti"]:
            raise HTTPException(401, detail="La credencial del gateway ya no está activa.")
        now = datetime.now(timezone.utc).isoformat()
        mapped = []
        for reading in block.readings:
            code = normalize_code(reading.circuit_code)
            if not code or (code not in config["devices"] and len(config["devices"]) >= 500):
                continue
            config["devices"][code] = {"label": reading.circuit_code, "received_at": now}
            if code in config["bindings"]:
                mapped.append(reading.model_copy(update={"circuit_code": config["bindings"][code]}))
        if not mapped:
            _save(owner, site, config)
            return {"ok": True, "accepted": False, "pending": len(config["devices"].keys() - config["bindings"].keys())}
        result = ingest_iot_block(owner, block.model_copy(update={"readings": mapped}), source=config["mode"])
        _save(owner, site, config)
        return result
