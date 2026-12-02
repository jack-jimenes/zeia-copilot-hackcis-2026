import { configuredApiOrigin } from "./api-config.js";

const $ = id => document.getElementById(id);
const localHost = ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
const apiOrigin = configuredApiOrigin || (localHost ? "http://127.0.0.1:8001" : "");
let token = "";
let selectedGateway = 0;
let busy = false;
let sites = [];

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
  options($("managers"), managers.map(row => [row.id, row.company + " · " + row.name]), "Sin gerentes", preferred);
  await listSites();
}

async function listSites(preferred) {
  const owner = $("managers").value;
  $("site-tools").hidden = !owner;
  $("no-manager").hidden = Boolean(owner);
  sites = owner ? (await query(ownerPath())).sites : [];
  options($("sites"), sites.map(site => [site.site_id, site.name]), "Sin locales asignados", preferred);
  await selectSite();
}

const localTime = new Intl.DateTimeFormat("es-PE", { timeZone: "America/Lima", dateStyle: "short", timeStyle: "short" });
async function refreshConnection() {
  const refresh = ++selectedGateway;
  if (!$("sites").value) return;
  const gateway = await query(sitePath() + "/gateway");
  if (refresh !== selectedGateway) return;
  const status = gateway.status;
  const mode = { simulated_gateway: "Gateway simulado", gateway: "Gateway del local", historical_replay: "Reproducción histórica" };
  const gatewayLabel = mode[status.source || gateway.mode] || "Pendiente de conexión";
  $("gateway-state").textContent = status.replay_finished ? "Reproducción finalizada · Septiembre cerrado" :
    gatewayLabel + (status.last_virtual_ts ? " · Último corte: " + localTime.format(new Date(status.last_virtual_ts)) : "");
  const site = sites.find(item => item.site_id === $("sites").value);
  $("replay").disabled = !site?.has_history || status.source === "historical_replay";
  const entries = Object.entries(gateway.devices || {});
  const list = $("device-list");
  list.replaceChildren();
  if (!entries.length) {
    list.textContent = "Los dispositivos aparecerán después de enviar su primera lectura.";
    return;
  }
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
  $("connection").hidden = !$("sites").value;
  $("history").hidden = !$("sites").value;
  await refreshConnection();
}

async function run(message, action) {
  if (busy) return;
  const signingIn = !$("access").hidden;
  if (signingIn && !apiOrigin) return;
  busy = true;
  $("managers").disabled = $("sites").disabled = true;
  const errorId = signingIn ? "login-error" : "error";
  show(errorId);
  if (signingIn) {
    $("login-submit").disabled = true;
    $("login-submit").textContent = message;
  } else show("status", message);
  try {
    show("status", await action() ?? "");
  } catch (error) {
    show("status");
    show(errorId, error.message || "Ocurrió un error.");
  } finally {
    $("managers").disabled = $("sites").disabled = false;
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
      show("status", event.message);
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
  await managers(manager.id);
  return "Cuenta creada. Comparte la contraseña inicial por un canal privado.";
});
$("managers").addEventListener("change", () => void run("Buscando locales…", () => listSites()));
$("sites").addEventListener("change", () => void run("Abriendo local…", selectSite));
$("refresh").addEventListener("click", () => void run("Buscando lecturas…", refreshConnection));
form("new-site", "Leyendo recibo y plano…", async (fields, element) => {
  if (!fields.get("plan_file").size) fields.delete("plan_file");
  const result = await siteEvents(await request(ownerPath(), { method: "POST", body: fields }));
  element.reset();
  await listSites(result.site.site_id);
  return "Local creado y asignado al gerente.";
});
form("issue", "Generando credencial…", async fields => {
  const gateway = await query(sitePath() + "/gateway", json({ simulated: fields.get("mode") === "simulated" }));
  $("credential").value = gateway.credential;
  $("endpoint").value = apiOrigin + "/api/gateways/ingest";
  $("site-id").value = $("sites").value;
  $("connection-data").hidden = false;
  await refreshConnection();
  $("credential").select();
});
form("invoice-form", "Leyendo recibo…", async (fields, element) => {
  await query(sitePath() + "/invoices", { method: "POST", body: fields });
  element.reset();
  return "Recibo guardado.";
});
form("history-form", "Procesando el histórico del local…", async (fields, element) => {
  await query(sitePath() + "/history", { method: "POST", body: fields });
  const selected = $("sites").value;
  element.reset();
  await listSites(selected);
  return "Histórico procesado.";
});
$("replay").addEventListener("click", () => void run("Preparando reproducción…", async () => {
  await query(sitePath() + "/replay", json({}));
  await refreshConnection();
  return "Reproducción iniciada. Se detendrá al cierre de septiembre.";
}));
