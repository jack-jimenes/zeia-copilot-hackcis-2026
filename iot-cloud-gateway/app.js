const BLOCK_MS = 15 * 60_000;
const MAX_FILE_SIZE = 5 * 1024 * 1024;
const ACTIVE_SCALE = { mw: 1000, kw: 1, w: 0.001 };
const REACTIVE_SCALE = { mvar: 1000, kvar: 1, var: 0.001 };
const FEEDER_ALIASES = {
  tgtr2tfaa: "tgtr2", tfaa: "tgtr2", llavegeneraltgtr1: "tgtr1", llavegeneraltgetr1: "tgetr1",
};

function normalize(value) {
  return String(value ?? "").toLowerCase().normalize("NFD").replace(/[^a-z0-9]/g, "");
}

function readCsv(text) {
  const input = text.replace(/^\uFEFF/, "").trimStart();
  const header = input.split(/\r?\n/, 1)[0];
  const delimiter = [",", ";", "\t"].find(separator => header.includes(separator));
  if (!delimiter) throw new Error("Selecciona un CSV con encabezados y lecturas.");
  const rows = [];
  let row = [], value = "", quoted = false;
  for (let i = 0; i < input.length; i++) {
    const ch = input[i];
    if (ch === '"' && (quoted || !value)) {
      if (quoted && input[i + 1] === '"') { value += '"'; i++; }
      else quoted = !quoted;
    } else if (!quoted && (ch === delimiter || ch === "\n" || ch === "\r")) {
      row.push(value);
      value = "";
      if (ch !== delimiter) {
        if (row.some(item => item.trim())) rows.push(row);
        row = [];
        if (ch === "\r" && input[i + 1] === "\n") i++;
      }
    } else {
      value += ch;
    }
  }
  if (quoted) throw new Error("Hay una celda entre comillas que quedó abierta.");
  if (value || row.length) rows.push([...row, value]);
  return rows;
}

function timestamp(value) {
  const stamp = value?.trim().replace(/^(\d{2})\/(\d{2})\/(\d{4})/, "$3-$2-$1").replace(/\s+/, "T");
  const parsed = /^(20\d{2})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$/i.exec(stamp ?? "");
  if (!parsed) return NaN;
  const [, year, month, day, hour, minute, second, offset] = parsed;
  const dayOfMonth = new Date(Date.UTC(+year, +month, 0)).getUTCDate();
  if (+month < 1 || +month > 12 || +day < 1 || +day > dayOfMonth || +hour > 23 || +minute > 59 || +(second ?? 0) > 59) return NaN;
  return Date.parse(offset ? stamp : `${stamp}-05:00`);
}

function power(value, explicitUnit, defaultUnit, scaling) {
  const parsed = /^([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:e[+-]?\d+)?)\s*([a-z]+)?$/i.exec(value?.trim() ?? "");
  if (!parsed) return null;
  const multiplier = scaling[explicitUnit?.trim().toLowerCase() || parsed[2]?.toLowerCase() || defaultUnit];
  const converted = Number(parsed[1].replace(",", ".")) * multiplier;
  return Number.isFinite(converted) && Math.abs(converted) <= 10_000_000 ? converted : null;
}

function circuitAliases(circuits) {
  const aliases = new Map();
  const standard = new Map();
  for (const item of circuits) {
    const key = item.normalized_code;
    const canonical = FEEDER_ALIASES[key] ?? key;
    if (!standard.has(canonical) || canonical === key) standard.set(canonical, item.raw_code);
    const label = normalize(item.friendly_name);
    if (label && !aliases.has(label)) aliases.set(label, canonical);
    aliases.set(normalize(item.raw_code), canonical);
    aliases.set(key, canonical);
  }
  for (const [alias, canonical] of Object.entries(FEEDER_ALIASES)) {
    if (standard.has(canonical)) aliases.set(alias, canonical);
  }
  for (const code of standard.keys()) aliases.set(code, code);
  return point => {
    const board = /^tablero\s+([a-z]+\s*[-–]\s*[a-z0-9]+)/i.exec(point?.trim() ?? "");
    return standard.get(aliases.get(normalize(point)) ?? aliases.get(normalize(board?.[1])));
  };
}

