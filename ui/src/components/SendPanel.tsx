// Sending one asset on: choose the destinations that take this kind of asset and the brand it's rendered for, send,
// and see what each one said. Below, where this asset is now (and which destinations have an older version).
import { useEffect, useState } from 'react';
import { ago, api, Check, Delivery, Destination, SentTo, stamp } from '../api';
import { useMe, useToast } from '../main';
import { Status, useCopy } from './Bits';

export function DeliveryRow({ d, open = false }: { d: Delivery; open?: boolean }) {
  const copy = useCopy();
  const [show, setShow] = useState(open);
  return (
    <div className="delivery">
      <div className="row wrap">
        <Status s={d.status} /><b>{d.destination_name}</b>{d.brand_name && <span className="tag">{d.brand_name}</span>}
        <span className="small muted grow">{d.detail}</span>
        {d.requests.length > 0 && <button className="btn sm ghost" onClick={() => setShow(!show)}>{show ? 'Hide' : 'Show'} the request</button>}
      </div>
      {d.link && <div className="row" style={{ marginTop: 6 }}><code className="wrap-code grow">{d.link}</code><button className="btn sm" onClick={() => copy(d.link!, 'Link copied')}>Copy</button>
        <a className="btn sm" href={d.link} target="_blank" rel="noreferrer">Open</a></div>}
      {show && d.requests.map((r, i) => (
        <div key={i} style={{ marginTop: 8 }}><div className="small"><b>{r.method}</b> <code>{r.url}</code></div>
          <pre className="req">{JSON.stringify(r.body, null, 1)}</pre></div>))}
    </div>
  );
}

export default function SendPanel({ assetType, assetId, sent, checks = [], dirty = false, onSent }: {
  assetType: string; assetId: string; sent: SentTo[]; checks?: Check[]; dirty?: boolean; onSent: () => void;
}) {
  const toast = useToast();
  const { me } = useMe();
  const [dests, setDests] = useState<Destination[] | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [brand, setBrand] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<Delivery[]>([]);
  useEffect(() => { api<{ destinations: Destination[] }>('GET', '/api/destinations').then((r) => setDests(r.destinations.filter((d) => d.accepts.includes(assetType)))).catch((e) => toast(e.message, true)); }, [assetType]);
  const stops = checks.filter((c) => c.level === 'stop');
  const toggle = (id: string) => setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));
  const send = async () => {
    setBusy(true);
    try {
      const r = await api<{ deliveries: Delivery[] }>('POST', '/api/deliveries', { asset_type: assetType, asset_id: assetId, destination_ids: chosen, brand_id: brand, note });
      setResults(r.deliveries);
      const bad = r.deliveries.filter((d) => d.status === 'failed').length;
      toast(bad ? `${bad} of ${r.deliveries.length} failed` : `Sent to ${r.deliveries.length} destination${r.deliveries.length === 1 ? '' : 's'}`, !!bad);
      onSent();
    } catch (e: any) { toast(e.message, true); } finally { setBusy(false); }
  };
  const last = (id: string) => sent.find((s) => s.destination_id === id && s.brand_id === brand);
  return (
    <div className="stack">
      {checks.length > 0 && <div className={`banner ${stops.length ? 'bad' : 'warn'}`}>{checks.map((c, i) => <div key={i}>{c.level === 'stop' ? '✕' : '!'} {c.text}</div>)}</div>}
      {dirty && <div className="banner warn">You have unsaved changes: what's sent is the saved version.</div>}
      {dests === null ? <div className="empty">Loading…</div> : dests.length === 0 ? (
        <div className="panel empty">No destination takes this kind of asset yet. <a href="#/destinations">Add one →</a></div>
      ) : (<>
        <div className="field"><span className="label">Send to</span>
          <div className="dest-pick">
            {dests.map((d) => {
              const l = last(d.id);
              return (
                <label key={d.id} className={`panel dest-opt ${chosen.includes(d.id) ? 'chosen' : ''}`}>
                  <input type="checkbox" checked={chosen.includes(d.id)} onChange={() => toggle(d.id)} />
                  <div className="grow"><div className="row"><b>{d.name}</b><span className="tag">{d.kind_name}</span>{!d.live && <span className="pill paused" title="No API key yet: the request is written out instead of sent">dry run</span>}</div>
                    <div className="small muted">{l ? `Has v${l.version}${l.current ? ' (the current version)' : ': out of date'}, sent ${ago(l.at)}${l.status === 'dry_run' ? ' as a dry run' : ''}` : 'Not sent here yet'}{brand ? ' for this brand' : ''}</div></div>
                </label>);
            })}
          </div>
        </div>
        <div className="grid2">
          <label className="field"><span>Rendered for</span>
            <select value={brand} onChange={(e) => setBrand(e.target.value)}><option value="">No brand</option>{me.brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
            <div className="hint">A brand's logo, color and content ({'{{account:key}}'}) are filled in. Each brand is its own copy at the destination.</div></label>
          <label className="field"><span>Note (optional)</span><input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why it's going out, for the record" /></label>
        </div>
        <div className="row"><button className="btn primary" disabled={busy || !chosen.length || stops.length > 0} onClick={send}>{busy ? 'Sending…' : `Send to ${chosen.length || ''} destination${chosen.length === 1 ? '' : 's'}`}</button>
          <a className="small" href={`#/deliveries/${assetId}`}>Every delivery of this asset →</a></div>
      </>)}
      {results.length > 0 && <div className="stack"><h3>What happened</h3>{results.map((d) => <DeliveryRow key={d.id} d={d} open={d.status === 'failed'} />)}</div>}
      {sent.length > 0 && (
        <div><h3>Where it is now</h3>
          <table className="list"><thead><tr><th>Destination</th><th>Brand</th><th>Version there</th><th>Sent</th><th>Its id there</th></tr></thead>
            <tbody>{sent.map((s) => (
              <tr key={s.destination_id + s.brand_id}><td><b>{s.destination_name}</b></td><td>{s.brand_name || <span className="muted">None</span>}</td>
                <td>v{s.version} {s.current ? <span className="pill live">current</span> : <span className="pill paused">out of date</span>}{s.status === 'dry_run' && <span className="pill draft" style={{ marginLeft: 4 }}>dry run</span>}</td>
                <td className="small muted">{stamp(s.at)} · {s.by}</td>
                <td className="small">{s.link ? <a href={s.link} target="_blank" rel="noreferrer">Package link</a> : Object.entries(s.remote).map(([k, v]) => <div key={k}><span className="muted">{k.replace(/_/g, ' ')}</span> <code>{v}</code></div>)}</td></tr>))}
            </tbody></table></div>)}
    </div>
  );
}
