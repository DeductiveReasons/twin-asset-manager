// Cognito sign-in (managed login, authorization code with PKCE). The ID token lives in sessionStorage for the tab;
// storage can be unavailable (private mode), so every read and write is guarded and the page falls back to memory.
import { getConfig } from './api';

const KEY = 'tam_token';
const VERIFIER = 'tam_pkce';
let memory: { token: string; exp: number } | null = null;

const store = {
  get(k: string) { try { return sessionStorage.getItem(k); } catch { return null; } },
  set(k: string, v: string) { try { sessionStorage.setItem(k, v); } catch { /* memory only */ } },
  del(k: string) { try { sessionStorage.removeItem(k); } catch { /* ignore */ } },
};

const redirect = () => `${location.origin}/`;
const b64url = (b: ArrayBuffer) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');

export function token(): string | null {
  if (!memory) { try { memory = JSON.parse(store.get(KEY) || 'null'); } catch { memory = null; } }
  return memory && memory.exp > Date.now() / 1000 + 30 ? memory.token : null;
}

export function email(): string {
  const t = token();
  if (!t) return '';
  try { return JSON.parse(atob(t.split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))).email || ''; } catch { return ''; }
}

let redirecting = false;
export async function signIn() {
  const c = getConfig();
  if (c.auth !== 'cognito' || redirecting) return;
  redirecting = true;
  const verifier = b64url(crypto.getRandomValues(new Uint8Array(32)).buffer);
  store.set(VERIFIER, verifier);
  const challenge = b64url(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier)));
  const q = new URLSearchParams({ response_type: 'code', client_id: c.client_id!, redirect_uri: redirect(), scope: 'openid email',
    code_challenge_method: 'S256', code_challenge: challenge, state: location.hash || '#/' });
  location.assign(`https://${c.cognito_domain}/oauth2/authorize?${q}`);
}

export function signOut() {
  const c = getConfig();
  memory = null; store.del(KEY);
  if (c.auth === 'cognito') location.assign(`https://${c.cognito_domain}/logout?client_id=${c.client_id}&logout_uri=${encodeURIComponent(redirect())}`);
}

/** Finishes a sign-in redirect (?code=...) if this page load is one. */
export async function completeSignIn() {
  const c = getConfig();
  const q = new URLSearchParams(location.search);
  const code = q.get('code');
  if (c.auth !== 'cognito' || !code) return;
  const r = await fetch(`https://${c.cognito_domain}/oauth2/token`, {
    method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ grant_type: 'authorization_code', client_id: c.client_id!, code, redirect_uri: redirect(), code_verifier: store.get(VERIFIER) || '' }),
  });
  store.del(VERIFIER);
  const data = await r.json();
  if (data.id_token) {
    const exp = Math.floor(Date.now() / 1000) + Number(data.expires_in || 3600);
    memory = { token: data.id_token, exp };
    store.set(KEY, JSON.stringify(memory));
  }
  history.replaceState(null, '', `/${q.get('state') || '#/'}`);
}
