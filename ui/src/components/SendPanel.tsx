// Sending one asset on: choose the destinations that take this kind of asset and the brand it's rendered for, send,
// and see what each one said. Below, where this asset is now (and which destinations have an older version).
import { useEffect, useState } from 'react';
import { ago, api, channelName, Check, Delivery, Destination, SendPreview, SentTo, stamp } from '../api';
import { useMe, useToast } from '../main';
import { Status, useCopy } from './Bits';

export function DeliveryRow({ d, open = false }: { d: Delivery; open?: boolean }) {
  const copy = useCopy();
  const [show, setShow] = useState(open);
  return (
    <div className="delivery">
      <div className="row wrap">
        <Status s={d.status} /><b>{d.destination_name}</b>{d.sent_with && <span className="tag accent" title={`Sent along with ${d.sent_with}`}>{channelName(d.asset_type)}: {d.asset_name}</span>}{d.brand_name && <span className="tag">{d.brand_name}</span>}
        <span className="small muted grow">{d.detail}</span>
        {d.requests.length > 0 && <button className="btn sm ghost" onClick={() => setShow(!show)}>{show ? 'Hide' : 'Show'} the request</button>}
      </div>
      {((d.tags_sent || []).length > 0 || (d.tags_dropped || []).length > 0) && (
        <div className="small" style={{ marginTop: 6 }}>
          {(d.tags_sent || []).length > 0 && <><span className="muted">{d.status === 'dry_run' ? 'Would be tagged' : 'Tagged'}</span> {d.tags_sent!.map((t) => <span key={t} className="tag accent">{t}</span>)}</>}
          {(d.tags_dropped || []).length > 0 && <><span style={{ color: 'var(--warn)', fontWeight: 650 }}>Went without tags: add these in Braze, then send again</span> {d.tags_dropped!.map((t) => <span key={t} className="tag">{t}</span>)}</>}
        </div>)}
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
  const [pre, setPre] = useState<SendPreview | null>(null);
  const [blocks, setBlocks] = useState<'' | 'named' | 'all'>('');
  useEffect(() => { api<SendPreview>('GET', `/api/deliveries/preview?asset_type=${assetType}&asset_id=${assetId}`).then(setPre).catch(() => {}); }, [assetType, assetId, sent]);
  useEffect(() => { api<{ destinations: Destination[] }>('GET', '/api/destinations').then((r) => setDests(r.destinations.filter((d) => d.accepts.includes(assetType)))).catch((e) => toast(e.message, true)); }, [assetType]);
  const stops = checks.filter((c) => c.level === 'stop');
  const toggle = (id: string) => setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));
  const send = async () => {
    setBusy(true);
    try {
      const r = await api<{ deliveries: Delivery[] }>('POST', '/api/deliveries', { asset_type: assetType, asset_id: assetId, destination_ids: chosen, brand_id: brand, note, blocks });
      setResults(r.deliveries);
      const bad = r.deliveries.filter((d) => d.status === 'failed').length;
      toast(bad ? `${bad} of ${r.deliveries.length} failed` : `${r.deliveries.length} sent`, !!bad);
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
        {pre && (
          <div className="field"><span className="label">Tagging that goes with it</span>
            <div>{pre.tagging.length ? pre.tagging.map((t) => <span key={t} className="tag accent">{t}</span>) : <span className="small muted">None: it has no tags{assetType === 'image' || assetType === 'content_block' ? '' : ' and no filing'}.</span>}</div>
            <div className="hint">Its tags{assetType === 'image' || assetType === 'content_block' ? '' : ' and its filing'}. Braze takes them as Braze tags (each must be in Braze already, under Settings › Tags: one it doesn't have, and the asset goes without tags and says so); an API endpoint and a package link get them in the package.
              {assetType === 'content_block' && ' A content block is filed under every email it\'s in: their campaign ids, journeys and stages.'}</div>
          </div>)}
        {assetType === 'email' && dests.some((d) => chosen.includes(d.id) && d.kind === 'braze' && d.settings.link_blocks !== false) && (
          <div className="banner info">In Braze this email is built out of Content Blocks: each of its blocks goes first (only the ones Braze doesn't have this version of), then a template that points at them.
            Change a block later and Braze gets it once, for every email that uses it. Each email's links still carry its own campaign id and UTM tags.</div>)}
        {assetType === 'email' && pre?.blocks && (
          <label className="field"><span>Its content blocks</span>
            <select value={blocks} onChange={(e) => setBlocks(e.target.value as any)}>
              <option value="">Only the email</option>
              <option value="named">The email and its {pre.blocks.named} named content block{pre.blocks.named === 1 ? '' : 's'}</option>
              <option value="all">The email and all {pre.blocks.all} of its content blocks (the subject line and preheader too)</option>
            </select>
            <div className="hint">For destinations that don't build the email out of its blocks already. Each content block goes to the ones that take content blocks, filed under every email it's in. A named block is one a person made or named in the library.</div></label>)}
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
          <table className="list"><thead><tr><th>Destination</th><th>Brand</th><th>Version there</th><th>Sent</th><th>Its id and tags there</th></tr></thead>
            <tbody>{sent.map((s) => (
              <tr key={s.destination_id + s.brand_id}><td><b>{s.destination_name}</b></td><td>{s.brand_name || <span className="muted">None</span>}</td>
                <td>v{s.version} {s.current ? <span className="pill live">current</span> : <span className="pill paused">out of date</span>}{s.status === 'dry_run' && <span className="pill draft" style={{ marginLeft: 4 }}>dry run</span>}</td>
                <td className="small muted">{stamp(s.at)} · {s.by}</td>
                <td className="small">{s.link ? <a href={s.link} target="_blank" rel="noreferrer">Package link</a> : Object.entries(s.remote).map(([k, v]) => <div key={k}><span className="muted">{k.replace(/_/g, ' ')}</span> <code>{v}</code></div>)}
                  {(s.tags_sent || []).length > 0 && <div>{s.tags_sent!.map((t) => <span key={t} className="tag accent">{t}</span>)}</div>}
                  {(s.tags_dropped || []).length > 0 && <div style={{ color: 'var(--warn)' }}>Without tags: add {s.tags_dropped!.join(', ')} in Braze</div>}</td></tr>))}
            </tbody></table></div>)}
    </div>
  );
}
