import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';
import './extra.css';
import { api, getConfig, loadConfig, Me } from './api';
import { completeSignIn, email, signOut } from './auth';
import { hasUnsaved } from './guard';
import Messages from './pages/Messages';
import MessageView from './pages/MessageView';
import Assets from './pages/Assets';
import Destinations from './pages/Destinations';
import Deliveries from './pages/Deliveries';
import Tags from './pages/Tags';

type Toast = { msg: string; bad?: boolean } | null;
const ToastCtx = createContext<(msg: string, bad?: boolean) => void>(() => {});
export const useToast = () => useContext(ToastCtx);
const MeCtx = createContext<{ me: Me; reload: () => void }>({ me: null as any, reload: () => {} });
export const useMe = () => useContext(MeCtx);

export const Logo = () => (
  <svg viewBox="0 0 32 32" aria-hidden><rect x="4" y="9" width="17" height="17" rx="4" fill="#a5b4fc" /><rect x="11" y="5" width="17" height="17" rx="4" fill="#4f46e5" fillOpacity=".9" /></svg>
);

const NAV: [string, string][] = [['', 'Messages'], ['assets', 'Assets'], ['destinations', 'Destinations'], ['deliveries', 'Deliveries'], ['tags', 'Tags']];

function App() {
  const [hash, setHash] = useState(location.hash || '#/');
  const [toast, setToast] = useState<Toast>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [down, setDown] = useState('');
  const reload = useCallback(() => { api<Me>('GET', '/api/me').then(setMe).catch((e) => setDown(e.message)); }, []);
  useEffect(() => {
    let cur = location.hash || '#/';
    const on = () => {  // leaving an editor with unsaved changes asks first
      if (hasUnsaved() && location.hash !== cur && !confirm('You have changes that aren\'t saved. Leave without saving?')) { history.replaceState(null, '', cur); return; }
      cur = location.hash || '#/'; setHash(cur);
    };
    addEventListener('hashchange', on); return () => removeEventListener('hashchange', on);
  }, []);
  useEffect(reload, [reload]);
  useEffect(() => { if (!toast) return; const t = setTimeout(() => setToast(null), 4500); return () => clearTimeout(t); }, [toast]);

  const parts = hash.replace(/^#\/?/, '').split('?')[0].split('/');
  const section = parts[0] === 'message' ? '' : parts[0];
  let page: React.ReactNode;
  if (parts[0] === 'message' && parts[1]) page = <MessageView id={parts[1]} tab={parts[2]} key={parts[1]} />;
  else if (parts[0] === 'assets') page = <Assets tab={parts[1]} open={parts[2]} />;
  else if (parts[0] === 'destinations') page = <Destinations />;
  else if (parts[0] === 'deliveries') page = <Deliveries asset={parts[1]} />;
  else if (parts[0] === 'tags') page = <Tags />;
  else page = <Messages />;

  return (
    <ToastCtx.Provider value={(msg, bad = false) => setToast({ msg, bad })}>
      <header className="top">
        <a className="brand" href="#/"><Logo /> Twin Asset Manager</a>
        <nav className="nav">
          {NAV.map(([k, label]) => <a key={k} href={`#/${k}`} className={section === k ? 'on' : ''}>{label}</a>)}
        </nav>
        <div className="right">
          {getConfig().auth === 'cognito' ? <><span className="small muted">{email()}</span><button className="btn sm ghost" onClick={signOut}>Sign out</button></>
            : me && <span className="small muted">On this computer</span>}
        </div>
      </header>
      <main className="page">
        {down ? <div className="panel pad stack" style={{ maxWidth: 720 }}><h2>Can't reach the asset manager</h2><div className="banner bad">{down}</div></div>
          : !me ? <div className="empty">Loading…</div> : <MeCtx.Provider value={{ me, reload }}><PageGuard key={hash.split('/').slice(0, 3).join('/')}>{page}</PageGuard></MeCtx.Provider>}
      </main>
      {toast && <div className={`toast ${toast.bad ? 'bad' : ''}`} role="status">{toast.msg}</div>}
    </ToastCtx.Provider>
  );
}

// A page that breaks shows what broke and a way back, instead of a blank screen
class PageGuard extends React.Component<{ children: React.ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="panel pad stack" style={{ maxWidth: 640 }}>
        <h2>Something on this page broke</h2>
        <code className="small" style={{ whiteSpace: 'pre-wrap' }}>{String(this.state.error?.message || this.state.error)}</code>
        <div><button className="btn primary" onClick={() => location.reload()}>Reload</button></div>
      </div>);
  }
}

(async () => {
  await loadConfig();
  await completeSignIn().catch(() => {});
  createRoot(document.getElementById('root')!).render(<App />);
})();
