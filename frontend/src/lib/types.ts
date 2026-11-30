export interface SiteInfo {
  client: string;
  branch: string;
  supply_id: string;
  utility: string;
  brg: string;
  contracted_power_hp_kw: number;
  contracted_power_hfp_kw: number;
  peak_hours_window: string;
  operating_hours_window: string;
  closed_doors_window: string;
  unmetered_share_note: string;
}

export interface MonthOption {
  ym: string;
  label: string;
}

export interface ForensicBreakdown {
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
  est_impact_pen: number;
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
  projected_30d_pen: number;
  optimized_30d_pen: number;
  projected_savings_30d_pen: number;
  series: ForecastPoint[];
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
  monthly_bill_pen: number;
  recoverable_waste_monthly_pen: number;
  recoverable_waste_annual_pen: number;
  night_waste_pen: number;
  peak_waste_pen: number;
  reactive_waste_pen: number;
  waste_pct_of_bill: number;
  covered_pct: number;
  top_issue: string;
}

export interface PortfolioPayload {
  month: string;
  month_label: string;
  exchange_rate: number;
  disclaimer: string;
  portfolio_kpis: {
    audited_sites: number;
    simulated_preview_sites: number;
    chain_scale_reference: number;
    salaverry_monthly_waste_pen: number;
    salaverry_annual_savings_pen: number;
    projected_300_annual_savings_pen: number;
    projected_300_low_pen?: number;
    projected_300_high_pen?: number;
    archetype_mix?: ArchetypeMixItem[];
  };
  sites: PortfolioSite[];
}

export interface DashboardPayload {
  site_id: string;
  data_status: string;
  is_simulated: boolean;
  plan_asset_url: string | null;
  demo_tools_enabled: boolean;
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

export interface ChatResponse {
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
    district: string;
    archetype: string;
    archetype_label: string;
    source_badge: string;
    has_plan: boolean;
    supplier: string;
    month_label: string;
    total_pen: number;
    monthly_savings_pen: number;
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

export interface PeakGuardPoint {
  hhmm: string;
  sum3_kw: number;
  peak_guard_kw: number;
  hvac_kw: number;
  ch1_kw: number;
  ch2_kw: number;
  alum_kw: number;
}

export interface PeakGuardEpisodeOption {
  id: string;
  title: string;
}

export interface PeakGuardReplay {
  site_id?: string;
  episode: string;
  title: string;
  available_episodes: PeakGuardEpisodeOption[];
  cap_kw: number;
  peak_real_kw: number;
  peak_guarded_kw: number;
  kw_shaved: number;
  kw_hp_pen: number;
  savings_pen: number;
  timeline: Array<{ time: string; stage: string; detail: string }>;
  series: PeakGuardPoint[];
}
