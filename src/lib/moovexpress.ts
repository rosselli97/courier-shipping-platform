import { API_BASE, apiGet, apiPost } from "./api";

export interface MoovExpressAccount {
  contratto: string | null;
  contratto_attivo: boolean;
  listino_attivo: boolean;
  credito: number | null;
  valuta: string;
  consegna: {
    tipo?: string | null;
    tipo_punto?: string | null;
    deposito_obbligatorio?: boolean;
    tipi_deposito?: string[];
    email_destinatario_obbligatoria?: boolean;
  };
  servizi_accessori: unknown[];
}

export interface MoovExpressPoint {
  code: string;
  type?: string | null;
  name?: string | null;
  address?: string | null;
  postalCode?: string | null;
  city?: string | null;
  province?: string | null;
  distanceKm?: number | null;
  lat?: number | null;
  lng?: number | null;
}

export interface MoovExpressCheckoutPayload {
  origin_cap: string;
  origin_city: string | null;
  dest_cap: string;
  dest_city: string | null;
  weight_kg: number;
  length_cm: number;
  width_cm: number;
  height_cm: number;
  pieces: number;
  is_pallet: boolean;
  source: "travelbox";
  sender_name: string;
  sender_address: string;
  sender_email: string | null;
  sender_phone: string | null;
  recipient_name: string;
  recipient_address: string;
  recipient_email: string | null;
  recipient_phone: string | null;
  description: string | null;
  delivery_point: MoovExpressPoint | null;
  dropoff_type: string | null;
}

export interface MoovExpressCheckoutResult {
  status: "submitted";
  message: string;
  reference?: string | null;
  tracking_number?: string | null;
  shipment_id?: string | null;
  label_url?: string | null;
}

const MX = "/moovexpress";

export const mxAccount = () => apiGet<MoovExpressAccount>(`${MX}/account`);
export const mxPoints = (cap: string) =>
  apiGet<{ tipo_punto: string | null; points: MoovExpressPoint[] }>(
    `${MX}/delivery-points?cap=${encodeURIComponent(cap)}`,
  );
export const mxCheckout = (payload: MoovExpressCheckoutPayload) =>
  apiPost<MoovExpressCheckoutResult>(`${MX}/checkout`, payload);

export function mxLabelHref(result: MoovExpressCheckoutResult, role: "admin" | "reseller"): string | null {
  if (result.shipment_id) {
    return `${API_BASE}/${role === "admin" ? "admin" : "reseller"}/shipments/${encodeURIComponent(result.shipment_id)}/label`;
  }
  if (result.label_url) {
    if (/^https?:\/\//i.test(result.label_url)) return result.label_url;
    const origin = API_BASE.replace(/\/api$/, "");
    return `${origin}${result.label_url}`;
  }
  return null;
}
