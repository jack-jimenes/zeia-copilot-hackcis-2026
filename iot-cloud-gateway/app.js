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
let savedHours = null;
const toastTimers = new Map();
let replayConfigured = false;

function show(id, message = "") {
  $(id).textContent = message;
  $(id).hidden = !message;
}

function toast(id, message = "", duration = 0) {
  window.clearTimeout(toastTimers.get(id));
  toastTimers.delete(id);
  show(id, message);
  if (message && duration) {
    toastTimers.set(id, window.setTimeout(() => toast(id), duration));
  }
}

if (!apiOrigin) {
  $("login-submit").disabled = true;
  show("login-error", "El acceso aún no está habilitado. Comunícate con el administrador de ZEIA.");
} else {
  const button = $("login-demo");
  button.hidden = false;
  button.addEventListener("click", () => {
    if (busy) return;
    const { email, password } = $("login").elements;
    email.value = "zeia@gmail.com";
    password.value = "zeia2026";
    show("login-error");
    $("login-submit").focus();
  });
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
const ownerPath = () => "/admin/managers/" + encodeURIComponent($("companies").value) + "/sites";
const sitePath = () => ownerPath() + "/" + encodeURIComponent($("sites").value);

function options(select, entries, placeholder, preferred = select.value) {
  select.replaceChildren(...entries.map(([value, label]) => new Option(label, value)));
  if (!entries.length) select.add(new Option(placeholder, ""));
  if (entries.some(([value]) => value === preferred)) select.value = preferred;
}

function companyOptions() {
  const counts = new Map();
  for (const { company } of managerRows) counts.set(company, (counts.get(company) ?? 0) + 1);
  return [...managerRows].sort((a, b) => a.company.localeCompare(b.company, "es")).map(({ id, company, name }) =>
    [id, counts.get(company) > 1 ? `${company} · ${name}` : company]);
}

async function managers(preferred = $("companies").value, preferredSite = $("sites").value) {
  const { managers } = await query("/admin/managers");
  managerRows = managers;
  const companies = [...new Set(managers.map(row => row.company))].sort((a, b) => a.localeCompare(b, "es"));
  options($("companies"), companyOptions(), "Sin empresas", preferred);
  $("known-companies").replaceChildren(...companies.map(name => new Option(name, name)));
  renderAssignments();
  await selectCompany(preferredSite);
}

async function selectCompany(preferredSite) {
  const owner = $("companies").value;
  $("context-manager-name").textContent = managerRows.find(row => row.id === owner)?.name ?? "Sin gerente asignado";
  $("site-record").hidden = true;
  show("context-empty", owner ? "Cargando locales…" : "Agrega un gerente para asignarle un local.");
  ++selectedGateway;
  sites = owner ? (await query(ownerPath())).sites : [];
  options($("sites"), sites.map(site => [site.site_id, site.name]), "Sin locales asignados", preferredSite);
  await selectSite();
}

function action(label, className, click) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.textContent = label;
  button.addEventListener("click", click);
  return button;
}

function openSite(owner) {
  if (busy || !managerRows.length) return;
  options($("site-company"), companyOptions(), "Selecciona una empresa", owner);
  renderSiteManager();
  $("site-dialog").showModal();
  feedback("");
}

function renderSiteManager() {
  const owner = $("site-company").value;
  $("site-manager-name").textContent = managerRows.find(row => row.id === owner)?.name ?? "";
}

function openEdit(manager) {
  if (busy) return;
  const fields = $("edit-manager").elements;
  for (const key of ["id", "company", "name", "email"]) fields[key].value = manager[key];
  fields.access_enabled.value = String(manager.access_enabled !== false);
  $("edit-dialog").showModal();
  feedback("");
}

function goToOperation(manager, site) {
  void run("Abriendo local…", async () => {
    $("companies").value = manager.id;
    showTab(tabs[0]);
    await selectCompany(site.site_id);
    $("site-title").focus();
  });
}

