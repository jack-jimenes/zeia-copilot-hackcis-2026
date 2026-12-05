export interface ManagerUser {
  id: string;
  name: string;
  company: string;
  email: string;
}

export interface AuthSession {
  token: string;
  user: ManagerUser;
  is_demo?: boolean;
}

export interface SiteInfo {
  client: string;
  branch: string;
  supply_id: string;
  utility: string;
  brg: string;
  contracted_power_hp_kw: number | null;
  contracted_power_hfp_kw: number | null;
  peak_hours_window: string;
  operating_hours_window: string;
  closed_doors_window: string;
  unmetered_share_note: string;
}

export interface MonthOption {
  ym: string;
  label: string;
}

export interface PriceEffectLine {
  key: string;
  label: string;
  pen: number;
}

export interface ForensicBreakdown {
  estimated?: boolean;
  base_ym?: string | null;
  efecto_mercado_detalle?: PriceEffectLine[];
  kwh_hp_pen?: number;
  rate_basis?: "marginal" | "promedio";
  /** true: los montos leídos del recibo cuadran entre sí; false: alguno no cuadra; null: recibo sin detalle. */
  extraction_ok?: boolean | null;
  reactive_billed_kvarh?: number | null;
  reactive_billed_pen?: number | null;
  ym: string;
  label: string;
  total_usd: number;
  total_pen_raw: number;
  total_bill_pen: number;
  base_bill_pen: number;
  base_operativa_pen: number;
  delta_vs_apr_pen: number;
  efecto_mercado_pen: number;
  efecto_volumen_y_otros_pen: number;
  desperdicio_total_pen: number;
  desperdicio_nocturno_pen: number;
  desperdicio_nocturno_usd?: number;
  desperdicio_picos_hp_pen: number;
  desperdicio_reactiva_pen: number;
  evitable_night_kwh: number;
  recoverable_peak_kw: number;
  kwh_hfp_pen: number;
  kw_hp_pen: number;
  pu_tabla_usd_mwh: number;
  pu_efectivo_hp_usd_mwh: number;
  pu_efectivo_hfp_usd_mwh: number;
  demanda_coincidente_kw: number;
  demanda_max_hp_kw: number;
  factor_carga: number;
  medidor_kwh: number;
  sum3_kwh: number;
  covered_pct: number;
  unmetered_pct: number;
  unmetered_kwh: number;
}

export interface HourlyPoint {
  hour: string;
  hr: number;
  hvac_kw: number;
  tg_tr1_kw: number;
  tge_tr1_kw: number;
  total_kw: number;
  zone: string;
}

export interface CircuitPareto {
  circuit_id: string;
  friendly_name: string;
  area_negocio: string;
  parent_id: string | null;
  level: string;
  dwg_code: string;
  total_kwh: number;
  total_kvarh: number;
  avg_kw: number;
  night_avg_kw: number;
  night_kwh: number;
  peak_hp_kw: number;
  avg_pf: number;
  est_cost_pen: number;
  est_night_pen: number;
  electrician_check: string;
}

export interface AnomalyItem {
  anomaly_id: string;
  ym: string;
  event_date: string;
  category: "SISTEMICO" | "PUNTUAL" | string;
  billing_scope: "MENSUAL" | "EVENTO_UNICO" | string;
  severity: string;
  circuit_id: string;
  friendly_name: string;
  dwg_code: string;
  tablero: string;
  time_window: string;
  metric_kw: number;
  wasted_kwh: number;
  est_impact_pen: number | null;
  title: string;
  business_summary: string;
  action_steps: string;
}

export interface ForecastPoint {
  day: number;
  date: string;
  baseline_kwh: number;
  optimized_kwh: number;
  baseline_cum_pen: number;
  optimized_cum_pen: number;
}

export interface Forecast30d {
  base_ym: string;
  base_label: string;
  start_date?: string;
  projected_30d_pen: number;
  optimized_30d_pen: number;
  projected_savings_30d_pen: number;
  series: ForecastPoint[];
}

export interface ProjectionDay {
  date: string;
  ym: string;
  kind: "actual" | "partial" | "projected";
  kwh: number;
  energy_pen: number;
  cum_pen: number;
}

