// What the page asks the asset manager for, and the shapes that come back.
import { signIn, token } from './auth';

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

// /config.json (written when it's deployed) says how to sign in; on this computer there's no sign-in.
export type Config = { auth: 'none' | 'cognito'; cognito_domain?: string; client_id?: string };
let config: Config = { auth: 'none' };
export const getConfig = () => config;
export async function loadConfig() {
  try { const r = await fetch('/config.json', { cache: 'no-store' }); if (r.ok && (r.headers.get('content-type') || '').includes('json')) config = await r.json(); } catch { /* local */ }
  return config;
}

function headers(): Record<string, string> {
  const h: Record<string, string> = { 'Content-Type': 'application/json', 'X-Requested-With': 'tam' };
  if (config.auth === 'cognito') {
    const t = token();
    if (!t) { signIn(); throw new ApiError(401, 'Signing in…'); }
    h.Authorization = `Bearer ${t}`;
  }
  return h;
}

export async function api<T = any>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(path, { method, headers: headers(), body: body === undefined ? undefined : JSON.stringify(body) });
  if (r.status === 401 && config.auth === 'cognito') { signIn(); throw new ApiError(401, 'Signing in…'); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(r.status, data.error || data.message || `Something went wrong (${r.status}).`);
  return data as T;
}

export type Used = { kind: string; id: string; name: string };
export type Image = { id: string; name: string; url: string; content_type: string; size: number; width: number; height: number; tags: string[]; alt: string;
  uploaded_at: string; uploaded_by: string; used_in: Used[]; sent_to?: SentTo[] };
export type Block = { type: 'image' | 'heading' | 'text' | 'button' | 'divider' | 'spacer' | 'subject' | 'preheader'; id?: string; content_block_id?: string; content_block_name?: string;
  text?: string; level?: number; align?: string; size?: string; url?: string; color?: string; asset_id?: string; alt?: string; link?: string; width?: string; height?: number };
export type LibraryBlock = { content_block_id: string; name: string; block: Block; block_type: string; label: string; image_url: string | null; tags: string[]; version: number;
  auto: boolean; updated_at: string; created_by: string; emails: number; used_in: { message_id: string; name: string; subject: string; block_id: string }[]; sent_to?: SentTo[] };
export type Utm = { source: string; medium: string; campaign: string; content: string; term: string };
export type LinkTracking = Utm & { enabled: boolean };
export type SentTo = { destination_id: string; destination_name: string; kind: string; brand_id: string; brand_name: string; version: number; at: string; by: string;
  status: string; remote: Record<string, string>; link: string; current: boolean; tags_sent?: string[]; tags_dropped?: string[] };
export type Check = { level: 'stop' | 'warn'; text: string };
export type Filing = { stage: string; objective: string; lifecycle: string; program: string; journey: string; campaign_id: string };
export type AdImage = { asset_id: string; placement: string };
export type Message = Filing & { id: string; channel: 'email' | 'direct_mail' | 'ad'; name: string; description: string; status: string; version: number; tags: string[];
  created_at: string; created_by: string; updated_at: string; updated_by: string; sent_to: SentTo[]; checks?: Check[]; tracking?: Record<string, string> | null;
  // an email
  subject?: string; preheader?: string; blocks?: Block[] | number; footer?: string; html_override?: string; header_id?: string; footer_id?: string; link_tracking?: LinkTracking; custom_html?: boolean;
  // a mail piece
  mail_type?: 'postcard' | 'letter'; size?: string; front_html?: string; back_html?: string; html?: string; template_id?: string; back_template_id?: string; landing_url?: string;
  utm?: Utm; creative?: { headline: string; offer_code: string; image_asset_id: string }; print_copy?: string;
  // an ad
  platform?: string; platform_name?: string; headline?: string; primary_text?: string; link_description?: string; cta?: string; images?: AdImage[]; image_count?: number; thumb?: string | null };
export type MailPreview = { tracking_url: string; params: Record<string, string>; qr_code_url?: string; error?: string; front_html?: string; back_html?: string; html?: string;
  lengths?: Record<string, number>; limit?: number; unknown_fields?: string[]; starter?: { front_html: string; back_html: string; html: string }; pdf?: string };
