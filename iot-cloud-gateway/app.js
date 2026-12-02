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

async function refreshAiUsage(model) {
  const info = await query("/admin/ai", model ? json({ model }, "PUT") : undefined);
  const count = value => value.toLocaleString("es-PE");
  options($("ai-model"), Object.entries(info.models).map(([id, spec]) =>
    [id, spec.label + " · US$ " + spec.input + " entrada / " + spec.output + " salida por millón"]), "", info.model);
  $("ai-model").disabled = !info.enabled;
  show("ai-usage", (info.enabled ? "" : "Agente Gemini desactivado. ") +
    count(info.tokens) + " tokens usados en " + count(info.calls) + " consultas el " + info.date +
    " · " + count(info.local_remaining) + " de " + count(info.local_limit) + " tokens disponibles en el límite diario de ZEIA" +
    " · Costo estimado US$ " + info.estimated_usd.toFixed(6));
}

$("ai-settings").addEventListener("toggle", () => {
  if ($("ai-settings").open && token) void run("Buscando consumo de IA…", () => refreshAiUsage());
});
$("ai-refresh").addEventListener("click", () => void run("Buscando consumo de IA…", () => refreshAiUsage()));
$("ai-model").addEventListener("change", () => void run("Guardando modelo…", () => refreshAiUsage($("ai-model").value)));
$("ai-check").addEventListener("click", () => void run("Probando la conexión de Gemini…", async () => {
  const result = await query("/admin/ai/check", { method: "POST" });
  const messages = {
    configuration: "La generación de Gemini está desactivada o falta configurar su clave en Railway.",
    credentials: "Google rechazó la credencial o el acceso del proyecto. Revisa la clave en Railway y sus permisos en Google.",
    billing: "Google rechazó la solicitud por facturación. Revisa los créditos del proyecto en AI Studio.",
    provider_quota: "Google alcanzó la cuota del proyecto. Revisa los límites en AI Studio.",
    budget: "La consulta supera el presupuesto restante de ZEIA para hoy.",
    unavailable: "Gemini está temporalmente indisponible.",
    invalid_response: "Gemini respondió con un formato que ZEIA no pudo usar.",
    storage: "ZEIA no pudo leer o registrar su presupuesto.",
    request: "Gemini rechazó la solicitud de prueba.",
  };
  show("ai-check-result", result.status === "ready"
    ? "Conexión verificada con " + result.model + "."
    : (messages[result.status] || "No se pudo verificar Gemini.")
      + (typeof result.code === "number" ? " Código de Google " + result.code + "." : ""));
  if (result.status === "ready") await refreshAiUsage();
}));
$("ai-sol").addEventListener("click", () => void run("Consultando saldo Sol…", async () => {
  const result = await query("/admin/ai/sol");
  show("ai-sol-balance", result.available && typeof result.characters_remaining === "number"
    ? result.characters_remaining.toLocaleString("es-PE") + " caracteres disponibles en Sol"
    : "Sol no devolvió un saldo.");
}));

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
    row.insertCell().textContent = manager.company;
    const representative = row.insertCell();
    representative.className = "manager-contact";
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
    row.insertCell().append(locations);
    const actions = document.createElement("div");
    actions.className = "row-actions";
    if (assigned.length) {
      const site = assigned.find(site => site.site_id === $("sites").value) ?? assigned[0];
      const link = action("Ir a Operación →", "table-action", () => goToOperation(manager, site));
      link.setAttribute("aria-label", "Ir a Operación de " + site.name);
      actions.append(link);
    }
    actions.append(action("Editar acceso", "table-action", () => openEdit(manager)));
    row.insertCell().append(actions);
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
  if (status.is_live) state.textContent = `Telemetría IoT activa · ${points} ${points === 1 ? "punto conectado" : "puntos conectados"}`;
  else if (status.dataset_linked) state.textContent = mins === null ? "Flujo vinculado · esperando lecturas" : "Flujo vinculado · sin señal reciente";
  else state.textContent = "Sin telemetría vinculada";
  $("telemetry-age").textContent = "Última lectura: " + (mins === null ? "pendiente" : `hace ${mins} min`);
  $("link-telemetry").hidden = Boolean(replayConfigured || status.dataset_linked || status.is_live);
  show("telemetry-spend", status.is_live && Number.isFinite(status.estimated_hourly_pen)
    ? `Costo estimado del corte · ${soles.format(status.estimated_hourly_pen)}/h` : "");
}

function renderReplay(status, available = true, hasSeptember = true) {
  replayConfigured = status?.source === "historical_replay";
  $("replay-controls").hidden = !available;
  if (!available) {
    $("replay-state").textContent = "La sede usa publicación histórica automática.";
    return;
  }
  const paused = Boolean(status?.replay_paused);
  const finished = Boolean(status?.replay_finished);
  $("replay-state").textContent = replayConfigured
    ? `${finished ? "Finalizada" : paused ? "En pausa" : "Reproduciendo"} · ${localTime.format(new Date(status.last_virtual_ts ?? status.replay_as_of))} · ${status.blocks_received} cortes`
    : hasSeptember ? "Preparada para iniciar desde el 1 de septiembre." : "El histórico aún no incluye septiembre.";
  $("replay-start").disabled = replayConfigured || !hasSeptember;
  $("replay-pause").disabled = !replayConfigured || paused || finished;
  $("replay-resume").disabled = !replayConfigured || !paused || finished;
  $("replay-step").disabled = !replayConfigured || finished;
  $("replay-reset").disabled = !replayConfigured;
  $("replay-speed").disabled = !replayConfigured || finished;
  $("replay-speed").value = String(status?.replay_speed ?? 1);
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
  renderReplay(gateway.replay, gateway.replay_available, gateway.documents.history_months.includes("2026-09"));
  renderTelemetry(gateway.status);
  $("telemetry-interval").textContent = `Intervalo de corte: ${gateway.interval_minutes ?? 15} min`;
  if (includeSchedule) renderSchedule(gateway.operating_hours);
  const entries = Object.entries(gateway.devices || {});
  hasDeviceBindings = entries.length > 0 && !gateway.status.dataset_linked &&
    (gateway.status.source !== "historical_gateway" || gateway.mode === "gateway");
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
  $("site-record").hidden = true;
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
setInterval(async () => {
  if (busy || !replayConfigured || !token || document.hidden || $("site-record").hidden) return;
  const current = selectedGateway;
  try {
    const status = await query(sitePath() + "/replay");
    if (!busy && selectedGateway === current) renderReplay(status);
  } catch {
    if (!busy && selectedGateway === current) $("replay-state").textContent = "Estado de reproducción sin confirmar.";
  }
}, 3000);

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
  const selectedSite = fields.has("confirm_site") ? $("sites").value : null;
  let saved = 0;
  for (let index = 0; index < files.length; index += 20) {
    const body = new FormData();
    for (const file of files.slice(index, index + 20)) body.append("files", file);
    if (selectedSite) body.append("selected_site", selectedSite);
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

$("replay-start").addEventListener("click", () => void run("Iniciando reproducción…", async () => {
  await query(sitePath() + "/replay", { method: "POST" });
  await refreshConnection();
}));
function controlReplay(action, speed) {
  void run("Actualizando reproducción…", async () => {
    renderReplay(await query(sitePath() + "/replay", json({ action, speed }, "PUT")));
  });
}
for (const action of ["pause", "resume", "step", "reset"]) {
  $("replay-" + action).addEventListener("click", () => controlReplay(action));
}
$("replay-speed").addEventListener("change", event => controlReplay("speed", Number(event.target.value)));
