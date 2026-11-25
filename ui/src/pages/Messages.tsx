// Home: every email, direct mail piece and ad, found by its filing, tags, status and words. New ones start here.
import { useEffect, useState } from 'react';
import { ago, api, channelName, Message, num } from '../api';
import { useMe, useToast } from '../main';
import { filingLine, Id, SentChips, Status, TagList } from '../components/Bits';
import Modal, { CancelButton } from '../components/Modal';

type Overview = { emails: number; direct_mail: number; ads: number; approved: number; in_review: number; images: number; content_blocks: number; destinations: number; deliveries: number;
  out_of_date: { asset_type: string; asset_id: string; asset_name: string; asset_version: number; destination_name: string; brand_name: string; version: number }[] };
type Filters = { search: string; channel: string; status: string; stage: string; objective: string; lifecycle: string; program: string; journey: string; campaign_id: string; tag: string };
const NONE: Filters = { search: '', channel: '', status: '', stage: '', objective: '', lifecycle: '', program: '', journey: '', campaign_id: '', tag: '' };

export default function Messages() {
  const toast = useToast();
  const { me } = useMe();
  const [f, setF] = useState<Filters>(() => ({ ...NONE, ...Object.fromEntries([...new URLSearchParams(location.hash.split('?')[1] || '')].filter(([k]) => k in NONE)) }));
  const [items, setItems] = useState<Message[] | null>(null);
  const [over, setOver] = useState<Overview | null>(null);
  const [layout, setLayout] = useState<'cards' | 'table'>('cards');
  const [creating, setCreating] = useState<'email' | 'direct_mail' | 'ad' | null>(null);
  useEffect(() => {
    const q = new URLSearchParams(Object.entries(f).filter(([, v]) => v) as [string, string][]);
    const t = setTimeout(() => api<{ messages: Message[] }>('GET', `/api/messages?${q}`).then((r) => setItems(r.messages)).catch((e) => toast(e.message, true)), 200);
    return () => clearTimeout(t);
  }, [f]);
  useEffect(() => { api<Overview>('GET', '/api/overview').then(setOver).catch(() => {}); }, []);
  const set = (p: Partial<Filters>) => setF((x) => ({ ...x, ...p }));
  const filtered = Object.values(f).some(Boolean);
  return (
    <div className="stack">
      <div className="row wrap">
        <div className="grow"><h1>Messages</h1><div className="muted">Emails, direct mail and ads, built from the same images, content blocks and brand kit, tagged, and sent on to the tools and partners that deliver them.</div></div>
        <button className="btn" onClick={() => setCreating('ad')}>+ New ad</button>
        <button className="btn" onClick={() => setCreating('direct_mail')}>+ New direct mail</button>
        <button className="btn primary" onClick={() => setCreating('email')}>+ New email</button>
      </div>
      {over && (
        <div className="kpis">
          <div className="panel kpi"><div className="k">Emails</div><div className="v">{num(over.emails)}</div></div>
          <div className="panel kpi"><div className="k">Direct mail</div><div className="v">{num(over.direct_mail)}</div></div>
          <div className="panel kpi"><div className="k">Ads</div><div className="v">{num(over.ads)}</div></div>
          <div className="panel kpi"><div className="k">Approved</div><div className="v">{num(over.approved)}</div><div className="s">{over.in_review} in review</div></div>
          <a className="panel kpi" href="#/assets" style={{ textDecoration: 'none', color: 'inherit' }}><div className="k">Images · content blocks</div><div className="v">{num(over.images)} · {num(over.content_blocks)}</div></a>
          <a className="panel kpi" href="#/deliveries" style={{ textDecoration: 'none', color: 'inherit' }}><div className="k">Deliveries</div><div className="v">{num(over.deliveries)}</div><div className="s">to {over.destinations} destination{over.destinations === 1 ? '' : 's'}</div></a>
        </div>)}
      {over && over.out_of_date.length > 0 && (
        <div className="banner warn"><b>{over.out_of_date.length} out of date:</b> changed here since they were sent.{' '}
          {over.out_of_date.slice(0, 6).map((o, i) => <span key={i}>{i ? ' · ' : ''}<a href={o.asset_type === 'content_block' ? `#/assets/blocks/${o.asset_id}` : `#/message/${o.asset_id}/send`}>{o.asset_name}</a> ({o.destination_name} has v{o.version}, now v{o.asset_version})</span>)}</div>)}
      <div className="filters">
        <input placeholder="Search by name, subject, id, journey or tag" value={f.search} onChange={(e) => set({ search: e.target.value })} style={{ minWidth: 300 }} />
        <select value={f.channel} onChange={(e) => set({ channel: e.target.value })}><option value="">Email, direct mail and ads</option><option value="email">Email</option><option value="direct_mail">Direct mail</option><option value="ad">Ads</option></select>
        <select value={f.status} onChange={(e) => set({ status: e.target.value })}><option value="">Every status (not archived)</option>{me.statuses.map((s) => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}</select>
        {me.filing.map((x) => (
          <select key={x.field} value={f[x.field]} onChange={(e) => set({ [x.field]: e.target.value } as Partial<Filters>)}>
            <option value="">{x.label}: any</option>{(me.taxonomy[x.list] || []).map((v) => <option key={v} value={v}>{v}</option>)}
          </select>))}
        {f.tag && <span className="tag accent">tag: {f.tag} <a onClick={() => set({ tag: '' })} style={{ cursor: 'pointer' }}>✕</a></span>}
        {filtered && <button className="btn sm ghost" onClick={() => setF(NONE)}>Clear</button>}
        <span className="grow" />
        <div className="seg"><button className={layout === 'cards' ? 'on' : ''} onClick={() => setLayout('cards')}>Cards</button><button className={layout === 'table' ? 'on' : ''} onClick={() => setLayout('table')}>Table</button></div>
      </div>
      {items === null ? <div className="empty">Loading…</div> : items.length === 0 ? <div className="panel empty">No messages{filtered ? ' match' : ' yet'}.</div> : layout === 'cards' ? (
        <div className="msg-grid">
          {items.map((m) => (
            <a key={m.id} className="panel msg-card" href={`#/message/${m.id}`}>
              <div className="row"><span className="tag accent">{m.channel === 'direct_mail' ? (m.mail_type === 'letter' ? 'Letter' : `Postcard ${m.size}`) : m.channel === 'ad' ? `Ad · ${(m.platform_name || '').split(' (')[0]}` : 'Email'}</span><Status s={m.status} /><span className="small muted">v{m.version}</span><span className="grow" /><Id id={m.id} /></div>
              {m.channel === 'ad' && m.thumb && <img src={m.thumb} alt="" className="ad-thumb" loading="lazy" />}
              <div><b>{m.name}</b>{m.channel === 'ad' && <div className="small muted"><span className="subj" style={{ color: 'var(--ink)' }}>{m.headline || 'No headline'}</span> · {m.image_count} image{m.image_count === 1 ? '' : 's'}</div>}{m.channel === 'email' && <div className="small muted"><span className="subj" style={{ color: 'var(--ink)' }}>{m.subject || 'No subject'}</span>{m.preheader ? ` — ${m.preheader}` : ''}</div>}</div>
              <div className="small muted">{filingLine(m) || 'Not filed'}{m.program ? ` · ${m.program}` : ''}{m.journey ? <><br />Journey: {m.journey}</> : ''}{m.campaign_id ? <><br />Campaign <code>{m.campaign_id}</code></> : ''}</div>
              <div><TagList tags={m.tags} onPick={(t) => set({ tag: t })} /></div>
              <div className="foot"><SentChips sent={m.sent_to} /><span className="grow" /><span className="small muted">{ago(m.updated_at)}</span></div>
            </a>))}
        </div>
      ) : (
        <div className="panel pad table-scroll">
          <table className="list">
            <thead><tr><th>Message</th><th>Type</th><th>Status</th><th>Filing</th><th>Journey</th><th>Tags</th><th>Sent to</th><th>Changed</th></tr></thead>
            <tbody>{items.map((m) => (
              <tr key={m.id} className="pick" onClick={() => { location.hash = `#/message/${m.id}`; }}>
                <td><b>{m.name}</b><div className="small muted">{m.subject || m.headline}</div><Id id={m.id} /></td>
                <td className="small">{channelName(m.channel)}{m.channel === 'direct_mail' ? ` · ${m.mail_type === 'letter' ? 'letter' : m.size}` : m.channel === 'ad' ? ` · ${(m.platform_name || '').split(' (')[0]}` : ''}</td>
                <td><Status s={m.status} /> <span className="small muted">v{m.version}</span></td>
                <td className="small">{filingLine(m) || <span className="muted">Not filed</span>}{m.program && <div className="muted">{m.program}</div>}</td>
                <td className="small">{m.journey}{m.campaign_id && <div><code>{m.campaign_id}</code></div>}</td><td><TagList tags={m.tags} onPick={(t) => set({ tag: t })} /></td>
                <td><SentChips sent={m.sent_to} /></td><td className="small muted">{ago(m.updated_at)}<div>{m.updated_by}</div></td>
              </tr>))}
            </tbody>
          </table>
        </div>)}
      {creating && <NewMessage channel={creating} onClose={() => setCreating(null)} />}
    </div>
  );
}

function NewMessage({ channel, onClose }: { channel: 'email' | 'direct_mail' | 'ad'; onClose: () => void }) {
  const toast = useToast();
  const { me, reload } = useMe();
  const [platform, setPlatform] = useState('meta');
  const ad = channel === 'ad';
  const [name, setName] = useState('');
  const [type, setType] = useState<'postcard' | 'letter'>('postcard');
  const [size, setSize] = useState('6x9');
  const [busy, setBusy] = useState(false);
  const mail = channel === 'direct_mail';
  const create = async () => {
    setBusy(true);
    try {
      const m = await api<Message>('POST', '/api/messages', mail ? { channel, name, mail_type: type, size } : ad ? { channel, name, platform } : { channel, name, subject: name });
      reload(); location.hash = `#/message/${m.id}`;
      return true;
    } catch (e: any) { toast(e.message, true); setBusy(false); return false; }
  };
  return (
    <Modal narrow title={mail ? 'New direct mail piece' : ad ? 'New ad' : 'New email'} onClose={onClose}
      foot={<><CancelButton /><button className="btn primary" disabled={busy || !name.trim()} onClick={create}>{busy ? 'Making…' : 'Create and open'}</button></>}>
      <div className="stack">
        <label className="field"><span>Name</span><input value={name} onChange={(e) => setName(e.target.value)} placeholder={mail ? 'New leads postcard' : ad ? 'New leads: You\'re eligible (Meta)' : 'New leads 1: Welcome'} autoFocus
          onKeyDown={(e) => { if (e.key === 'Enter' && name.trim()) create(); }} />
          <div className="hint">{ad ? 'Then choose its images, write its words and set where it goes.' : mail ? 'It starts from the standard design, which you then change.' : 'It starts with a heading, some text and a button, and the default header and footer.'}</div></label>
        {ad && <label className="field"><span>Platform</span><select value={platform} onChange={(e) => setPlatform(e.target.value)}>{me.ad.platforms.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>}
        {mail && <div className="field"><span className="label">Mail piece</span>
          <div className="row"><div className="seg"><button className={type === 'postcard' ? 'on' : ''} onClick={() => setType('postcard')}>Postcard</button><button className={type === 'letter' ? 'on' : ''} onClick={() => setType('letter')}>Letter</button></div>
            {type === 'postcard' && <select value={size} onChange={(e) => setSize(e.target.value)} style={{ width: 110 }}>{['4x6', '6x9', '6x11'].map((x) => <option key={x} value={x}>{x} in</option>)}</select>}</div></div>}
      </div>
    </Modal>
  );
}