export function parseTelemetry(text, circuits) {
  const [head, ...rows] = readCsv(text);
  const headers = (head ?? []).map(normalize);
  const col = (...names) => {
    for (const name of names) if (headers.includes(name)) return headers.indexOf(name);
    return -1;
  };
  const dateTime = col("timestamp", "virtualtimestamp", "fechahora", "fechayhora", "ts", "datetime");
  const date = col("fecha", "date");
  const time = col("hora", "time");
  const point = col("puntodemedicion", "circuitcode", "circuito", "circuit", "medidor", "circuitid", "tablero");
  const active = col("activekwormw", "potenciaactivatotal", "potenciaactivakw", "potenciaactivamw",
    "potenciaactivaw", "potenciaactiva", "activepowerkw", "activepowermw", "kw", "mw", "w");
  const reactive = col("reactivekvar", "potenciareactivatotal", "potenciareactivakvar", "potenciareactivavar", "kvar", "var");
  const activeUnit = col("unit", "unidad", "unidadactiva", "activeunit", "unidadpotenciaactiva");
  const reactiveUnit = col("unidadreactiva", "reactiveunit", "unidadpotenciareactiva");
  const device = col("dispositivo", "device");
  if ((dateTime < 0 && (date < 0 || time < 0)) || point < 0 || active < 0) {
    throw new Error("El CSV debe incluir fecha, hora, equipo o medidor y potencia activa.");
  }

  const lookup = circuitAliases(circuits);
  const groups = new Map();
  const realFormat = device >= 0 && headers[active] === "potenciaactivatotal";
  for (const row of rows) {
    const stamp = timestamp(dateTime >= 0 ? row[dateTime] : `${row[date]}T${row[time]}`);
    const code = lookup(row[point]);
    if (!Number.isFinite(stamp) || !code) continue;
    const highCapacity = row[device]?.toUpperCase().includes("4000A");
    const aDefault = realFormat ? (highCapacity ? "mw" : "kw")
      : headers[active].endsWith("mw") ? "mw" : /(^w$|[^k]w$)/.test(headers[active]) ? "w" : "kw";
    const rDefault = realFormat ? (highCapacity ? "kvar" : "var")
      : headers[reactive]?.endsWith("kvar") ? "kvar" : headers[reactive]?.endsWith("var") ? "var" : "kvar";
    const kw = power(row[active], row[activeUnit], aDefault, ACTIVE_SCALE);
    if (kw === null || kw < 0) continue;
    const kvar = power(row[reactive], row[reactiveUnit], rDefault, REACTIVE_SCALE);
    const bucket = Math.floor(stamp / BLOCK_MS) * BLOCK_MS;
    if (!groups.has(bucket)) groups.set(bucket, new Map());
    const meters = groups.get(bucket);
    const total = meters.get(code) ?? { kw: 0, count: 0, kvar: 0, kvarCount: 0 };
    total.kw += kw;
    total.count++;
    if (kvar !== null) { total.kvar += kvar; total.kvarCount++; }
    meters.set(code, total);
  }
  return [...groups].sort(([a], [b]) => a - b).map(([stamp, readings]) => ({
    virtual_timestamp: new Date(stamp).toISOString(),
    interval_minutes: 15,
    readings: [...readings].map(([code, total]) => ({
      circuit_code: code, active_kw_or_mw: total.kw / total.count, unit: "kW",
      reactive_kvar: total.kvarCount ? total.kvar / total.kvarCount : null,
    })),
  }));
}