export interface MonthProjection {
  ym: string;
  label: string;
  days_in_month: number;
  days_measured: number;
  as_of: string | null;
  complete: boolean;
  actual: { kwh: number; cost_pen: number };
  kwh: number;
  hp_kwh: number;
  night_kwh: number;
  cost_pen: number;
  low_pen: number;
  high_pen: number;
  energy_pen: number;
  demand_kw: number;
  demand_pen: number;
  fixed_pen: number;
  reactive_pen: number;
  reactive_excess_kvarh: number;
  daily: ProjectionDay[];
  profile_basis: "dias" | "mensual";
  profile_days: number;
}

export interface MonthReconciliation {
  invoice_pen: number;
  estimated_pen: number;
  diff_pen: number;
  diff_pct: number | null;
  price_effect_pen: number | null;
  consumption_diff_pct: number | null;
  midmonth_projected_pen: number | null;
  midmonth_diff_pct: number | null;
  tariff_source_ym: string | null;
}

export interface MeterForecast {
  month: string;
  through_month: string;
  through_day: string | null;
  expected_kwh: number;
  observed_kwh: number | null;
  days_observed: number;
  complete: boolean;
  diff_kwh: number | null;
}

export interface MonthOutlook {
  meter_forecast?: MeterForecast | null;
  next_meter_forecast?: MeterForecast | null;
  status: "EN_CURSO" | "CERRADO_RECIBO_PENDIENTE" | "CONCILIADO" | "SIN_LECTURAS";
  month: string;
  tariff: {
    /** false: aún no hay recibo con tarifa; la proyección queda en kWh. */
    priced?: boolean;
    source_ym: string | null;
    source_label: string | null;
    detailed: boolean;
    hp_rate_pen: number;
    hfp_rate_pen: number;
    kw_hp_pen: number;
    coverage_factor: number;
  };
  current: MonthProjection;
  next: MonthProjection | null;
  reconciliation: MonthReconciliation | null;
}

export interface BusinessAreaEquipment {
  id: string;
  name: string;
  cost_pen: number;
  night_avg_kw: number;
  status: "ok" | "warning" | "critical" | string;
  technical_ref: string;
}

export interface BusinessAreaCard {
  area_id: string;
  name: string;
  subtitle: string;
  cost_pen: number;
  share_pct: number;
  status: "ok" | "warning" | "critical" | string;
  plain_headline: string;
  plain_diagnosis: string;
  plain_strategy: string;
  monthly_savings_pen: number;
  annual_savings_pen: number;
  technical_ref: string;
  equipment_list: BusinessAreaEquipment[];
}

export interface FloorComparisonItem {
  circuit_id: string;
  floor_label: string;
  zone_desc: string;
  night_avg_kw: number;
  est_night_pen: number;
  est_total_pen: number;
  share_night_pct: number;
  is_top_offender: boolean;
  technical_ref: string;
  plain_note: string;
}

export interface SavingsLedgerItem {
  action_id: string;
  area_id: string;
  area_name: string;
  title: string;
  tariff_axis: "ENERGIA_NOCTURNA" | "DEMANDA_HORA_PUNTA_15M" | "MULTA_ENERGIA_DESPERDICIADA" | string;
  tariff_badge: string;
  event_impact_text: string;
  automation_control: string;
  monthly_savings_pen: number;
  annual_savings_pen: number;
  technical_ref: string;
  data_status: string;
  approved: boolean;
  rate_note?: string;
}

export interface ProactiveDecision {
  action_id: string;
  title: string;
  area_name: string;
  monthly_savings_pen: number;
  annual_savings_pen: number;
  why_now: string;
  automation_control: string;
  approved: boolean;
}

export interface AvailableSite {
  site_id: string;
  name: string;
  data_status: string;
  is_simulated: boolean;
  archetype_label?: string;
}

export interface ArchetypeMixItem {
  archetype: string;
  count: number;
  multiplier: number;
  annual_savings_pen: number;
}

export interface PortfolioSite {
  site_id: string;
  name: string;
  city: string;
  format: string;
  data_status: string;
  is_simulated: boolean;
  monthly_bill_pen: number | null;
  recoverable_waste_monthly_pen: number | null;
  recoverable_waste_annual_pen: number | null;
  night_waste_pen: number | null;
  peak_waste_pen: number | null;
  reactive_waste_pen: number | null;
  waste_pct_of_bill: number | null;
  covered_pct: number | null;
  top_issue: string;
}

