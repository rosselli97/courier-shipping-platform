// Hand-written mirrors of backend/models/schemas.py — keep in sync.
export type CourierId = "poste" | "brt" | "dhl" | "fedex" | "ups" | "other";
export type ShipmentStatus = "creata" | "in_transito" | "in_consegna" | "consegnata" | "giacenza";
export type MarkupType = "percent" | "fixed";

export interface UserPublic {
  id: string;
  email: string;
  role: "admin" | "reseller";
  company_name: string;
  account_type: "privato" | "azienda";
  wallet_balance: number;
  status: "active" | "suspended";
}

export interface QuoteRequest {
  origin_cap: string;
  dest_cap: string;
  origin_city?: string | null;
  dest_city?: string | null;
  weight_kg: number;
  length_cm: number;
  width_cm: number;
  height_cm: number;
  pieces: number;
  is_pallet: boolean;
  source?: "auto" | "local" | "travelbox";
}

export interface ComuneOption {
  idcomune: string | null;
  nome: string;
  provincia: string | null;
}

export interface CourierQuote {
  id?: string | null;
  courier: CourierId;
  courier_name: string;
  service_name: string;
  delivery_time: string;
  features: string[];
  base_cost: number;
  fuel_surcharge: number;
  markup: number;
  price: number;
  source?: "local" | "travelbox" | "moovexpress";
  price_includes_vat?: boolean;
}

export interface QuoteParty {
  name?: string | null;
  street?: string | null;
  city?: string | null;
  province?: string | null;
  postal_code?: string | null;
  email?: string | null;
  phone?: string | null;
  contact?: string | null;
}

export interface QuoteResponse {
  is_pallet: boolean;
  pallet_zone: string | null;
  billable_weight_kg: number;
  volumetric_weight_kg: number;
  origin_city: string;
  dest_city: string;
  quotes: CourierQuote[];
  provider?: "local" | "travelbox";
  notice?: string | null;
  sender?: QuoteParty | null;
}

export interface TrackingEvent {
  status: ShipmentStatus;
  description: string;
  location: string;
  timestamp: string;
}

export interface TrackingResponse {
  tracking_code: string;
  courier: CourierId;
  courier_name: string;
  origin_city: string;
  dest_city: string;
  status: ShipmentStatus;
  created_at: string;
  events: TrackingEvent[];
}

export interface ResellerShipment {
  id: string;
  tracking_code: string;
  courier: CourierId;
  origin_cap: string;
  origin_city: string;
  dest_cap: string;
  dest_city: string;
  recipient_name: string;
  weight_kg: number;
  price: number;
  status: ShipmentStatus;
  created_at: string;
  email_status: EmailStatus;
  is_pallet: boolean;
  source?: "local" | "travelbox" | "moovexpress";
  label_available?: boolean;
}

export type EmailStatus = "none" | "pending" | "sent" | "failed";

export interface ShipmentDetail {
  id: string;
  tracking_code: string;
  courier: CourierId;
  courier_name: string;
  status: ShipmentStatus;
  source: "local" | "travelbox" | "moovexpress";
  created_at: string;
  email_status: EmailStatus;
  is_pallet: boolean;
  price: number;
  base_cost: number;
  fuel_surcharge: number;
  weight_kg: number;
  billable_weight_kg: number;
  dimensions_cm: string;
  origin_cap: string;
  origin_city: string;
  dest_cap: string;
  dest_city: string;
  recipient_name: string;
  recipient_address: string;
  recipient_email: string | null;
  pickup_code: string | null;
  label_available: boolean;
  owner_id: string;
  owner_name: string;
  owner_email: string;
  owner_role: string;
  events: TrackingEvent[];
}

export interface ShipmentCreate extends QuoteRequest {
  courier: CourierId;
  recipient_name: string;
  recipient_address: string;
  recipient_email: string | null;
}

export type TopUpPackage = "50" | "100" | "250" | "500";

export interface WalletTx {
  id: string;
  type: "shipment" | "stripe_topup" | "admin_adjust" | "topup";
  amount: number;
  ref: string | null;
  note: string | null;
  created_at: string;
  balance_after: number;
}

export interface CheckoutResponse {
  checkout_url: string;
  session_id: string;
}

export interface PaymentStatus {
  session_id: string;
  status: string;
  payment_status: string;
  amount: number;
  wallet_balance: number;
}

export interface ClientMarkup {
  standard: MarkupRule[];
  overrides: MarkupRule[];
}

export interface MonthStat {
  month: string;
  shipments: number;
  spent: number;
}

export interface ResellerSummary {
  company_name: string;
  wallet_balance: number;
  shipments_this_month: number;
  spent_this_month: number;
  in_transit: number;
  delivered: number;
  monthly: MonthStat[];
}

export interface MarkupRule {
  courier: CourierId;
  type: MarkupType;
  value: number;
}

export interface RateMarkup {
  type: MarkupType;
  value: number;
}

export interface RateListRow {
  shipment_type: string;
  tariff_type: string;
  weight_min: number;
  weight_max: number;
  volume_min: number;
  volume_max: number;
  price: number;
  currency: string;
  notes: string;
}

