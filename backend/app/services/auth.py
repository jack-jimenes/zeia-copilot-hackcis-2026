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


def _session(user: dict, *, role: str = "manager") -> dict:
    now = datetime.now(timezone.utc)
    token = jwt.encode({
        "sub": user["id"], "iss": _ISSUER, "iat": now, "role": role,
        "exp": now + timedelta(hours=settings.JWT_EXPIRES_HOURS),
    }, settings.jwt_signing_key, algorithm="HS256")
    return {"token": token, "user": public_user(user)}


def create_manager(name: str, company: str, email: str, password: str) -> dict:
    salt = secrets.token_bytes(16)
    user = {
        "id": str(uuid4()), "name": name, "company": company, "email": email,
        "password_hash": f"{salt.hex()}:{_hash(password, salt).hex()}",
    }
    try:
        return storage.create_user(user)
    except EmailTaken as exc:
        raise HTTPException(409, detail="Ya existe una cuenta con ese correo.") from exc


def register(name: str, company: str, email: str, password: str) -> dict:
    return _session(create_manager(name, company, email, password))


def login(email: str, password: str, *, admin: bool = False) -> dict:
    user = storage.find_user(email=email)
    if user is None:
        _hash(password, _DUMMY_SALT)
        raise _unauthorized("Correo o contraseña incorrectos.")
    salt, expected_hash = user["password_hash"].split(":", 1)
    if not hmac.compare_digest(_hash(password, bytes.fromhex(salt)), bytes.fromhex(expected_hash)):
        raise _unauthorized("Correo o contraseña incorrectos.")
    if not user.get("access_enabled", True):
        raise _unauthorized("El acceso de esta cuenta está suspendido.")
    if is_admin(user["id"]) != admin:
        message = "Esta cuenta no tiene acceso a administración." if admin else "Usa tu cuenta en Administración ZEIA."
        raise HTTPException(403, detail=message)
    session = _session(user, role="admin" if admin else "manager")
    if not admin and _is_demo_account(user):
        session["is_demo"] = True
    return session


def demo_available() -> bool:
    return storage.find_demo_user() is not None or bool(settings.DEMO_EMAIL.strip() and settings.DEMO_PASSWORD)


def login_demo() -> dict:
    demo_user = storage.find_demo_user()
    if demo_user is not None:
        if is_admin(demo_user["id"]) or not demo_user.get("access_enabled", True):
            raise HTTPException(503, detail="La cuenta demo no está disponible.")
        return {**_session(demo_user), "is_demo": True}
    demo_email = settings.DEMO_EMAIL.strip().lower()
    demo_password = settings.DEMO_PASSWORD
    if not demo_email or not demo_password:
        raise HTTPException(503, detail="La cuenta demo no está configurada en este entorno.")
    return {**login(demo_email, demo_password), "is_demo": True}


def is_demo_user(user_id: str) -> bool:
    record = storage.find_user(id=user_id)
    return record is not None and _is_demo_account(record)


def _is_demo_account(user: dict) -> bool:
    demo_email = settings.DEMO_EMAIL.strip().lower()
    return bool(user.get("is_demo") or (demo_email and user.get("email") == demo_email))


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
    if not user.get("access_enabled", True):
        raise _unauthorized("El acceso de esta cuenta está suspendido.")
    return {**public_user(user), "session_role": claims.get("role", "manager")}


def is_admin(user_id: str) -> bool:
    return user_id in {value.strip() for value in settings.ADMIN_USER_IDS.split(",") if value.strip()}


def require_admin(user: Annotated[dict, Depends(get_current_user)]) -> dict:
    if user["session_role"] != "admin" or not is_admin(user["id"]):
        raise HTTPException(403, detail="Esta cuenta no tiene acceso a administración.")
    return public_user(user)


def require_manager(user: Annotated[dict, Depends(get_current_user)]) -> dict:
    if user["session_role"] != "manager" or is_admin(user["id"]):
        raise HTTPException(403, detail="Esta sesión no tiene acceso al portal gerencial.")
    return public_user(user)
