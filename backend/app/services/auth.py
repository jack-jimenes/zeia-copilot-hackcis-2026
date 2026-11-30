"""Registro e inicio de sesión de gerentes con JWT propio de la aplicación."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID, uuid4

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings
from app.services.storage import EmailTaken, storage

_ITERATIONS = 600_000
_ISSUER = "zeia-copilot"
_DUMMY_SALT = secrets.token_bytes(16)
_bearer = HTTPBearer(auto_error=False)


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)


def _unauthorized(message: str = "Se requiere una sesión válida.") -> HTTPException:
    return HTTPException(401, detail=message, headers={"WWW-Authenticate": "Bearer"})


def public_user(user: dict) -> dict:
    return {key: user[key] for key in ("id", "name", "company", "email")}


def _session(user: dict) -> dict:
    now = datetime.now(timezone.utc)
    token = jwt.encode({
        "sub": user["id"], "iss": _ISSUER, "iat": now,
        "exp": now + timedelta(hours=settings.JWT_EXPIRES_HOURS),
    }, settings.jwt_signing_key, algorithm="HS256")
    return {"token": token, "user": public_user(user)}


def register(name: str, company: str, email: str, password: str) -> dict:
    salt = secrets.token_bytes(16)
    user = {
        "id": str(uuid4()), "name": name, "company": company, "email": email,
        "password_hash": f"{salt.hex()}:{_hash(password, salt).hex()}",
    }
    try:
        return _session(storage.create_user(user))
    except EmailTaken as exc:
        raise HTTPException(409, detail="Ya existe una cuenta con ese correo.") from exc


def login(email: str, password: str) -> dict:
    user = storage.find_user(email=email)
    if user is None:
        _hash(password, _DUMMY_SALT)
        raise _unauthorized("Correo o contraseña incorrectos.")
    salt, expected_hash = user["password_hash"].split(":", 1)
    if not hmac.compare_digest(_hash(password, bytes.fromhex(salt)), bytes.fromhex(expected_hash)):
        raise _unauthorized("Correo o contraseña incorrectos.")
    return _session(user)


def get_current_user(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> dict:
    if credentials is None:
        raise _unauthorized()
    try:
        claims = jwt.decode(
            credentials.credentials, settings.jwt_signing_key, algorithms=["HS256"], issuer=_ISSUER,
            options={"require": ["sub", "exp", "iat", "iss"]},
        )
        user_id = str(UUID(claims["sub"]))
    except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
        raise _unauthorized() from exc
    user = storage.find_user(id=user_id)
    if user is None:
        raise _unauthorized()
    return public_user(user)
