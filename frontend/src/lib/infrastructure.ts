import type { DashboardPayload } from "./types";

const soles = new Intl.NumberFormat("es-PE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const kilowatts = new Intl.NumberFormat("es-PE", { maximumFractionDigits: 2 });

export function formatInfrastructureSpend(amount: number): string {
  return `S/ ${soles.format(amount)}`;
}

export function formatDesignPower(kw: number): string {
  return `${kilowatts.format(kw)} kW`;
}

export function billedEnergyRate(data: DashboardPayload): number | null {
  const { ym, medidor_kwh, total_bill_pen } = data.current_kpis;
  return data.has_invoice !== false && Boolean(ym) && ym === data.selected_month &&
    Number.isFinite(medidor_kwh) && medidor_kwh > 0 && Number.isFinite(total_bill_pen) && total_bill_pen >= 0
    ? total_bill_pen / medidor_kwh : null;
}

export function estimatedSpend(rate: number | null, energy?: number): number | null {
  return rate !== null && energy !== undefined && Number.isFinite(energy) && energy >= 0 ? rate * energy : null;
}

export function unavailableSpend(rate: number | null, energy?: number): string {
  if (energy === undefined) return "Sin medición del período";
  return rate === null ? "Sin tarifa del período" : "Costo por calcular";
}

export function liveEnergyRate(data: DashboardPayload): number | null {
  return data.iot_status?.last_virtual_ts?.slice(0, 7) === data.selected_month ? billedEnergyRate(data) : null;
}