function renderAssignments() {
  const rows = $("assignment-rows");
  $("open-site").disabled = !managerRows.length;
  rows.replaceChildren(...managerRows.map(manager => {
    const assigned = manager.sites ?? [];
    const row = document.createElement("tr");
    const company = row.insertCell();
    company.className = "company-cell";
    company.textContent = manager.company;
    const representative = row.insertCell();
    representative.className = "manager-contact";
    representative.dataset.label = "Gerente";
    const name = document.createElement("strong");
    name.textContent = manager.name;
    const email = document.createElement("span");
    email.textContent = manager.email;
    representative.append(name, email);
    if (manager.access_enabled === false) {
      const suspended = document.createElement("span");
      suspended.className = "state-chip";
      suspended.dataset.state = "pending";
      suspended.textContent = "Acceso suspendido";
      representative.append(suspended);
    }
    const locations = document.createElement("div");
    locations.className = "site-chips";
    for (const site of assigned) {
      const chip = action(site.name, "site-chip", () => goToOperation(manager, site));
      chip.setAttribute("aria-label", "Ir a Operación de " + site.name);
      locations.append(chip);
    }
    locations.append(action("+ Sede", "table-action", () => openSite(manager.id)));
    const sitesCell = row.insertCell();
    sitesCell.dataset.label = "Locales";
    sitesCell.append(locations);
    const actions = document.createElement("div");
    actions.className = "row-actions";
    if (assigned.length) {
      const site = assigned.find(site => site.site_id === $("sites").value) ?? assigned[0];
      const link = action("Ir a Operación →", "table-action", () => goToOperation(manager, site));
      link.setAttribute("aria-label", "Ir a Operación de " + site.name);
      actions.append(link);
    }
    actions.append(action("Editar acceso", "table-action", () => openEdit(manager)));
    const actionsCell = row.insertCell();
    actionsCell.dataset.label = "Acciones";
    actionsCell.append(actions);
    return row;
  }));
  if (!managerRows.length) {
    const cell = rows.insertRow().insertCell();
    cell.colSpan = 4;
    cell.textContent = "Agrega un gerente y su empresa para asignarle un local.";
  }
}

