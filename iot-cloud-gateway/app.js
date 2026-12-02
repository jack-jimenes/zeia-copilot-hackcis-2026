import { configuredApiOrigin } from "./api-config.js";

const $ = id => document.getElementById(id);
const localHost = ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
const apiOrigin = configuredApiOrigin || (localHost ? "http://127.0.0.1:8001" : "");
let token = "";
let selectedGateway = 0;
let busy = false;
let sites = [];
let managerRows = [];
let telemetryRequest = false;
let hasDeviceBindings = false;

function show(id, message = "") {
  $(id).textContent = message;
  $(id).hidden = !message;
}

if (!apiOrigin) {
  $("login-submit").disabled = true;
  show("login-error", "El acceso aún no está habilitado. Comunícate con el administrador de ZEIA.");
}

async function request(path, options = {}) {
  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", "Bearer " + token);
  const res = await fetch(apiOrigin + "/api" + path, { ...options, headers, cache: "no-store", redirect: "error" })
    .catch(() => { throw new Error("No pudimos conectar con ZEIA. Intenta nuevamente."); });
  if (!res.ok) {
    const error = await res.json().catch(() => null);
    throw new Error(typeof error?.detail === "string" ? error.detail : "No se pudo completar la solicitud.");
  }
  return res;
}

const json = (body, method = "POST") => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const query = async (path, options) => (await request(path, options)).json();
const ownerPath = () => "/admin/managers/" + encodeURIComponent($("managers").value) + "/sites";
const sitePath = () => ownerPath() + "/" + encodeURIComponent($("sites").value);

function options(select, entries, placeholder, preferred = select.value) {
  select.replaceChildren(...entries.map(([value, label]) => new Option(label, value)));
  if (!entries.length) select.add(new Option(placeholder, ""));
  if (entries.some(([value]) => value === preferred)) select.value = preferred;
}

async function managers(preferred) {
  const { managers } = await query("/admin/managers");
  managerRows = managers;
  const company = managers.find(row => row.id === preferred)?.company ?? $("companies").value;
  const companies = [...new Set(managers.map(row => row.company))].sort((a, b) => a.localeCompare(b, "es"));
  options($("companies"), companies.map(name => [name, name]), "Sin empresas", company);
  $("known-companies").replaceChildren(...companies.map(name => new Option(name, name)));
  await selectCompany(preferred);
}

async function selectCompany(preferred) {
  const company = $("companies").value;
  options($("managers"), managerRows.filter(row => row.company === company).map(row => [row.id, row.name]), "Sin gerentes", preferred);
  await listSites();
}

async function listSites(preferred) {
  const owner = $("managers").value;
  $("site-record").hidden = true;
  $("open-site").disabled = !owner;
  show("context-empty", owner ? "Cargando locales…" : "Agrega un gerente para asignarle un local.");
  ++selectedGateway;
  sites = owner ? (await query(ownerPath())).sites : [];
  options($("sites"), sites.map(site => [site.site_id, site.name]), "Sin locales asignados", preferred);
  renderAssignments();
  await selectSite();
}

function renderAssignments() {
  const manager = managerRows.find(item => item.id === $("managers").value);
  const rows = $("assignment-rows");
  rows.replaceChildren(...sites.map(site => {
    const row = document.createElement("tr");
    for (const content of [manager.company, manager.name, site.name]) {
      const cell = document.createElement("td");
      cell.textContent = content;
      row.append(cell);
    }
    return row;
  }));
  if (!sites.length) {
    const cell = rows.insertRow().insertCell();
    cell.colSpan = 3;
    cell.textContent = "Todavía no hay locales asignados a este gerente.";
  }
}

const localTime = new Intl.DateTimeFormat("es-PE", {
  timeZone: "America/Lima", dateStyle: "short", timeStyle: "short", hourCycle: "h23",
});
const localMonth = new Intl.DateTimeFormat("es-PE", { timeZone: "UTC", month: "short", year: "numeric" });
const monthList = months => months.map(month => localMonth.format(new Date(month + "-01T00:00:00Z"))).join(" · ");

