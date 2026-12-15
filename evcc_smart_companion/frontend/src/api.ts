export type Language = 'nl' | 'en'
export type Routing = { users: string[]; groups: string[] }
export type Vehicle = Routing & {
  name: string; icon: string; capacity_kwh: number | null; use_evcc_capacity: boolean;
  loss_percent: number; preferred_mode: "solar" | "smart" | "direct"; percentages: [number, number]; deadlines: [string, string];
  third_percentage: number | null; third_deadline: string | null;
  energy_plans: boolean; soc_plans: boolean;
}
export type User = {
  name: string; ha_user_id: string | null; language: Language; enabled: boolean; targets: string[];
  quiet_from: string | null; quiet_until: string | null; actions: string[];
}
export type Group = { name: string; users: string[]; targets: string[] }
export type Loadpoint = Routing & { name: string; enabled: boolean; hidden: boolean }
export type Connection = { url: string; browser_url: string; auth: 'none' | 'api_key' | 'password'; secret: string }
export type DetectedEVCC = {
  slug: string; name: string; status: 'available' | 'auth_required' | 'unreachable' | 'stopped';
  url: string | null; version: string | null; writable: boolean | null;
}
export type Settings = {
  connection: Connection; enabled: boolean; dry_run: boolean; events: boolean; language: Language;
  timezone: string; poll_seconds: number; identify_seconds: number; identify_timeout: number;
  prompt_minutes: number; allow_unknown: boolean;
  vehicles: Record<string, Vehicle>; users: Record<string, User>; groups: Record<string, Group>;
  loadpoints: Record<string, Loadpoint>; default_routing: Routing;
}
export type Point = {
  id: number; name: string; vehicle_id: string | null; vehicle_name: string | null;
  connected: boolean | null; charging: boolean | null; mode: string | null; soc: number | null;
  power_w: number | null; energy_kwh: number | null; plan_energy: number | null;
  plan_time: string | null; effective_plan_time: string | null;
}
export type Snapshot = {
  version: string | null; writable: boolean; loadpoints: Record<string, Point>;
  vehicles: Record<string, { id: string; name: string; capacity_kwh: number | null; plan_soc: number | null; plan_time: string | null }>;
  pv_power_w: number | null; grid_power_w: number | null; house_power_w: number | null;
  current_price: number | null; currency: string | null; grid_forecast: unknown[]; battery: unknown[];
}
export type History = { id: number; time: number; event: string; data: Record<string, unknown> }
export type Dashboard = {
  evcc: string; ha: string; evcc_websocket: boolean; ha_websocket: boolean; timezone: string;
  snapshot: Snapshot | null; sessions: Array<{ session_id: string; loadpoint_id: number; identified: boolean }>;
  notifications: Array<{ id: string; session_id: string; stage: string; expires: number; sent: number }>; history: History[];
}
export type DirectoryUser = { name: string; id: string; targets: string[] }
export type Directory = {
  targets: string[]; users: DirectoryUser[]; users_available: boolean; targets_available: boolean;
  links_available: boolean;
}
export type NotificationTestStatus =
  | { status: 'waiting' | 'expired' }
  | { status: 'answered'; choice: 'a' | 'b' }

export class ApiError extends Error {
  fields: string[]
  constructor(message: string, fields: string[] = []) {
    super(message)
    this.fields = fields
  }
}

export function endpoint(path: string, base = document.baseURI) {
  return new URL('api/' + path, base)
}

export async function api<T>(path: string, csrf = '', method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch(endpoint(path), {
    method,
    headers: method === 'GET' ? {} : { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
    body: method === 'GET' ? undefined : JSON.stringify(body ?? {}),
  })
  const data = await response.json().catch(() => null)
  if (!response.ok) throw new ApiError(data?.detail ?? 'request_failed', data?.fields)
  return data as T
}

export function newVehicle(name: string): Vehicle {
  return {
    name, icon: '🚘', use_evcc_capacity: true, capacity_kwh: null, loss_percent: 0, preferred_mode: 'solar',
    percentages: [30, 60], deadlines: ['07:00', '18:00'], third_percentage: null, third_deadline: null,
    energy_plans: true, soc_plans: false,
    users: [], groups: [],
  }
}

export function parseList(raw: string): string[] {
  return Array.from(new Set(raw.split(/[\s,]+/).filter(Boolean)))
}

export function numberOrDash(value: number | null | undefined, lang: Language, digits = 2): string {
  return value == null ? '—' : new Intl.NumberFormat(lang, { maximumFractionDigits: digits }).format(value)
}