export type Header = { id: string; name: string; kind: 'cobranded' | 'twin'; logo_asset_id: string; show_twin_logo: boolean; link: string; is_default: boolean; emails?: number };
export type Footer = { id: string; name: string; text: string; background: string; social: { name: string; url: string; icon: string }[]; privacy_url: string; sent_by: string;
  is_default: boolean; emails?: number };
export type Brand = { id: string; name: string; brand_color: string; logo_asset_id: string; footer: string; content: Record<string, string>; tags: string[] };
export type Kit = { headers: Header[]; footers: Footer[]; brands: Brand[] };
export type DestField = { key: string; kind: string; label: string; placeholder: string; default?: any };
export type DestKind = { kind: string; name: string; about: string; accepts: string[]; needs_key: boolean; fields: DestField[] };
export type Destination = { id: string; kind: string; kind_name: string; name: string; notes: string; about: string; accepts: string[]; needs_key: boolean; live: boolean;
  api_key: { set: boolean; last4: string } | null; endpoint: string; settings: Record<string, any>; fields: DestField[]; updated_at: string };
export type Delivery = { id: string; at: string; by: string; asset_type: string; asset_id: string; asset_name: string; asset_version: number; destination_id: string;
  destination_name: string; kind: string; brand_id: string; brand_name: string; status: 'sent' | 'dry_run' | 'failed'; detail: string; note: string; link?: string;
  link_expires_at?: string; remote: Record<string, string>; requests: { method: string; url: string; body: any }[]; tags_sent?: string[]; tags_dropped?: string[]; sent_with?: string };
export type SendPreview = { tags: string[]; filing: Record<string, string>; tagging: string[]; blocks?: { named: number; all: number } };
export type Me = { user: string; site: string; statuses: string[]; taxonomy: Record<string, string[]>; filing: { field: keyof Filing; list: string; label: string }[];
  asset_types: { type: string; name: string }[]; brands: Brand[];
  ad: { platforms: { id: string; name: string; limits: { headline: number; primary_text: number; description: number } }[]; ctas: string[]; placements: { id: string; name: string }[] } };
export type TagRow = { tag: string; total: number; images: number; content_blocks: number; emails: number; direct_mail: number; ads: number; brands: number };

/** Uploads an image: the asset manager says where to put the file, the browser puts it there, then it's checked. */
export async function uploadImage(file: File, tags = ''): Promise<Image> {
  const start = await api<{ asset_id: string; upload: { url: string; method: string; fields: Record<string, string>; headers: Record<string, string> } }>(
    'POST', '/api/images', { filename: file.name, content_type: file.type, size: file.size, tags });
  const u = start.upload;
  let r: Response;
  if (u.method === 'PUT') r = await fetch(u.url, { method: 'PUT', headers: { ...u.headers, 'X-Requested-With': 'tam' }, body: file });
  else {
    const form = new FormData();
    Object.entries(u.fields).forEach(([k, v]) => form.append(k, v));
    form.append('file', file);
    r = await fetch(u.url, { method: 'POST', body: form });
  }
  if (!r.ok) throw new ApiError(r.status, `Upload of ${file.name} failed (${r.status})`);
  return api<Image>('POST', `/api/images/${start.asset_id}/finish`);
}

export function downloadFile(name: string, text: string, type = 'text/html') {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export const num = (n: number | null | undefined) => (n == null ? '–' : n.toLocaleString());
export const words = (s: string) => (s || '').replace(/_/g, ' ');
export const kb = (n: number) => (n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
export function ago(iso?: string | null) {
  if (!iso) return '–';
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  return s < 60 ? 'just now' : s < 3600 ? `${Math.round(s / 60)}m ago` : s < 86400 ? `${Math.round(s / 3600)}h ago` : `${Math.round(s / 86400)}d ago`;
}
export const stamp = (t?: string | null) => (t ? new Date(t).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '–');
// a status as one of the pill colors
export const pill = (s: string) => ({ approved: 'live', sent: 'live', in_review: 'paused', dry_run: 'paused', draft: 'draft', archived: 'draft', failed: 'failed' } as Record<string, string>)[s] || '';
export const channelName = (c: string) => (c === 'direct_mail' ? 'Direct mail' : c === 'email' ? 'Email' : c === 'ad' ? 'Ad' : c === 'content_block' ? 'Content block' : c === 'image' ? 'Image' : c);