export interface PortfolioPayload {
  empty_state: boolean;
  available_sites: AvailableSite[];
  month: string;
  month_label: string;
  exchange_rate: number;
  disclaimer: string;
  portfolio_kpis: {
    audited_sites: number;
    simulated_preview_sites: number;
    chain_scale_reference: number;
    reference_monthly_waste_pen: number | null;
    reference_annual_savings_pen: number | null;
    projected_300_annual_savings_pen: number | null;
    projected_300_low_pen?: number | null;
    projected_300_high_pen?: number | null;
    archetype_mix?: ArchetypeMixItem[];
  };
  sites: PortfolioSite[];
}

export interface CircuitAnomaly30Pct {
  circuit_id: string;
  circuit_code: string;
  friendly_name: string;
  area_id: string;
  ym: string;
  previous_ym: string;
  consumo_actual: number;
  promedio_mes_anterior: number;
  umbral_30_pct: number;
  variacion_pct: number;
  unit: string;
  severity: string;
  message: string;
}

export interface ClosedDoorsCircuit {
  circuit_id: string;
  circuit_code: string;
  friendly_name: string;
  area_id: string;
  area_label: string;
  night_kwh: number;
  night_avg_kw: number;
  best_night_kw?: number;
  avoidable_kwh?: number;
  night_share_pct: number;
  est_night_pen: number;
  est_night_usd: number;
  is_high: boolean;
}

export interface ClosedDoorsAnalysis {
  window: string;
  window_label: string;
  night_kwh: number;
  evitable_night_kwh: number;
  cost_pen: number;
  cost_usd: number;
  total_night_energy_pen: number;
  total_night_energy_usd: number;
  lighting_high_night: boolean;
  hvac_high_night: boolean;
  high_consumption_circuits: ClosedDoorsCircuit[];
  nights?: number;
  method?: string | null;
  summary_text: string;
}

export interface PeakDeviceItem {
  circuit_id: string;
  circuit_code: string;
  friendly_name: string;
  area_id: string;
  kw: number;
  share_pct: number;
}

export interface PeakDemandHPAnalysis {
  window: string;
  window_label: string;
  peak_kw: number;
  peak_timestamp: string | null;
  contracted_kw: number | null;
  kw_hp_pen: number;
  kw_hp_usd: number;
  est_peak_billing_pen: number;
  est_peak_billing_usd: number;
  recoverable_peak_kw: number;
  recoverable_peak_pen: number;
  recoverable_peak_usd: number;
  billed_demand_kw?: number | null;
  billed_demand_at?: string | null;
  coincident?: CoincidentLoad | null;
  basis?: string;
  devices: PeakDeviceItem[];
  impact_explanation: string;
}

export interface CoincidentLoad {
  at: string;
  interval_start: string;
  site_kw: number;
  expected_kw: number | null;
  excess_kw: number | null;
  circuits: Array<{
    circuit_id: string;
    circuit_code: string;
    name: string;
    area_id: string | null;
    kw: number;
    expected_kw: number | null;
    excess_kw: number | null;
  }>;
}

export interface AnomalyEvent {
  event_id: string;
  kind: "exceso" | "caida";
  circuit_id: string;
  circuit_code: string;
  name: string;
  is_residual: boolean;
  board_code: string | null;
  floor_number: number | null;
  area_id: string | null;
  start: string;
  end: string;
  ym: string;
  band: "nocturno" | "hora_punta" | "comercial";
  occurrences: number;
  windows: Array<{ start: string; end: string }>;
  duration_min: number;
  observed_kw: number;
  expected_kw: number;
  peak_kw: number;
  excess_kwh: number;
  deficit_kwh: number;
  z_max: number;
  energy_pen: number | null;
  demand_pen: number;
  /** null: no hay recibo con tarifa para valorizar el exceso. */
  impact_pen: number | null;
  coincident_hit_kw: number | null;
  peak_risk_kw: number;
  rate_source_ym: string | null;
  ongoing: boolean;
  holidays: string[];
  summary: string;
}

export interface AnomalyMonth {
  ym: string;
  events: number;
  drops: number;
  excess_kwh: number;
  impact_pen: number;
  priced: boolean;
}