const localTime = new Intl.DateTimeFormat("es-PE", {
  timeZone: "America/Lima", dateStyle: "short", timeStyle: "short", hourCycle: "h23",
});
const telemetryClock = new Intl.DateTimeFormat("es-PE", {
  timeZone: "America/Lima", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const localMonth = new Intl.DateTimeFormat("es-PE", { timeZone: "UTC", month: "short", year: "numeric" });
const soles = new Intl.NumberFormat("es-PE", { style: "currency", currency: "PEN" });
const monthList = months => months.map(month => localMonth.format(new Date(month + "-01T00:00:00Z"))).join(" · ");

function renderDocuments({ plan_extension: extension, history_months: months, invoice_months: invoices }) {
  const replacePlan = $("plan-replace");
  if (replacePlan.hidden || !extension) $("plan-upload-panel").open = !extension;
  replacePlan.hidden = !extension;
  $("plan-state").textContent = extension ? `Plano guardado (${extension.toUpperCase()})` : "Sin plano cargado · DWG o DXF";
  $("plan-submit").textContent = extension ? "Guardar nuevo plano" : "Subir plano";
  $("history-summary").hidden = !months.length;
  $("history-state").textContent = monthList(months);
  const expected = [...new Set([...months, ...invoices])].sort();
  const loaded = expected.filter(month => invoices.includes(month)).length;
  const progress = $("invoice-progress");
  progress.hidden = !expected.length;
  progress.replaceChildren();
  if (expected.length) {
    const count = document.createElement("strong");
    count.textContent = `${loaded} de ${expected.length}`;
    const meter = document.createElement("span");
    meter.className = "invoice-meter";
    meter.style.setProperty("--fill", `${(loaded / expected.length) * 100}%`);
    progress.append(count, " recibos cargados", meter);
  }
  const list = $("invoice-list");
  list.replaceChildren(...expected.map(month => {
    const row = document.createElement("li");
    const ready = invoices.includes(month);
    row.dataset.state = ready ? "ready" : "pending";
    const label = document.createElement("strong");
    label.textContent = monthList([month]);
    const state = document.createElement("span");
    state.className = "state-chip";
    state.dataset.state = ready ? "ready" : "pending";
    state.textContent = ready ? "Cargado" : "Pendiente";
    row.append(label, state);
    return row;
  }));
  if (!expected.length) {
    const row = document.createElement("li");
    row.textContent = "Todavía no hay recibos para este local.";
    list.append(row);
  }
}

function readingAge(timestamp) {
  if (!Number.isFinite(timestamp)) return "";
  const minutes = Math.max(0, Math.floor((Date.now() - timestamp) / 60000));
  if (minutes >= 1440) return `hace ${Math.floor(minutes / 1440)} d`;
  if (minutes >= 60) return `hace ${Math.floor(minutes / 60)} h`;
  return minutes ? `hace ${minutes} min` : "hace menos de 1 min";
}

function renderTelemetry(status) {
  const timestamp = Date.parse(status.received_at ?? "");
  const age = readingAge(timestamp);
  const state = $("telemetry-state");
  state.dataset.connected = String(Boolean(status.is_live));
  if (status.is_live) state.textContent = "Conectado";
  else if (age) state.textContent = "Sin señal reciente";
  else if (status.dataset_linked) state.textContent = "Esperando lecturas";
  else state.textContent = "Sin telemetría vinculada";
  const points = status.matched_circuits ?? 0;
  show("telemetry-points", `${points} ${points === 1 ? "punto de medición" : "puntos de medición"}`);
  $("telemetry-time").textContent = age ? telemetryClock.format(timestamp) : "—";
  $("telemetry-age").textContent = age || "Pendiente";
  $("link-telemetry").hidden = Boolean(replayConfigured || status.dataset_linked || status.is_live);
  const demand = Number(status.demand_kw);
  $("telemetry-demand").textContent = Number.isFinite(demand) && (status.is_live || age) ? `${kilowatts.format(demand)} kW` : "—";
  $("telemetry-cost").textContent = status.is_live && Number.isFinite(status.estimated_hourly_pen)
    ? `${soles.format(status.estimated_hourly_pen)}/h` : "—";
}

const kilowatts = new Intl.NumberFormat("es-PE", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const CATEGORIES = [
  [/^climatizaci/i, "hvac"], [/^iluminaci/i, "light"], [/^tomacorriente/i, "outlets"],
  [/^fuerza|^bomba/i, "power"], [/^servicios/i, "services"], [/^seguridad|emergencia/i, "security"],
];
const categoryOf = name => CATEGORIES.find(([pattern]) => pattern.test(name ?? ""))?.[1] ?? "other";
const splitName = reading => {
  const name = reading.friendly_name || reading.circuit_code || "Punto de medición";
  const [area, ...rest] = name.split(" · ");
  return rest.length ? { area, label: rest.join(" · ") } : { area: "", label: name };
};

function meterRow(reading, scale, received) {
  const { area, label } = splitName(reading);
  const kw = Math.max(0, Number(reading.active_kw) || 0);
  const item = document.createElement("div");
  item.className = "published-device";
  item.dataset.category = categoryOf(reading.friendly_name);
  item.dataset.idle = String(kw < .05);
  const name = document.createElement("strong");
  name.textContent = label;
  if (reading.circuit_code) name.title = reading.circuit_code;
  const meta = document.createElement("span");
  const age = readingAge(Date.parse(reading.received_at ?? received ?? ""));
  meta.textContent = [area, age ? `lectura ${age}` : ""].filter(Boolean).join(" · ") || "Hora de lectura no disponible";
  const value = document.createElement("b");
  value.textContent = `${kilowatts.format(kw)} kW`;
  const bar = document.createElement("i");
  bar.setAttribute("aria-hidden", "true");
  bar.style.setProperty("--fill", `${scale > 0 ? Math.max(2, (kw / scale) * 100) : 0}%`);
  item.append(name, value, meta, bar);
  return item;
}

function renderMains(mains, total) {
  const box = $("telemetry-mains");
  box.hidden = !mains.length || !(total > 0);
  if (box.hidden) return;
  const bar = box.querySelector(".mains-bar");
  const legend = box.querySelector(".mains-legend");
  const sorted = [...mains].sort((a, b) => b.active_kw - a.active_kw);
  bar.replaceChildren(...sorted.map((reading, index) => {
    const part = document.createElement("span");
    part.dataset.tone = String(index % 4);
    part.style.flexGrow = String(Math.max(0, reading.active_kw));
    return part;
  }));
  legend.replaceChildren(...sorted.map((reading, index) => {
    const row = document.createElement("li");
    row.dataset.tone = String(index % 4);
    const code = document.createElement("strong");
    code.textContent = reading.circuit_code || splitName(reading).label;
    const share = document.createElement("span");
    const kw = Math.max(0, reading.active_kw);
    share.textContent = `${kilowatts.format(kw)} kW · ${Math.round((kw / total) * 100)} %`;
    row.append(code, share);
    return row;
  }));
}

function renderPublishedDevices(status) {
  const list = $("device-list");
  const overflow = $("device-overflow");
  const readings = (status.latest_readings ?? []).flatMap(floor => floor.readings);
  const mains = readings.filter(reading => reading.included_in_total);
  const meters = readings.filter(reading => !reading.included_in_total)
    .sort((a, b) => (b.active_kw ?? 0) - (a.active_kw ?? 0));
  renderMains(mains, mains.reduce((sum, reading) => sum + Math.max(0, reading.active_kw ?? 0), 0));
  const scale = Math.max(0, ...meters.map(reading => reading.active_kw ?? 0));
  const items = meters.map(reading => meterRow(reading, scale, status.received_at));
  const previewSize = 6;
  list.replaceChildren(...items.slice(0, previewSize));
  $("device-overflow-list").replaceChildren(...items.slice(previewSize));
  overflow.hidden = items.length <= previewSize;
  if (overflow.hidden) overflow.open = false;
  $("device-overflow-label").textContent = `Ver los ${items.length} submedidores`;
  if (!items.length) list.textContent = "Los puntos de medición aparecerán cuando se reciban las primeras lecturas.";
}

function renderSchedule(hours, editing = false) {
  savedHours = hours;
  const { opens_at: opens = "", closes_at: closes = "" } = hours ?? {};
  const hasSchedule = Boolean(opens && closes);
  const showEditor = editing || !hasSchedule;
  const form = $("schedule-form");
  form.elements.opens_at.value = opens;
  form.elements.closes_at.value = closes;
  form.hidden = !showEditor;
  $("schedule-cancel").hidden = !hasSchedule;
  $("schedule-edit").hidden = showEditor;
  $("schedule-hours").hidden = showEditor;
  $("schedule-open").textContent = opens;
  $("schedule-close").textContent = closes;
  $("schedule-next-day").hidden = !hasSchedule || closes >= opens;
}

async function refreshConnection({ includeSchedule = false } = {}) {
  const refresh = ++selectedGateway;
  if (!$("sites").value) return;
  const gateway = await query(sitePath() + "/gateway");
  if (refresh !== selectedGateway) return;
  renderDocuments(gateway.documents);
  replayConfigured = gateway.replay?.source === "historical_replay";
  renderTelemetry(gateway.status);
  $("telemetry-interval").textContent = `${gateway.interval_minutes ?? 15} min`;
  if (includeSchedule) renderSchedule(gateway.operating_hours);
  const entries = Object.entries(gateway.devices || {});
  hasDeviceBindings = entries.length > 0 && !gateway.status.dataset_linked &&
    (gateway.status.source !== "historical_gateway" || gateway.mode === "gateway");
  const list = $("device-list");
  if (!hasDeviceBindings) {
    renderPublishedDevices(gateway.status);
    return;
  }
  $("device-overflow").hidden = true;
  $("device-overflow").open = false;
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
  $("site-record").hidden = true;
  $("device-overflow").open = false;
  const site = sites.find(item => item.site_id === $("sites").value);
  const manager = managerRows.find(item => item.id === $("companies").value);
  $("sites").disabled = !sites.length;
  if (!site || !manager) {
    show("context-empty", manager ? "Este gerente aún no tiene locales asignados." : "Agrega un gerente para asignarle un local.");
    return;
  }
  show("context-empty", "Cargando ficha del local…");
  for (const id of ["plan-form", "invoice-form"]) $(id).reset();
  $("plan-upload-panel").open = false;
  $("invoice-results").replaceChildren();
  await refreshConnection({ includeSchedule: true });
  $("site-title").textContent = site.name;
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
  else renderAssignments();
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
  $("companies").disabled = $("sites").disabled = true;
  toast("status");
  toast("error");
  if (signingIn) {
    show("login-error");
    $("login-submit").disabled = true;
    $("login-demo").disabled = true;
    $("login-submit").textContent = message;
  } else if (!feedback(message)) toast("status", message);
  try {
    toast("status", await action() ?? "", 5000);
  } catch (error) {
    toast("status");
    const message = error.message || "Ocurrió un error.";
    if (signingIn) show("login-error", message);
    else if (!feedback(message, true)) toast("error", message, 8000);
    if (!signingIn && $("site-record").hidden && $("sites").value) {
      show("context-empty", "No pudimos abrir la ficha del local. Vuelve a seleccionarlo.");
    }
  } finally {
    $("companies").disabled = !$("companies").value;
    $("sites").disabled = !sites.length;
    if (signingIn) {
      $("login-submit").disabled = false;
      $("login-demo").disabled = false;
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
      if (!feedback(event.message)) toast("status", event.message);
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
  $("admin-name").textContent = session.user?.name || "Administrador";
  $("access").hidden = true;
  $("console").hidden = false;
  $("admin-header").hidden = false;
  showTab(tabs[0]);
  tabs[0].focus();
});

const profile = $("admin-profile");
profile.addEventListener("keydown", event => {
  if (event.key !== "Escape" || !profile.open) return;
  event.preventDefault();
  profile.open = false;
  $("admin-profile-trigger").focus();
});
profile.addEventListener("focusout", event => {
  if (event.relatedTarget && !profile.contains(event.relatedTarget)) profile.open = false;
});
profile.addEventListener("click", event => {
  if (!(event.target instanceof Element) || !event.target.closest(".admin-profile-options a")) return;
  profile.open = false;
  $("admin-profile-trigger").focus();
});
document.addEventListener("click", event => {
  if (profile.open && !profile.contains(event.target)) profile.open = false;
});
$("logout").addEventListener("click", () => {
  if (busy) return;
  token = "";
  profile.open = false;
  $("console").hidden = true;
  $("access").hidden = false;
  $("admin-header").hidden = true;
  toast("status");
  toast("error");
  $("login").elements.email.focus();
});
form("new-manager", "Creando cuenta…", async (fields, element) => {
  const manager = await query("/admin/managers", json(Object.fromEntries(fields)));
  element.reset();
  $("manager-dialog").close();
  await managers(manager.id);
  return "Cuenta creada. Comparte la contraseña inicial por un canal privado.";
});
$("companies").addEventListener("change", () => void run("Buscando locales…", () => selectCompany()));
$("sites").addEventListener("change", () => void run("Abriendo local…", selectSite));
$("refresh").addEventListener("click", () => void run("Buscando lecturas…", refreshConnection));
$("link-telemetry").addEventListener("click", () => void run("Vinculando flujo…", async () => {
  await query(sitePath() + "/telemetry", { method: "PUT" });
  await refreshConnection();
  return "Flujo de telemetría vinculado.";
}));
$("schedule-edit").addEventListener("click", () => {
  if (busy) return;
  renderSchedule(savedHours, true);
  $("schedule-form").elements.opens_at.focus();
});
$("schedule-cancel").addEventListener("click", () => {
  if (busy) return;
  renderSchedule(savedHours);
  $("schedule-edit").focus();
});
form("schedule-form", "Guardando horario…", async fields => {
  const opens_at = fields.get("opens_at");
  const closes_at = fields.get("closes_at");
  if (opens_at === closes_at) throw new Error("La hora de apertura y la de cierre deben ser distintas.");
  const result = await query(sitePath() + "/operating-hours", json({ opens_at, closes_at }, "PUT"));
  renderSchedule(result.operating_hours);
  $("schedule-edit").focus();
  return "Horario del local actualizado.";
});
form("new-site", "Leyendo recibo y plano…", async (fields, element) => {
  const owner = fields.get("owner_id");
  fields.delete("owner_id");
  if (!fields.get("plan_file").size) fields.delete("plan_file");
  const result = await siteEvents(await request("/admin/managers/" + encodeURIComponent(owner) + "/sites", { method: "POST", body: fields }));
  element.reset();
  $("site-dialog").close();
  await managers(owner, result.site.site_id);
  return "Local creado y asignado al gerente.";
});
form("edit-manager", "Guardando acceso…", async fields => {
  const { id, access_enabled, ...manager } = Object.fromEntries(fields);
  await query("/admin/managers/" + encodeURIComponent(id), json({ ...manager, access_enabled: access_enabled === "true" }, "PUT"));
  $("edit-dialog").close();
  await managers();
  return access_enabled === "true" ? "Acceso actualizado." : "Acceso suspendido.";
});
$("open-manager").addEventListener("click", () => {
  if (busy) return;
  $("manager-dialog").showModal();
  feedback("");
});
$("open-site").addEventListener("click", () => openSite($("companies").value));
$("site-company").addEventListener("change", renderSiteManager);
for (const dialog of ["manager-dialog", "site-dialog", "edit-dialog"]) {
  const modal = $(dialog);
  modal.querySelector("[data-close]").addEventListener("click", () => { if (!busy) modal.close(); });
  modal.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
}
form("plan-form", "Leyendo el plano CAD…", async (fields, element) => {
  await query(sitePath() + "/plan", { method: "POST", body: fields });
  element.reset();
  await refreshConnection();
  $("plan-upload-panel").open = false;
  $("plan-replace").focus();
  return "Plano CAD guardado.";
});

form("invoice-form", "Leyendo recibos Kallpa…", async (fields, element) => {
  const files = fields.getAll("files");
  const list = $("invoice-results");
  list.replaceChildren();
  const owner = $("companies").value;
  let saved = 0;
  for (let index = 0; index < files.length; index += 20) {
    const body = new FormData();
    for (const file of files.slice(index, index + 20)) body.append("files", file);
    const { results } = await query(`/admin/managers/${encodeURIComponent(owner)}/invoices`, { method: "POST", body });
    for (const result of results) {
      if (result.status === "saved") saved++;
      const row = document.createElement("li");
      row.textContent = [result.filename, result.site_name, result.month, result.message].filter(Boolean).join(" · ");
      list.append(row);
    }
  }
  if (saved === files.length) element.reset();
  await refreshConnection();
  return `${saved} de ${files.length} recibos guardados.`;
});