function renderDocuments({ plan_extension: extension, history_months: months, invoice_months: invoices }) {
  $("plan-state").textContent = extension ? "Plano cargado (" + extension.toUpperCase() + ")" : "Pendiente de carga · DWG o DXF";
  $("history-state").textContent = months.length ? monthList(months) : "Pendiente de carga · CSV";
  const expected = [...new Set([...months, ...invoices])].sort();
  $("invoice-count").textContent = expected.length ? `${invoices.length} de ${expected.length} recibos cargados` : "Sin recibos";
  $("invoice-count").dataset.state = invoices.length === expected.length ? "ready" : "pending";
  const list = $("invoice-list");
  list.replaceChildren(...expected.map(month => {
    const row = document.createElement("li");
    const label = document.createElement("strong");
    label.textContent = monthList([month]);
    const state = document.createElement("span");
    state.className = "state-chip";
    state.dataset.state = invoices.includes(month) ? "ready" : "pending";
    state.textContent = invoices.includes(month) ? "Cargado" : "Pendiente";
    row.append(label, state);
    return row;
  }));
  if (!expected.length) {
    const row = document.createElement("li");
    row.textContent = "Todavía no hay recibos para este local.";
    list.append(row);
  }
}

function renderTelemetry(status) {
  const timestamp = Date.parse(status.received_at ?? "");
  const mins = Number.isFinite(timestamp) ? Math.max(0, Math.floor((Date.now() - timestamp) / 60000)) : null;
  const state = $("telemetry-state");
  state.dataset.connected = String(Boolean(status.is_live));
  const points = status.is_live ? status.matched_circuits ?? 0 : 0;
  if (status.is_live) state.textContent = `Conectado · ${points} ${points === 1 ? "punto activo" : "puntos activos"}`;
  else state.textContent = mins === null ? "Sin conexión" : "Sin señal reciente";
  $("telemetry-age").textContent = "Última lectura: " + (mins === null ? "pendiente" : `hace ${mins} min`);
}

function renderPublishedDevices(status) {
  const list = $("device-list");
  list.replaceChildren();
  for (const floor of status.latest_readings ?? []) {
    for (const reading of floor.readings) {
      const item = document.createElement("p");
      item.className = "published-device";
      const label = document.createElement("strong");
      label.textContent = reading.friendly_name;
      const code = document.createElement("span");
      code.textContent = reading.circuit_code;
      item.append(label, code);
      list.append(item);
    }
  }
  if (!list.children.length) list.textContent = "Los dispositivos aparecerán después de enviar su primera lectura.";
}

function renderSchedule(hours) {
  const { opens_at: opens, closes_at: closes } = hours ?? {};
  $("schedule-form").elements.opens_at.value = opens ?? "";
  $("schedule-form").elements.closes_at.value = closes ?? "";
  $("schedule-state").textContent = opens && closes
    ? `${opens}–${closes}${closes < opens ? " del día siguiente" : ""} · Hora de Lima`
    : "Horario sin definir · Hora de Lima";
}

async function refreshConnection({ includeSchedule = false } = {}) {
  const refresh = ++selectedGateway;
  if (!$("sites").value) return;
  const gateway = await query(sitePath() + "/gateway");
  if (refresh !== selectedGateway) return;
  renderDocuments(gateway.documents);
  renderTelemetry(gateway.status);
  $("telemetry-interval").textContent = `Intervalo de corte: ${gateway.interval_minutes ?? 15} min`;
  if (includeSchedule) renderSchedule(gateway.operating_hours);
  const entries = Object.entries(gateway.devices || {});
  hasDeviceBindings = entries.length > 0 && (gateway.status.source !== "historical_gateway" || gateway.mode === "gateway");
  const list = $("device-list");
  if (!hasDeviceBindings) {
    renderPublishedDevices(gateway.status);
    return;
  }
  list.replaceChildren();
  for (const [device, row] of entries) {
    const form = document.createElement("form");
    form.className = "inline";
    const label = document.createElement("p");
    const circuit = gateway.bindings?.[device];
    label.textContent = row.label + " · " + (circuit ? "Vinculado" : "Pendiente de vincular") +
      " · Recibido " + localTime.format(new Date(row.received_at));
    const field = document.createElement("label");
    field.textContent = "Circuito del local";
    const select = document.createElement("select");
    select.required = true;
    select.add(new Option("Selecciona un circuito", ""));
    for (const target of gateway.circuits) {
      select.add(new Option(target.friendly_name + " (" + target.normalized_code + ")", target.normalized_code));
    }
    select.value = circuit || "";
    field.append(select);
    const button = document.createElement("button");
    button.textContent = "Vincular";
    button.disabled = !gateway.circuits.length;
    form.append(label, field, button);
    form.addEventListener("submit", event => {
      event.preventDefault();
      return run("Vinculando dispositivo…", async () => {
        await query(sitePath() + "/gateway/bindings", json({ device, circuit: select.value }, "PUT"));
        await refreshConnection();
        return "Dispositivo vinculado.";
      });
    });
    list.append(form);
  }
}

