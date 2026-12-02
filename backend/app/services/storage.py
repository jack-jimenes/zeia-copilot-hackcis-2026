"""Persistencia del backend. Todos los recursos de negocio se consultan por propietario."""

from __future__ import annotations

import json
import logging
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from threading import RLock
from typing import Any
from uuid import uuid4

from app.core.config import settings

logger = logging.getLogger(__name__)
FloorPlanUpdates = Callable[[list[dict], list[dict]], tuple[list[dict], dict[str, bytes]]]


class SiteNotFound(Exception):
    pass


class InvoiceExists(Exception):
    pass


class EmailTaken(Exception):
    pass


class SiteBusy(Exception):
    pass


class OlderIotBlock(Exception):
    pass


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            temp.write(data)
        except BaseException:
            temp.close()
            temp_path.unlink(missing_ok=True)
            raise
    try:
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


class Storage:
    def __init__(self, root: Path, client: Any = None, bucket: str = "zeia-assets"):
        self.root = root.resolve()
        self.client = client
        self.bucket = bucket
        self.lock = RLock()

    def _read(self) -> dict[str, list[dict]]:
        path = self.root / "state.json"
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        for table in ("users", "sites", "invoices", "approved_actions", "site_floors", "circuit_catalog", "iot_live_state"):
            state.setdefault(table, [])
        return state

    def _write(self, state: dict) -> None:
        _atomic_write(self.root / "state.json", json.dumps(state, ensure_ascii=False, allow_nan=False).encode("utf-8"))

    def _scoped(self, table: str, owner: str, site_id: str | None = None):
        query = self.client.table(table).select("*").eq("owner_id", owner)
        return query.eq("site_id", site_id) if site_id is not None else query

    @staticmethod
    def _matches(row: dict, owner: str, site_id: str) -> bool:
        return row["owner_id"] == owner and row["site_id"] == site_id

    def find_user(self, **selector: str) -> dict | None:
        key, value = next(iter(selector.items()))
        if key not in {"id", "email"} or len(selector) != 1:
            raise ValueError("Selector de usuario inválido.")
        if self.client:
            rows = self.client.table("users").select("*").eq(key, value).limit(1).execute().data
            return next(iter(rows), None)
        with self.lock:
            return next((row for row in self._read()["users"] if row[key] == value), None)

    def find_demo_user(self) -> dict | None:
        if self.client:
            rows = self.client.table("users").select("*").eq("is_demo", True).limit(1).execute().data
            return next(iter(rows), None)
        with self.lock:
            return next((row for row in self._read()["users"] if row.get("is_demo")), None)

    def create_user(self, user: dict) -> dict:
        if self.client:
            from postgrest.exceptions import APIError

            try:
                return self.client.table("users").insert(user).execute().data[0]
            except APIError as exc:
                if exc.code == "23505":
                    raise EmailTaken from exc
                raise
        with self.lock:
            state = self._read()
            if any(row["email"] == user["email"] for row in state["users"]):
                raise EmailTaken
            state["users"].append(user)
            self._write(state)
            return user

    def operating_hours(self, owner: str, site_id: str) -> dict | None:
        key = f"{owner}/{site_id}/operating-hours.json"
        content = self.get_asset(key, fresh=True)
        return json.loads(content) if content else None

    def update_manager(self, user_id: str, changes: dict) -> dict | None:
        if self.client:
            from postgrest.exceptions import APIError

            try:
                rows = self.client.table("users").update(changes).eq("id", user_id).execute().data
            except APIError as exc:
                if exc.code == "23505":
                    raise EmailTaken from exc
                raise
            return next(iter(rows), None)
        with self.lock:
            state = self._read()
            user = next((row for row in state["users"] if row["id"] == user_id), None)
            if user is None:
                return None
            if "email" in changes and any(row["id"] != user_id and row["email"] == changes["email"] for row in state["users"]):
                raise EmailTaken
            user.update(changes)
            self._write(state)
            return user

    def set_operating_hours(self, owner: str, site_id: str, hours: dict) -> None:
        self.get_site(owner, site_id)
        key = f"{owner}/{site_id}/operating-hours.json"
        self.put_asset(key, json.dumps(hours).encode(), "application/json", overwrite=True)

    def list_sites(self, owner: str) -> list[dict]:
        if self.client:
            rows = []
            offset = 0
            while True:
                page = (self._scoped("sites", owner).eq("deleting", False)
                        .order("created_at").order("site_id").range(offset, offset + 99).execute().data)
                rows.extend(page)
                if len(page) < 100:
                    return rows
                offset += 100
        with self.lock:
            return [row for row in self._read()["sites"] if row["owner_id"] == owner and not row["deleting"]]

    def list_managers(self) -> list[dict]:
        if self.client:
            rows = []
            while True:
                start = len(rows)
                page = (self.client.table("users").select("id,name,company,email,is_demo,access_enabled")
                        .order("id").range(start, start + 99).execute().data)
                rows.extend(page)
                if len(page) < 100:
                    return rows
        with self.lock:
            return self._read()["users"]

    def list_site_assignments(self) -> list[dict]:
        if self.client:
            rows = []
            while True:
                start = len(rows)
                page = (self.client.table("sites").select("owner_id,site_id,name").eq("deleting", False)
                        .order("owner_id").order("site_id").range(start, start + 99).execute().data)
                rows.extend(page)
                if len(page) < 100:
                    return rows
        with self.lock:
            return [{key: site[key] for key in ("owner_id", "site_id", "name")}
                    for site in self._read()["sites"] if not site["deleting"]]

    def telemetry_sites(self, site_ids: frozenset[str]) -> list[dict]:
        if self.client:
            return (self.client.table("sites").select("*")
                    .in_("site_id", sorted(site_ids)).eq("deleting", False).execute().data)
        with self.lock:
            return [row for row in self._read()["sites"] if row["site_id"] in site_ids and not row["deleting"]]

    def dataset_sites(self) -> list[dict]:
        if self.client:
            rows = []
            while True:
                start = len(rows)
                page = (self.client.table("sites").select("*").eq("deleting", False)
                        .or_("telemetry_linked.eq.true,name.ilike.*Salaverry*")
                        .order("site_id").range(start, start + 99).execute().data)
                rows.extend(page)
                if len(page) < 100:
                    return rows
        with self.lock:
            return [row for row in self._read()["sites"] if not row["deleting"]
                    and (row.get("telemetry_linked") or "salaverry" in row["name"].casefold())]

    def link_dataset(self, owner: str, site_id: str) -> None:
        if self.client:
            rows = (self.client.table("sites").update({"telemetry_linked": True}).eq("owner_id", owner)
                    .eq("site_id", site_id).eq("deleting", False).execute().data)
            if not rows:
                raise SiteNotFound
            return
        with self.lock:
            state = self._read()
            site = next((row for row in state["sites"] if self._matches(row, owner, site_id) and not row["deleting"]), None)
            if site is None:
                raise SiteNotFound
            site["telemetry_linked"] = True
            self._write(state)

    def publish_dataset(self, owner: str, site_id: str, timestamp: datetime, snapshot: dict) -> None:
        stamp = timestamp.isoformat()
        changes = {"telemetry_snapshot": {**snapshot, "received_at": datetime.now(timezone.utc).isoformat()},
                   "telemetry_observed_at": stamp}
        if self.client:
            (self.client.table("sites").update(changes).eq("owner_id", owner).eq("site_id", site_id)
             .eq("deleting", False).or_(f"telemetry_observed_at.is.null,telemetry_observed_at.lt.{stamp}").execute())
            return
        with self.lock:
            state = self._read()
            site = next((row for row in state["sites"] if self._matches(row, owner, site_id) and not row["deleting"]), None)
            if site is None:
                raise SiteNotFound
            previous = site.get("telemetry_observed_at")
            if previous is None or datetime.fromisoformat(previous) < timestamp:
                site.update(changes)
                self._write(state)

    def get_site(self, owner: str, site_id: str) -> dict:
        if self.client:
            rows = self._scoped("sites", owner, site_id).eq("deleting", False).limit(1).execute().data
            site = next(iter(rows), None)
        else:
            with self.lock:
                site = next((row for row in self._read()["sites"]
                             if self._matches(row, owner, site_id) and not row["deleting"]), None)
        if site is None:
            raise SiteNotFound
        return site

    def create_site(self, site: dict, invoice: dict, floors: list[dict], circuits: list[dict]) -> None:
        if self.client:
            self.client.rpc("zeia_create_site_catalog", {
                "p_owner": site["owner_id"], "p_site": site["site_id"], "p_name": site["name"],
                "p_archetype": site["archetype"], "p_plan_key": site["plan_key"], "p_plan_type": site["plan_type"],
                "p_ym": invoice["ym"], "p_payload": invoice["payload"], "p_asset_key": invoice["asset_key"],
                "p_floors": floors, "p_circuits": circuits,
            }).execute()
            return
        with self.lock:
            state = self._read()
            state["sites"].append(site)
            state["invoices"].append(invoice)
            scope = {key: site[key] for key in ("owner_id", "site_id")}
            state["site_floors"].extend({**floor, **scope, "metrics": {}} for floor in floors)
            state["circuit_catalog"].extend({**circuit, **scope} for circuit in circuits)
            self._write(state)

    def assign_cad_element(self, owner: str, site_id: str, element: str, assignment: dict) -> None:
        if self.client:
            result = self.client.rpc("zeia_assign_cad_element", {
                "p_owner": owner, "p_site": site_id, "p_element": element, "p_assignment": assignment,
            }).execute().data
            if not result:
                raise SiteNotFound
            return
        with self.lock:
            state = self._read()
            site = next((row for row in state["sites"] if self._matches(row, owner, site_id) and not row["deleting"]), None)
            if site is None:
                raise SiteNotFound
            site.setdefault("cad_review_assignments", {})[element] = assignment
            self._write(state)

    def set_cad_plan(self, owner: str, site_id: str, previous: str | None, key: str, kind: str) -> None:
        changes = {"plan_key": key, "plan_type": kind}
        if self.client:
            query = (self.client.table("sites").update(changes).eq("owner_id", owner)
                     .eq("site_id", site_id).eq("deleting", False))
            query = query.eq("plan_key", previous) if previous else query.is_("plan_key", "null")
            if not query.execute().data:
                self.get_site(owner, site_id)
                raise SiteBusy
            return
        with self.lock:
            state = self._read()
            site = next((row for row in state["sites"] if self._matches(row, owner, site_id) and not row["deleting"]), None)
            if site is None:
                raise SiteNotFound
            if site.get("plan_key") != previous:
                raise SiteBusy
            site.update(changes)
            self._write(state)

    def floors(self, owner: str, site_id: str) -> list[dict]:
        if self.client:
            return self._scoped("site_floors", owner, site_id).order("floor_number").execute().data
        with self.lock:
            rows = (row for row in self._read()["site_floors"] if self._matches(row, owner, site_id))
            return sorted(rows, key=lambda row: row.get("floor_number") or 0)

    def circuits(self, owner: str, site_id: str) -> list[dict]:
        if self.client:
            rows = []
            while True:
                start = len(rows)
                page = (self._scoped("circuit_catalog", owner, site_id).order("circuit_id")
                        .range(start, start + 99).execute().data)
                rows.extend(page)
                if len(page) < 100:
                    break
            return [{**row, "floor_number": int(row["floor_id"]), "friendly_name": row["label"], "area_id": row["area"]}
                    for row in rows if row["normalized_code"] and row["floor_id"]]
        with self.lock:
            return [row for row in self._read()["circuit_catalog"] if self._matches(row, owner, site_id)]

    def iot_snapshot(self, owner: str, site_id: str) -> dict | None:
        if self.client:
            rows = self._scoped("iot_live_state", owner, site_id).order("observed_at", desc=True).limit(1).execute().data
        else:
            with self.lock:
                rows = [row for row in self._read()["iot_live_state"] if self._matches(row, owner, site_id)]
        snapshot = rows[0]["metrics"] if rows else None
        return snapshot if snapshot and "last_virtual_ts" in snapshot else None

    def accept_iot_block(self, owner: str, site_id: str, circuit: str, stamp: datetime,
                         processed: int, snapshot: dict) -> tuple[bool, dict]:
        if self.client:
            result = self.client.rpc("zeia_accept_iot_block", {
                "p_owner": owner, "p_site": site_id, "p_circuit": circuit, "p_virtual_at": stamp.isoformat(),
                "p_records": processed, "p_snapshot": snapshot,
            }).execute().data
            if result["result"] == "missing":
                raise SiteNotFound
            if result["result"] == "older":
                raise OlderIotBlock
            return result["result"] == "accepted", result["snapshot"]
        with self.lock:
            self.get_site(owner, site_id)
            state = self._read()
            previous = next((row for row in state["iot_live_state"] if self._matches(row, owner, site_id)), None)
            old = previous["metrics"] if previous else {}
            if previous:
                previous_stamp = datetime.fromisoformat(previous["observed_at"])
                if stamp < previous_stamp:
                    raise OlderIotBlock
                if stamp == previous_stamp:
                    return False, old
            metrics = {
                **snapshot, "received_at": datetime.now(timezone.utc).isoformat(),
                "blocks_received": old.get("blocks_received", 0) + 1,
                "records_processed": old.get("records_processed", 0) + processed,
            }
            if previous is not None:
                state["iot_live_state"].remove(previous)
            state["iot_live_state"].append({
                "owner_id": owner, "site_id": site_id, "circuit_id": circuit,
                "observed_at": stamp.isoformat(), "metrics": metrics,
            })
            self._write(state)
            return True, metrics

    def reset_iot(self, owner: str, site_id: str) -> None:
        if self.client:
            if not self.client.rpc("zeia_reset_iot", {"p_owner": owner, "p_site": site_id}).execute().data:
                raise SiteNotFound
            return
        with self.lock:
            self.get_site(owner, site_id)
            state = self._read()
            state["iot_live_state"] = [row for row in state["iot_live_state"] if not self._matches(row, owner, site_id)]
            self._write(state)

    @contextmanager
    def _history_assets(self, path: str, parquet: bytes, images: dict[str, bytes]) -> Iterator[Callable[[], None]]:
        assets = [(key, svg, "image/svg+xml") for key, svg in images.items()]
        assets.append((path, parquet, "application/octet-stream"))
        previous = []
        try:
            for key, content, mime in assets:
                previous.append((key, self.get_asset(key, fresh=True), mime))
                self.put_asset(key, content, mime, overwrite=True)
            yield previous.clear
        except Exception:
            for key, content, mime in reversed(previous):
                try:
                    if content is None:
                        self.discard_asset(key)
                    else:
                        self.put_asset(key, content, mime, overwrite=True)
                except Exception:
                    logger.exception("Falló la restauración de un archivo durante la ingesta del histórico.")
            raise

    def save_history(self, owner: str, site_id: str, summary: dict, parquet: bytes,
                     circuits: list[dict], render_floors: FloorPlanUpdates | None) -> None:
        path = f"sites/{owner}/{site_id}/silver/readings_15m.parquet"
        if self.client:
            from httpx import TransportError
            from postgrest.exceptions import APIError

            claim = {"p_owner": owner, "p_site": site_id, "p_write": str(uuid4())}
            if not self.client.rpc("zeia_claim_history", claim).execute().data:
                self.get_site(owner, site_id)
                raise SiteBusy
            applied = False
            try:
                floors, images = render_floors(self.floors(owner, site_id), self.circuits(owner, site_id)) if render_floors else ([], {})
                with self._history_assets(path, parquet, images) as keep_assets:
                    rpc = "zeia_apply_history"
                    params = {**claim, "p_path": path, "p_summary": summary}
                    if floors or circuits:
                        rpc = "zeia_apply_history_catalog"
                        params.update(p_floors=floors, p_circuits=circuits)
                    try:
                        applied = self.client.rpc(rpc, params).execute().data
                    except TransportError:
                        # La transacción podría haberse confirmado antes del corte de red.
                        keep_assets()
                        raise
                    if not applied:
                        raise SiteBusy
            except APIError as exc:
                if exc.code == "40001":
                    raise SiteBusy from exc
                raise
            finally:
                if not applied:
                    (self.client.table("sites").update({"history_write_id": None, "history_write_until": None})
                     .eq("owner_id", owner).eq("site_id", site_id).eq("history_write_id", claim["p_write"]).execute())
            return
        with self.lock:
            self.get_site(owner, site_id)
            state = self._read()
            scope = {"owner_id": owner, "site_id": site_id}
            existing_floors = {row["floor_number"]: row for row in state["site_floors"]
                               if self._matches(row, owner, site_id) and row.get("floor_number")}
            existing_circuits = {row["normalized_code"]: row for row in state["circuit_catalog"]
                                 if self._matches(row, owner, site_id)}
            floors, images = render_floors(list(existing_floors.values()), list(existing_circuits.values())) if render_floors else ([], {})
            for floor in floors:
                existing = existing_floors.get(floor["floor_number"])
                if existing is None:
                    state["site_floors"].append({**floor, **scope})
                elif existing["label"] != floor["label"]:
                    raise SiteBusy
                elif floor.get("image_storage_path") is not None:
                    existing["image_storage_path"] = floor["image_storage_path"]
            for circuit in circuits:
                existing = existing_circuits.get(circuit["normalized_code"])
                if existing is None:
                    state["circuit_catalog"].append({**circuit, **scope})
                elif any(existing.get(key) != circuit[key] for key in ("floor_number", "area_id", "parent_code")):
                    raise SiteBusy
            for row in state["sites"]:
                if self._matches(row, owner, site_id):
                    row.update(silver_parquet_path=path, history_summary=summary, data_status="AUDITADO · HISTÓRICO")
            for floor in state["site_floors"]:
                if self._matches(floor, owner, site_id):
                    floor["metrics"] = summary["floors"].get(str(floor.get("floor_number")), {})
            with self._history_assets(path, parquet, images):
                self._write(state)

    def invoices(self, owner: str, site_id: str) -> list[dict]:
        if self.client:
            return self._scoped("invoices", owner, site_id).order("ym").execute().data
        with self.lock:
            return sorted((row for row in self._read()["invoices"] if self._matches(row, owner, site_id)),
                          key=lambda row: row["ym"])

    def invoice_supplies(self, owner: str) -> dict[str, set[str]]:
        if self.client:
            rows = []
            while True:
                offset = len(rows)
                page = (self.client.table("invoices").select("site_id,payload").eq("owner_id", owner)
                        .order("site_id").order("ym").range(offset, offset + 199).execute().data)
                rows.extend(page)
                if len(page) < 200:
                    break
        else:
            with self.lock:
                rows = [row for row in self._read()["invoices"] if row["owner_id"] == owner]
        supplies: dict[str, set[str]] = {}
        for row in rows:
            supply = row["payload"].get("suministro")
            if supply:
                supplies.setdefault(row["site_id"], set()).add(str(supply))
        return supplies

    def put_invoice(self, invoice: dict, *, replace: bool = True) -> str | None:
        owner, site_id, ym = (invoice[key] for key in ("owner_id", "site_id", "ym"))
        if self.client:
            if not replace:
                from postgrest.exceptions import APIError

                try:
                    self.client.table("invoices").insert(invoice).execute()
                except APIError as exc:
                    if exc.code == "23505":
                        raise InvoiceExists from exc
                    raise
                return None
            previous = self.client.rpc("zeia_put_invoice", {
                "p_owner": owner, "p_site": site_id, "p_ym": ym,
                "p_payload": invoice["payload"], "p_asset_key": invoice["asset_key"],
            }).execute().data
            if previous is None:
                raise SiteNotFound
            return previous or None
        with self.lock:
            self.get_site(owner, site_id)
            state = self._read()
            for index, row in enumerate(state["invoices"]):
                if self._matches(row, owner, site_id) and row["ym"] == ym:
                    if not replace:
                        raise InvoiceExists
                    state["invoices"][index] = invoice
                    self._write(state)
                    return row["asset_key"]
            state["invoices"].append(invoice)
            self._write(state)
            return None

    def approvals(self, owner: str, site_id: str) -> dict[str, bool]:
        if self.client:
            rows = self._scoped("approved_actions", owner, site_id).execute().data
        else:
            with self.lock:
                rows = [row for row in self._read()["approved_actions"] if self._matches(row, owner, site_id)]
        return {row["action_id"]: row["approved"] for row in rows}

    def set_approval(self, owner: str, site_id: str, action: str, approved: bool) -> None:
        row = {"owner_id": owner, "site_id": site_id, "action_id": action, "approved": approved}
        if self.client:
            from postgrest.exceptions import APIError

            try:
                self.client.table("approved_actions").upsert(row).execute()
            except APIError as exc:
                if exc.code == "23503":
                    raise SiteNotFound from exc
                raise
            return
        with self.lock:
            self.get_site(owner, site_id)
            state = self._read()
            state["approved_actions"] = [
                item for item in state["approved_actions"]
                if not (self._matches(item, owner, site_id) and item["action_id"] == action)
            ]
            state["approved_actions"].append(row)
            self._write(state)

    def _asset_path(self, key: str) -> Path:
        path = PurePosixPath(key)
        target = (self.root / "assets" / Path(*path.parts)).resolve()
        if not target.is_relative_to(self.root / "assets"):
            raise ValueError("Ruta de archivo inválida.")
        return target

    def put_asset(self, key: str, content: bytes, mime_type: str, *, overwrite: bool = False) -> None:
        if self.client:
            self.client.storage.from_(self.bucket).upload(
                key, content, {"content-type": mime_type, "upsert": "true" if overwrite else "false"},
            )
        else:
            with self.lock:
                _atomic_write(self._asset_path(key), content)

    def get_asset(self, key: str, *, fresh: bool = False) -> bytes | None:
        if self.client:
            from storage3.exceptions import StorageApiError

            try:
                bucket = self.client.storage.from_(self.bucket)
                return bucket.download(key, query_params={"cacheNonce": uuid4().hex}) if fresh else bucket.download(key)
            except StorageApiError as exc:
                if str(exc.status) != "404":
                    raise
                return None
        try:
            return self._asset_path(key).read_bytes()
        except FileNotFoundError:
            return None

    def discard_asset(self, key: str) -> None:
        if self.client:
            self.client.storage.from_(self.bucket).remove([key])
        else:
            with self.lock:
                self._asset_path(key).unlink(missing_ok=True)

    def discard_replaced_asset(self, key: str) -> None:
        try:
            self.discard_asset(key)
        except Exception:
            logger.warning("El archivo anterior quedará pendiente de limpieza al eliminar la sede.")

    def delete_site(self, owner: str, site_id: str) -> None:
        prefix = f"{owner}/{site_id}"
        site_prefix = f"sites/{prefix}"
        if self.client:
            sites = self.client.table("sites")
            now = datetime.now(timezone.utc).isoformat()
            rows = (sites.update({"deleting": True}).eq("owner_id", owner).eq("site_id", site_id)
                    .or_(f"history_write_until.is.null,history_write_until.lt.{now}").execute().data)
            if not rows:
                self.get_site(owner, site_id)
                raise SiteBusy
            bucket = self.client.storage.from_(self.bucket)
            for folder in (prefix, f"{site_prefix}/floors", f"{site_prefix}/silver"):
                while entries := bucket.list(folder, {"limit": 100}):
                    keys = [f"{folder}/{entry['name']}" for entry in entries if entry.get("id")]
                    if len(keys) != len(entries):
                        raise RuntimeError("La sede contiene una ruta de Storage inesperada.")
                    bucket.remove(keys)
            sites.delete().eq("owner_id", owner).eq("site_id", site_id).execute()
            return
        with self.lock:
            state = self._read()
            row = next((item for item in state["sites"] if self._matches(item, owner, site_id)), None)
            if row is None:
                raise SiteNotFound
            row["deleting"] = True
            self._write(state)
            for folder in (prefix, site_prefix):
                path = self._asset_path(folder)
                if path.exists():
                    shutil.rmtree(path)
            for table in ("sites", "invoices", "approved_actions", "site_floors", "circuit_catalog", "iot_live_state"):
                state[table] = [item for item in state[table] if not self._matches(item, owner, site_id)]
            self._write(state)


def _build_storage() -> Storage:
    if settings.use_supabase:
        from supabase import create_client

        client = create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_ROLE_KEY)
        return Storage(settings.STORAGE_DIR, client, settings.SUPABASE_BUCKET)
    return Storage(settings.STORAGE_DIR)


storage = _build_storage()