export interface AnomalyReport {
  annual_highlights?: Record<string, AnomalyEvent>;
  method: { baseline: string; threshold: string; night: string };
  month: string;
  as_of: string | null;
  live: boolean;
  events: AnomalyEvent[];
  ongoing: AnomalyEvent[];
  watch: Array<{ circuit_id: string; name: string; kw: number; expected_kw: number; at: string }>;
  months: AnomalyMonth[];
  data_quality: Array<{ board: string; kind: string; detail: string; ratio?: number; residual_kw?: number }>;
  circuits_analyzed: number;
}

export interface BillLine {
  key: string;
  label: string;
  driver: "consumo" | "demanda" | "reactiva" | "fijo" | "regulado" | "sin_detalle";
  pen: number;
  share_pct: number;
  currency: "USD" | "PEN";
  original: number;
}

export interface BillBreakdown {
  ym: string;
  total_pen: number;
  detailed: boolean;
  lines: BillLine[];
  checks_ok: boolean | null;
  checks: Array<{ check: string; ok: boolean | null; detail: string }>;
  coincident_demand: {
    kw: number | null;
    at: string | null;
    max_hp_kw: number | null;
    max_hp_at: string | null;
    contracted_kw: number | null;
  } | null;
}

/** Mes sin recibo: días completos medidos frente a días equivalentes del mes anterior. */
export interface MonthProgress {
  month: string;
  previous_month: string;
  days: number;
  first_day: string;
  last_day: string;
  kwh: number;
  baseline_kwh: number;
  delta_kwh: number;
  delta_pct: number | null;
  hp_delta_kwh: number;
  hfp_delta_kwh: number;
  night_delta_kwh: number;
  night_delta_pct: number | null;
  hp_delta_pen: number | null;
  hfp_delta_pen: number | null;
  delta_pen: number | null;
  tariff_source_ym: string | null;
  circuits: {
    circuit_id: string;
    friendly_name: string;
    area_id: string;
    kwh_day: number;
    previous_kwh_day: number;
    delta_kwh_day: number;
    delta_pct: number;
  }[];
}

export interface DashboardPayload {
  annual_findings?: {
    bill_increases: Record<string, NonNullable<DashboardPayload["monthly_change"]> & { month: string }>;
    september_forecasts: Record<string, MeterForecast>;
  };
  monthly_change?: {
    previous_month: string;
    bill_delta: number;
    bill_pct: number | null;
    kwh_delta: number | null;
    energy_price_pen: number | null;
    energy_volume_pen: number | null;
    night_kw_delta?: number;
    other_pen: number | null;
    largest_other?: { label: string; delta: number } | null;
  } | null;
  empty_state: boolean;
  site_id: string;
  data_status: string;
  is_simulated: boolean;
  plan_asset_url: string | null;
  plan_type?: string | null;
  proactive_decision: ProactiveDecision | null;
  available_sites: AvailableSite[];
  site: SiteInfo;
  exchange_rate: number;
  selected_month: string;
  active_months: MonthOption[];
  has_september: boolean;
  current_kpis: ForensicBreakdown;
  monthly_forensic: ForensicBreakdown[];
  hourly_profile: HourlyPoint[];
  circuit_profiles?: Record<string, { hr: number; kw: number; cost_pen?: number }[]>;
  telemetry_month?: string;
  pareto_circuits: CircuitPareto[];
  anomalies: AnomalyItem[];
  forecast_30d: Forecast30d;
  business_areas: BusinessAreaCard[];
  floor_comparison: FloorComparisonItem[];
  savings_ledger: SavingsLedgerItem[];
  floors: SiteFloor[];
  has_invoice?: boolean;
  month_outlook?: MonthOutlook | null;
  month_progress?: MonthProgress | null;
  historical_metrics?: HistoryMetrics;
  historical_circuit_metrics?: Record<string, HistoryMetrics>;
  historical_power_quality?: {
    meter_code: string;
    voltage_thd_max_pct: number | null;
    current_thd_max_pct: number | null;
    voltage_intervals_above_reference: number;
    current_intervals_above_reference?: number;
  };
  iot_status?: IotStatus;
  managed_onboarding?: boolean;
  circuit_anomalies_30pct?: CircuitAnomaly30Pct[];
  closed_doors_analysis?: ClosedDoorsAnalysis;
  peak_demand_hp?: PeakDemandHPAnalysis;
  anomaly_report?: AnomalyReport | null;
  bill_breakdown?: BillBreakdown | null;
}