async function selectSite() {
  ++selectedGateway;
  $("credential").value = "";
  $("connection-data").hidden = true;
  $("site-record").hidden = true;
  const site = sites.find(item => item.site_id === $("sites").value);
  const manager = managerRows.find(item => item.id === $("managers").value);
  $("permission-owner").textContent = manager ? "Responsable: " + manager.name + " (" + manager.company + ")"
    : "Selecciona un gerente para asignarle un local.";
  $("permission-site").textContent = site ? "Local seleccionado: " + site.name : "Selecciona un local para generar su credencial de ingesta.";
  $("issue-submit").disabled = !site;
  $("sites").disabled = !sites.length;
  if (!site || !manager) {
    show("context-empty", manager ? "Este gerente aún no tiene locales asignados." : "Agrega un gerente para asignarle un local.");
    return;
  }
  show("context-empty", "Cargando ficha del local…");
  for (const id of ["plan-form", "history-form", "invoice-form"]) $(id).reset();
  await refreshConnection({ includeSchedule: true });
  $("site-title").textContent = "Ficha operativa: " + site.name;
  $("site-responsible").textContent = "Responsable: " + manager.name + " (" + manager.company + ")";
  show("context-empty");
  $("site-record").hidden = false;
}

async function pollTelemetry() {
  if (busy || telemetryRequest || document.hidden || !token || $("operation-panel").hidden || $("site-record").hidden) return;
  const current = selectedGateway;
  telemetryRequest = true;
  try {
    const status = await query(sitePath() + "/telemetry");
    if (!busy && token && selectedGateway === current) {
      renderTelemetry(status);
      if (!hasDeviceBindings) renderPublishedDevices(status);
    }
  } catch {
    if (!busy && token && selectedGateway === current) {
      $("telemetry-state").dataset.connected = "false";
      $("telemetry-state").textContent = "Estado sin confirmar";
    }
  } finally {
    telemetryRequest = false;
  }
}
setInterval(() => void pollTelemetry(), 30000);

const tabs = [$("operation-tab"), $("access-tab")];
function showTab(active) {
  for (const tab of tabs) {
    const selected = tab === active;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    $(tab.getAttribute("aria-controls")).hidden = !selected;
  }
  if (active === tabs[0]) void pollTelemetry();
}
for (const [index, tab] of tabs.entries()) {
  tab.addEventListener("click", () => showTab(tab));
  tab.addEventListener("keydown", event => {
    const target = { ArrowLeft: tabs[1 - index], ArrowRight: tabs[1 - index], Home: tabs[0], End: tabs[1] }[event.key];
    if (!target) return;
    event.preventDefault();
    showTab(target);
    target.focus();
  });
}

function feedback(message, error = false) {
  const target = document.querySelector("dialog[open] .dialog-feedback");
  if (!target) return false;
  target.textContent = message;
  target.hidden = !message;
  target.classList.toggle("is-error", error);
  return true;
}

async function run(message, action) {
  if (busy) return;
  const signingIn = !$("access").hidden;
  if (signingIn && !apiOrigin) return;
  busy = true;
  $("companies").disabled = $("managers").disabled = $("sites").disabled = true;
  const errorId = signingIn ? "login-error" : "error";
  show(errorId);
  if (signingIn) {
    $("login-submit").disabled = true;
    $("login-submit").textContent = message;
  } else if (!feedback(message)) show("status", message);
  try {
    show("status", await action() ?? "");
  } catch (error) {
    show("status");
    const message = error.message || "Ocurrió un error.";
    if (!feedback(message, true)) show(errorId, message);
    if (!signingIn && $("site-record").hidden && $("sites").value) {
      show("context-empty", "No pudimos abrir la ficha del local. Vuelve a seleccionarlo.");
    }
  } finally {
    $("companies").disabled = !$("companies").value;
    $("managers").disabled = !$("managers").value;
    $("sites").disabled = !sites.length;
    if (signingIn) {
      $("login-submit").disabled = false;
      $("login-submit").textContent = "Iniciar sesión";
    }
    busy = false;
  }
}