export interface RateList {
  id: string;
  name: string;
  type: string;
  carrier: string;
  owner: string;
  valid_from: string;
  valid_to: string;
  cloned_from: string;
  active: boolean;
  imported_at: string;
  row_count: number;
  standard_markup: RateMarkup | null;
  client_markup: RateMarkup | null;
}

export interface RateListDetail extends RateList {
  rows: RateListRow[];
}

export interface RateListImportResult {
  lists: number;
  rows: number;
  failed: number;
  imported_at: string;
}

export interface AdminMonth {
  month: string;
  revenue: number;
  costs: number;
}

export interface CourierSplit {
  courier: CourierId;
  shipments: number;
  revenue: number;
}

export interface AdminScopeKpis {
  revenue: number;
  costs: number;
  profit: number;
  margin_pct: number;
  shipments: number;
  monthly: AdminMonth[];
  by_courier: CourierSplit[];
}

export interface AdminKpis {
  active_clients: number;
  admin: AdminScopeKpis;
  clients: AdminScopeKpis;
}

export interface AdminWallet {
  balance: number;
  transactions: WalletTx[];
}

export interface ShipmentSearchResult {
  source: "muvpack" | "travelbox";
  reference: string | null;
  tracking_code: string | null;
  tracking_number: string | null;
  status: string | null;
  carrier: string | null;
  sender_name: string | null;
  recipient_name: string | null;
  origin_city: string | null;
  dest_city: string | null;
  created_at: string | null;
  price: number | null;
  local_id: string | null;
  local: boolean;
  portal_url: string | null;
}

export interface ShipmentSearchResponse {
  results: ShipmentSearchResult[];
  notice: string | null;
}

export interface AdminChargeInput {
  code: string;
  amount: number;
  note?: string | null;
}

export interface AdminChargeResult {
  shipment_id: string;
  tracking_code: string;
  recipient_name: string;
  owner_id: string;
  owner_name: string;
  owner_email: string;
  owner_role: string;
  amount: number;
  previous_balance: number;
  new_balance: number;
  note: string | null;
}

export interface ClientRateMarkup {
  list_id: string;
  list_name: string;
  type: MarkupType;
  value: number;
}

export interface ClientRow {
  id: string;
  email: string;
  company_name: string;
  vat_number: string;
  account_type: "privato" | "azienda";
  wallet_balance: number;
  status: "active" | "suspended";
  shipments: number;
  revenue: number;
  created_at: string;
  custom_markups: number;
  contact_name: string | null;
  phone: string | null;
  address: string | null;
  self_registered: boolean;
  invite_pending: boolean;
  courier_markups: MarkupRule[];
  rate_list_markups: ClientRateMarkup[];
}

export interface SignupRequest {
  account_type: "privato" | "azienda";
  company_name: string | null;
  vat_number: string | null;
  email: string;
  password: string;
  contact_name: string | null;
  phone: string | null;
  address: string | null;
  accept_terms: true;
}

export interface ClientCreate {
  email: string;
  company_name: string;
  vat_number: string;
  initial_balance: number;
}

export interface Contact {
  id: string;
  name: string;
  address: string;
  cap: string;
  city: string;
  email: string | null;
  uses: number;
  last_used_at: string;
}

export interface PalletRate {
  courier: CourierId;
  zone: 1 | 2 | 3;
  price: number;
}

export interface PalletRatesResponse {
  zones: Record<string, string>;
  rates: PalletRate[];
}

export interface ContactInput {
  name: string;
  address: string;
  cap: string;
  city?: string | null;
  email: string | null;
}

export type TicketCategory = "ritardo" | "danno" | "smarrito" | "fatturazione" | "account" | "altro";
export type TicketStatus = "open" | "answered" | "closed";

export interface TicketMessage {
  id: string;
  author_role: "admin" | "reseller";
  author_name: string;
  body: string;
  created_at: string;
}

export interface TicketSummary {
  id: string;
  number: number;
  client_id: string;
  client_name: string;
  subject: string;
  category: TicketCategory;
  tracking_code: string | null;
  status: TicketStatus;
  unread: boolean;
  messages_count: number;
  last_message_preview: string;
  created_at: string;
  updated_at: string;
}

export interface TicketDetail extends TicketSummary {
  messages: TicketMessage[];
}

export interface TicketCreate {
  subject: string;
  category: TicketCategory;
  tracking_code: string | null;
  message: string;
  client_id?: string | null;
}

export interface NotificationItem {
  id: string;
  title: string;
  body: string;
  created_at: string;
  read_at: string | null;
  sender_name: string | null;
}

export interface NotificationList {
  items: NotificationItem[];
  unread: number;
}

export interface AdminNotificationRow extends NotificationItem {
  recipient_id: string;
  recipient_name: string;
  recipient_email: string;
  recipient_role: "admin" | "reseller";
}

export type NotificationAudience = "all" | "resellers" | "selected";

export interface NotificationSendInput {
  title: string;
  body: string;
  audience: NotificationAudience;
  recipient_ids?: string[];
}

export interface NotificationSendResult {
  created: number;
}