export interface HistoryMetrics {
  energy_kwh: number;
  night_kwh: number;
  reactive_kvarh: number;
  peak_kw: number;
  night_share_pct: number;
  covered_hours?: number;
  night_hours?: number;
  category_energy_kwh?: Record<string, number>;
  measured_minutes?: number;
  interval_minutes?: number;
  counter_intervals?: number;
}

export interface SiteFloor {
  floor_number: number;
  label: string;
  image_url: string | null;
  data_status: string;
  metrics: HistoryMetrics | null;
  live?: IotFloorReading;
}

export interface IotCircuitReading {
  circuit_code: string;
  normalized_code: string;
  friendly_name: string;
  active_kw: number;
  reactive_kvar: number | null;
  included_in_total: boolean;
}

export interface IotFloorReading {
  floor_number: number;
  demand_kw: number;
  readings: IotCircuitReading[];
}

export interface IotStatus {
  source?: "historical_replay" | "historical_gateway" | "base_gateway" | "simulated_gateway" | "gateway";
  dataset_linked?: boolean;
  estimated_hourly_pen?: number | null;
  replay_as_of?: string;
  replay_finished?: boolean;
  replay_paused?: boolean;
  site_id: string;
  is_live: boolean;
  last_virtual_ts: string | null;
  received_at: string | null;
  blocks_received: number;
  records_processed: number;
  matched_circuits: number;
  demand_kw: number | null;
  latest_readings: IotFloorReading[];
  active_alerts: Array<{
    /** anomaly: evento atípico en curso; watch: último corte atípico aún sin completar un evento. */
    kind: "peak" | "night" | "anomaly" | "watch";
    event_id?: string;
    title: string;
    message: string;
    observed_kw: number;
    threshold_kw: number;
    basis?: string;
    band?: string;
  }>;
}

export interface SiteCircuit {
  raw_code: string;
  normalized_code: string;
  friendly_name: string;
  floor_number: number;
  area_id: string;
  equipment_type: string;
}

export interface SiteCatalog {
  site_id: string;
  floors: SiteFloor[];
  circuits: SiteCircuit[];
  unifilar?: SiteUnifilar;
}

interface UnifilarEvidence {
  layout: string;
  layer: string;
  handle: string;
  text: string;
  x: number;
  y: number;
}

export interface LocatedEquipment {
  id: string;
  floor: number;
  floor_name: string;
  room: string | null;
  name: string;
  kind: string;
  meter_code: string | null;
  circuit: string | null;
  source: string;
}

export type CadCategory = "climatizacion" | "iluminacion" | "emergencia" | "tomas" | "fuerza" | "seguridad" | "reserva";

export interface CadBoard {
  id: string;
  codigo: string;
  nombre: string;
  meter_code?: string;
  pisos_ubicacion_ids?: string[];
}

export interface CadArea {
  id: string;
  nombre: string;
  ambiente: string | null;
  categoria: CadCategory | null;
  meter_code: string | null;
  manual: boolean;
}

export interface CadFloor {
  id: string;
  nombre: string;
  detalle?: string;
  orden: number;
  tableros: CadBoard[];
  areas: CadArea[];
}

export interface CadConnection {
  id: string;
  tablero_id: string;
  tablero_destino_id: string | null;
  codigo: string;
  nombre: string;
  categoria: CadCategory | null;
  areas_ids: string[];
  areas_directas_ids?: string[];
  pisos_ids: string[];
  meter_code: string | null;
  contexto?: string;
  capacidad_plano?: CadCapacity;
  datos_tecnicos?: Record<string, { texto: string }>;
  status?: "label" | "traced" | "pending";
  confidence?: "medium";
}

interface CadCapacity {
  potencia_kw?: number;
  corriente_a?: number;
}

export interface CadAssignment {
  piso_id: string | null;
  tablero_id: string | null;
  piso_nombre: string | null;
}

export interface CadReview {
  id: string;
  texto: string;
  motivo: string;
  codigo: string | null;
  tablero_id: string | null;
  coordenadas: { x: number | null; y: number | null };
  asignacion?: CadAssignment;
}

export interface CadExecutive {
  resumen_gerencial: { titulo: string; descripcion: string; contexto?: string; redaccion: "local" | "gemini" };
  pisos: CadFloor[];
  tableros: CadBoard[];
  conexiones_identificadas: CadConnection[];
  por_revisar: CadReview[];
  metricas_auditoria: {
    total_tableros: number;
    circuitos_activos: number;
    circuitos_reserva: number;
    reservas_sin_tablero?: number;
    conexiones: number;
    por_revisar: number;
    revisados: number;
    porcentaje_identificadas: number | null;
    porcentaje_por_revisar: number | null;
    textos_extraidos: number;
    islas: number;
  };
}