function form(id, message, submit) {
  $(id).addEventListener("submit", event => {
    event.preventDefault();
    void run(message, () => submit(new FormData(event.target), event.target));
  });
}

async function siteEvents(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let boundary;
    while ((boundary = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      if (!frame.startsWith("data: ")) continue;
      const event = JSON.parse(frame.slice(6));
      if (event.type === "error") throw new Error(event.message);
      if (event.type === "done") return event.result;
      if (!feedback(event.message)) show("status", event.message);
    }
  }
  throw new Error("Se interrumpió el alta. Vuelve a consultar los locales antes de repetirla.");
}

form("login", "Validando acceso…", async fields => {
  token = "";
  const session = await query("/admin/login", json({email: fields.get("email"), password: fields.get("password")}));
  token = session.token;
  try {
    await managers();
  } catch (error) {
    token = "";
    throw error;
  }
  $("login").elements.password.value = "";
  $("access").hidden = true;
  $("console").hidden = false;
  $("admin-header").hidden = false;
  showTab(tabs[0]);
});

$("logout").addEventListener("click", () => {
  if (busy) return;
  token = "";
  $("credential").value = "";
  $("console").hidden = true;
  $("access").hidden = false;
  $("admin-header").hidden = true;
  show("status");
  show("error");
});
form("new-manager", "Creando cuenta…", async (fields, element) => {
  const manager = await query("/admin/managers", json(Object.fromEntries(fields)));
  element.reset();
  $("manager-dialog").close();
  await managers(manager.id);
  return "Cuenta creada. Comparte la contraseña inicial por un canal privado.";
});
$("managers").addEventListener("change", () => void run("Buscando locales…", () => listSites()));
$("companies").addEventListener("change", () => void run("Buscando gerentes…", () => selectCompany()));
$("sites").addEventListener("change", () => void run("Abriendo local…", selectSite));
$("refresh").addEventListener("click", () => void run("Buscando lecturas…", refreshConnection));
form("schedule-form", "Guardando horario…", async fields => {
  const opens_at = fields.get("opens_at");
  const closes_at = fields.get("closes_at");
  if (opens_at === closes_at) throw new Error("La hora de apertura y la de cierre deben ser distintas.");
  const result = await query(sitePath() + "/operating-hours", json({ opens_at, closes_at }, "PUT"));
  renderSchedule(result.operating_hours);
  return "Horario del local actualizado.";
});
form("new-site", "Leyendo recibo y plano…", async (fields, element) => {
  if (!fields.get("plan_file").size) fields.delete("plan_file");
  const result = await siteEvents(await request(ownerPath(), { method: "POST", body: fields }));
  element.reset();
  $("site-dialog").close();
  await listSites(result.site.site_id);
  return "Local creado y asignado al gerente.";
});
for (const [button, dialog] of [["open-manager", "manager-dialog"], ["open-site", "site-dialog"]]) {
  const modal = $(dialog);
  $(button).addEventListener("click", () => {
    if (busy) return;
    if (dialog === "site-dialog") {
      const manager = managerRows.find(item => item.id === $("managers").value);
      if (!manager) return;
      $("new-site-owner").textContent = "Asignado a " + manager.name + " (" + manager.company + ")";
    }
    modal.showModal();
    feedback("");
  });
  modal.querySelector("[data-close]").addEventListener("click", () => { if (!busy) modal.close(); });
  modal.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
}
form("issue", "Generando credencial…", async () => {
  const gateway = await query(sitePath() + "/gateway", json({}));
  $("credential").value = gateway.credential;
  $("endpoint").value = apiOrigin + "/api/gateways/ingest";
  $("site-id").value = $("sites").value;
  $("connection-data").hidden = false;
  await refreshConnection();
  $("credential").select();
});
for (const [id, endpoint, message, result] of [
  ["invoice-form", "/invoices", "Leyendo recibo…", "Recibo guardado."],
  ["history-form", "/history", "Procesando el histórico del local…", "Histórico procesado."],
  ["plan-form", "/plan", "Leyendo el plano CAD…", "Plano CAD actualizado."],
]) {
  form(id, message, async (fields, element) => {
    await query(sitePath() + endpoint, { method: "POST", body: fields });
    element.reset();
    await refreshConnection();
    return result;
  });
}