function runGateway(root) {
  const byId = id => root.getElementById(id);
  const controls = Object.fromEntries(
    ["account", "manager-name", "logout", "notice", "login-form", "backend-url", "email", "password",
      "connect", "workspace", "sites", "catalog", "catalog-info", "telemetry", "queue", "delivery",
      "start", "pause", "next", "reset", "log", "empty-log"].map(id => [id, byId(id)]),
  );
  const formatTime = new Intl.DateTimeFormat("es-PE", {
    timeZone: "America/Lima", dateStyle: "short", timeStyle: "short", hourCycle: "h23",
  });
  const formatNumber = new Intl.NumberFormat("es-PE", { maximumFractionDigits: 2 });
  const session = { origin: "", token: "", sites: [], circuits: [], blocks: [], cursor: 0, timer: null, busy: false };
  let requestGeneration = 0;

  function displayNotice(message, error = false) {
    controls.notice.hidden = !message;
    controls.notice.textContent = message;
    controls.notice.classList.toggle("text-rose-800", error);
  }

  function render() {
    const site = controls.sites.value;
    const running = session.timer !== null;
    const remaining = session.blocks.length - session.cursor;
    controls.sites.disabled = session.busy || running || !session.sites.length;
    controls.telemetry.disabled = session.busy || running || !session.circuits.length;
    controls.start.disabled = controls.next.disabled = session.busy || running || !remaining;
    controls.pause.disabled = !running;
    controls.reset.disabled = session.busy || running || !site;
    controls.queue.textContent = session.blocks.length
      ? `${remaining} de ${session.blocks.length} cortes listos para enviar.`
      : "Selecciona un archivo de lecturas para esta sede.";
    controls["empty-log"].hidden = Boolean(controls.log.children.length);
  }

  function stop() {
    if (session.timer !== null) clearInterval(session.timer);
    session.timer = null;
  }

  function clearQueue() {
    session.blocks = [];
    session.cursor = 0;
    controls.telemetry.value = "";
    controls.delivery.textContent = "";
  }

  function signOut(message = "") {
    requestGeneration++;
    stop();
    session.token = "";
    session.sites = [];
    session.circuits = [];
    session.busy = false;
    clearQueue();
    controls.log.replaceChildren();
    controls.catalog.replaceChildren();
    controls.sites.replaceChildren();
    controls.workspace.hidden = true;
    controls.account.hidden = true;
    controls["login-form"].hidden = false;
    controls["backend-url"].disabled = false;
    controls.connect.disabled = false;
    controls.password.value = "";
    displayNotice(message, Boolean(message));
  }

  async function api(path, { method = "GET", body, authenticated = true } = {}) {
    const generation = requestGeneration;
    const headers = {};
    if (authenticated && session.token) headers.Authorization = `Bearer ${session.token}`;
    if (body) headers["Content-Type"] = "application/json";
    const response = await fetch(session.origin + path, {
      method, headers, body: body ? JSON.stringify(body) : undefined,
      cache: "no-store", redirect: "error", signal: AbortSignal.timeout(15_000),
    });
    if (generation !== requestGeneration) throw new DOMException("Sesión cerrada", "AbortError");
    if (response.status === 401 && authenticated) signOut("La sesión terminó. Vuelve a iniciar sesión.");
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(typeof data.detail === "string" ? data.detail : `La solicitud devolvió HTTP ${response.status}.`);
      error.status = response.status;
      throw error;
    }
    return { data, status: response.status };
  }

  async function loadCatalog() {
    clearQueue();
    session.circuits = [];
    controls.catalog.replaceChildren();
    const siteId = controls.sites.value;
    if (!siteId) {
      controls["catalog-info"].textContent = "Incorpora una sede desde el panel de gerencia.";
      render();
      return;
    }
    session.busy = true;
    controls["catalog-info"].textContent = "Consultando los equipos de la sede…";
    render();
    const generation = requestGeneration;
    try {
      const { data } = await api(`/api/sites/${encodeURIComponent(siteId)}/circuits`);
      if (generation !== requestGeneration) return;
      session.circuits = data.circuits;
      const floors = new Map(data.floors.map(floor => [floor.floor_number, floor.label]));
      controls["catalog-info"].textContent = session.circuits.length
        ? `${session.circuits.length} equipos identificados en esta sede.`
        : "Esta sede todavía no tiene equipos identificados en su plano.";
      for (const circuit of session.circuits) {
        const row = root.createElement("li");
        row.className = "rounded-lg bg-[#f6f8f4] px-3 py-2";
        row.textContent = `${circuit.friendly_name} · ${circuit.raw_code} · ${floors.get(circuit.floor_number) ?? "Nivel principal"}`;
        controls.catalog.append(row);
      }
    } catch (error) {
      if (generation === requestGeneration) {
        controls["catalog-info"].textContent = "El catálogo no está disponible.";
        displayNotice(error.message, true);
      }
    } finally {
      if (generation === requestGeneration) { session.busy = false; render(); }
    }
  }

  controls["login-form"].addEventListener("submit", async event => {
    event.preventDefault();
    controls.connect.disabled = true;
    controls["backend-url"].disabled = true;
    const generation = ++requestGeneration;
    displayNotice("");
    try {
      const url = new URL(controls["backend-url"].value.trim());
      const loopback = ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname);
      if ((url.protocol !== "https:" && !(loopback && url.protocol === "http:"))
          || url.username || url.password || url.pathname !== "/" || url.search || url.hash) {
        throw new Error("Usa la URL HTTPS del backend o una URL HTTP local, sin rutas adicionales.");
      }
      session.origin = url.origin;
      const { data } = await api("/api/auth/login", {
        method: "POST", authenticated: false,
        body: { email: controls.email.value.trim(), password: controls.password.value },
      });
      session.token = data.token;
      controls.password.value = "";
      const { data: portfolio } = await api("/api/portfolio");
      session.sites = portfolio.available_sites;
      controls.sites.replaceChildren();
      for (const site of session.sites) {
        const option = root.createElement("option");
        option.value = site.site_id;
        option.textContent = site.name;
        controls.sites.append(option);
      }
      controls["manager-name"].textContent = data.user.name;
      controls.account.hidden = false;
      controls.workspace.hidden = false;
      controls["login-form"].hidden = true;
      await loadCatalog();
    } catch (error) {
      if (generation === requestGeneration) signOut(error.message === "Failed to fetch" ? "No pudimos conectar con el backend." : error.message);
    }
  });
  controls.logout.addEventListener("click", () => signOut());
  controls.sites.addEventListener("change", () => { displayNotice(""); void loadCatalog(); });
  controls.telemetry.addEventListener("change", async () => {
    const generation = requestGeneration;
    const file = controls.telemetry.files[0];
    session.blocks = [];
    session.cursor = 0;
    if (!file) { render(); return; }
    session.busy = true;
    displayNotice("");
    render();
    try {
      if (!/\.csv$/i.test(file.name) || file.size > MAX_FILE_SIZE) throw new Error("Selecciona un CSV de hasta 5 MB.");
      const bytes = await file.arrayBuffer();
      if (generation !== requestGeneration) return;
      let text;
      try { text = new TextDecoder("utf-8", { fatal: true }).decode(bytes); }
      catch { text = new TextDecoder("windows-1252").decode(bytes); }
      session.blocks = parseTelemetry(text, session.circuits);
      if (!session.blocks.length) throw new Error("El archivo no tiene lecturas que coincidan con los equipos de esta sede.");
      controls.delivery.textContent = `Archivo listo · ${file.name}`;
    } catch (error) {
      controls.delivery.textContent = "";
      displayNotice(error.message, true);
    } finally {
      if (generation === requestGeneration) { session.busy = false; render(); }
    }
  });

  function addLog(block, siteName, mapped, demand, status) {
    const row = root.createElement("tr");
    row.className = "border-t border-[#edf2ed]";
    for (const value of [formatTime.format(new Date(block.virtual_timestamp)), siteName, mapped, demand, status]) {
      const cell = root.createElement("td");
      cell.className = "px-5 py-3";
      cell.textContent = String(value);
      row.append(cell);
    }
    controls.log.prepend(row);
  }

  async function sendNext() {
    const block = session.blocks[session.cursor];
    if (!block || session.busy) return;
    session.busy = true;
    displayNotice("");
    render();
    const generation = requestGeneration;
    const siteId = controls.sites.value;
    const siteName = session.sites.find(site => site.site_id === siteId)?.name ?? "Sede activa";
    try {
      const { data, status } = await api("/api/iot/ingest", { method: "POST", body: { ...block, site_id: siteId } });
      if (generation !== requestGeneration) return;
      session.cursor++;
      addLog(block, siteName, data.matched_circuits, formatNumber.format(data.demand_kw),
        `HTTP ${status} OK${data.accepted ? "" : " · Ya recibido"}`);
      if (session.cursor === session.blocks.length) {
        stop();
        controls.delivery.textContent = "Transmisión completada.";
      }
    } catch (error) {
      if (generation !== requestGeneration) return;
      stop();
      addLog(block, siteName, block.readings.length, "—", error.status ? `HTTP ${error.status}` : "Error de conexión");
      displayNotice(error.message, true);
    } finally {
      if (generation === requestGeneration) { session.busy = false; render(); }
    }
  }

  controls.start.addEventListener("click", () => {
    if (session.busy || session.timer !== null) return;
    controls.delivery.textContent = "Enviando un corte cada 3 segundos.";
    session.timer = setInterval(() => void sendNext(), 3000);
    render();
    void sendNext();
  });
  controls.pause.addEventListener("click", () => {
    stop();
    controls.delivery.textContent = "Transmisión en pausa.";
    render();
  });
  controls.next.addEventListener("click", () => void sendNext());
  controls.reset.addEventListener("click", async () => {
    if (session.busy || session.timer !== null || !controls.sites.value) return;
    session.busy = true;
    render();
    const generation = requestGeneration;
    try {
      await api(`/api/iot/reset?site_id=${encodeURIComponent(controls.sites.value)}`, { method: "POST" });
      if (generation !== requestGeneration) return;
      session.cursor = 0;
      controls.log.replaceChildren();
      controls.delivery.textContent = "Transmisión reiniciada. Puedes enviar el primer corte.";
      displayNotice("");
    } catch (error) {
      if (generation === requestGeneration) displayNotice(error.message, true);
    } finally {
      if (generation === requestGeneration) { session.busy = false; render(); }
    }
  });
  render();
}

if (typeof document !== "undefined") runGateway(document);