export interface SiteUnifilar {
  format: "dwg" | "dxf";
  partial?: boolean;
  inventory?: LocatedEquipment[];
  executive?: CadExecutive;
  boards: { id: string; code: string; name: string; use?: string | null; evidence: UnifilarEvidence }[];
  outlets: {
    id: string;
    code: string;
    board_id: string | null;
    downstream_board_id: string | null;
    load: string | null;
    status: "traced" | "label" | "pending";
    meter_code?: string;
    capacidad_plano?: CadCapacity;
    evidence: UnifilarEvidence[];
  }[];
}

export interface OnboardProgress {
  progress: number;
  message: string;
}

export interface SimulationResult {
  site_id: string;
  site_name: string;
  ym: string;
  label: string;
  exchange_rate: number;
  assumptions: {
    badge: string;
    capex_per_site_pen: number;
    co2_factor_kg_kwh: number;
    note: string;
  };
  inputs: {
    peak_shaving_kw: number;
    night_reduction_pct: number;
    reactive_fix_pct: number;
    num_sites: number;
    site_id?: string;
  };
  breakdown_1_site: {
    peak_savings_pen: number;
    night_savings_pen: number;
    reactive_savings_pen: number;
    monthly_savings_pen: number;
    annual_savings_pen: number;
    current_bill_pen: number;
    simulated_bill_pen: number;
    reduction_pct: number;
    payback_months: number | null;
  };
  multi_site: {
    num_sites: number;
    audited_sites_count: number;
    modeled_sites_count: number;
    monthly_savings_pen: number;
    annual_savings_pen: number;
    annual_range_low_pen: number;
    annual_range_high_pen: number;
    archetype_mix: ArchetypeMixItem[];
    co2_tons_year: number;
  };
  forecast_30d: Forecast30d;
}

export interface ToolTraceStep {
  agent: string;
  tool: string;
  args: Record<string, unknown>;
  duration_ms: number;
  source: string;
}

export type AgentTopic = "reactive" | "bill" | "consumption" | "equipment" | "equipment_peak" | "shutdown" |
  "peak" | "night" | "anomalies" | "savings" | "simulation" | "help" | "general" | "clarify";
export type AgentScope = "month" | "all_invoices";

export type AgentTarget = "bill" | "consumption" | "reactive" | "equipment" | "peak" | "night" | "anomalies" |
  "opportunities" | "infrastructure" | "simulator" | "period";

export type AgentGuide = {
  month: string;
  navigate: boolean;
  change_period?: boolean;
  kind: AgentTarget;
  targets?: AgentTarget[];
  circuit?: string;
  area?: string;
  label?: string;
  floor?: number;
};

export interface AgentTurn {
  topic?: AgentTopic | null;
  period?: string | null;
  guide?: AgentGuide | null;
  options?: { label: string; question: string }[];
}

export interface ChatResponse extends AgentTurn {
  mode: string;
  model: string;
  answer: string;
  month: string;
  site_id?: string;
  tool_trace: ToolTraceStep[];
  latency_ms?: number;
}

export interface OnboardSiteResponse {
  ok: boolean;
  site: {
    site_id: string;
    name: string;
    archetype: string;
    archetype_label: string;
    source_badge: string;
    has_plan: boolean;
    month_label: string;
    total_pen: number;
  };
  message: string;
}

export interface ActionToggleResponse {
  ok: boolean;
  site_id: string;
  action_id: string;
  approved: boolean;
  site_actions: Record<string, boolean>;
}

export interface VoiceBriefingResponse {
  provider: string;
  lang: string;
  estimated_seconds: number;
  cached?: boolean;
  script: string;
  audio_url: string | null;
  audio_base64: string | null;
  mime_type: string | null;
}

export interface PipelineStep {
  stage: string;
  status: string;
  detail: string;
}

export interface UploadInvoiceResponse {
  ingested_invoice: {
    ym: string;
    label: string;
    total_usd: number;
    total_pen: number;
  };
  pipeline_steps: PipelineStep[];
  agent_insight: string;
  dashboard: DashboardPayload;
}
