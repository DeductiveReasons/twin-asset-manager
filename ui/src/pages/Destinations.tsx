// The downstream tools and partners assets are sent to: add one, give it its key (typed in, never shown again), test
// it. Without a key a destination is a dry run: sending to it writes the request out instead.
import { useEffect, useState } from 'react';
import { ago, api, Delivery, Destination, DestKind } from '../api';
import { useMe, useToast } from '../main';
import { isChanged } from '../guard';
import { Id } from '../components/Bits';
import Modal, { CancelButton } from '../components/Modal';

export default function Destinations() {
  const toast = useToast();
  const { me } = useMe();
  const [data, setData] = useState<{ destinations: Destination[]; kinds: DestKind[] } | null>(null);
  const [editing, setEditing] = useState<Destination | DestKind | null>(null);
  const [adding, setAdding] = useState(false);
  const [stale, setStale] = useState<Record<string, number>>({});
  const [syncing, setSyncing] = useState('');
  const load = () => {
    api<{ destinations: Destination[]; kinds: DestKind[] }>('GET', '/api/destinations').then(setData).catch((e) => toast(e.message, true));
    api<{ out_of_date: { destination_id: string }[] }>('GET', '/api/overview').then((r) => {
      const n: Record<string, number> = {}; r.out_of_date.forEach((o) => { n[o.destination_id] = (n[o.destination_id] || 0) + 1; }); setStale(n);
    }).catch(() => {});
  };
  useEffect(() => { load(); }, []);
  const sync = async (d: Destination) => {
    setSyncing(d.id);
    try {
      const r = await api<{ deliveries: Delivery[]; left: number }>('POST', `/api/destinations/${d.id}/sync`);
      const bad = r.deliveries.filter((x) => x.status === 'failed').length;
      toast(`${r.deliveries.length - bad} sent to ${d.name}${bad ? `, ${bad} failed` : ''}${r.left ? `; ${r.left} more to go: press it again` : ''}`, !!bad);
      load();
    } catch (e: any) { toast(e.message, true); } finally { setSyncing(''); }
  };
  const names = Object.fromEntries(me.asset_types.map((t) => [t.type, t.name]));
  return (
    <div className="stack">
      <div className="row wrap">
        <div className="grow"><h1>Destinations</h1><div className="muted">Where assets go once they're ready: the tools that send them and the partners that print them.</div></div>
        <button className="btn primary" onClick={() => setAdding(true)}>+ New destination</button>
      </div>
      {!data ? <div className="empty">Loading…</div> : data.destinations.length === 0 ? <div className="panel empty">No destinations yet. Add one to send assets on.</div> : (
        <div className="kit-grid">
          {data.destinations.map((d) => (
            <div key={d.id} className="panel dest-card pick" onClick={() => setEditing(d)}>
              <div className="row"><b className="grow">{d.name}</b><span className="tag accent">{d.kind_name}</span></div>
              <div className="row small wrap" style={{ gap: 6 }}><Id id={d.id} />{d.live ? <span className="pill live">{d.kind === 'share' ? 'ready' : 'connected'}</span> : <span className="pill paused" title="No API key yet: requests are written out instead of sent">dry run</span>}</div>
              <div className="small muted">{d.about}</div>
              {d.endpoint && <div className="small mono" style={{ wordBreak: 'break-all' }}>{d.endpoint}</div>}
              <div>{d.accepts.map((t) => <span key={t} className="tag">{names[t] || t}</span>)}</div>
              {d.kind === 'braze' && <div className="small"><b>Pipeline</b> {d.settings.auto_sync !== false ? 'on: what Braze has is sent again when it changes here' : 'off: nothing goes by itself'}
                {d.settings.auto_approved ? ', and emails go when they\'re approved' : ''}. {d.settings.link_blocks !== false ? 'Emails are built out of Content Blocks.' : 'Emails go as whole HTML.'}</div>}
              {stale[d.id] > 0 && <div className="row small" onClick={(e) => e.stopPropagation()}><span className="pill paused">{stale[d.id]} out of date</span>
                <button className="btn sm" disabled={syncing === d.id} onClick={() => sync(d)}>{syncing === d.id ? 'Sending…' : 'Sync now'}</button></div>}
              {d.notes && <div className="small">{d.notes}</div>}
              <div className="small muted" style={{ marginTop: 'auto' }}>Changed {ago(d.updated_at)} · <a href="#/deliveries" onClick={(e) => e.stopPropagation()}>its deliveries →</a></div>
            </div>))}
        </div>)}
      {adding && data && (
        <Modal title="What kind of destination?" onClose={() => setAdding(false)}>
          <div className="kit-grid">
            {data.kinds.map((k) => (
              <div key={k.kind} className="panel dest-card pick" onClick={() => { setAdding(false); setEditing(k); }}>
                <b>{k.name}</b><div className="small muted">{k.about}</div><div>{k.accepts.map((t) => <span key={t} className="tag">{names[t] || t}</span>)}</div>
              </div>))}
          </div>
        </Modal>)}
      {editing && <DestEditor x={'id' in editing ? editing : undefined} kind={'id' in editing ? data!.kinds.find((k) => k.kind === editing.kind)! : editing}
        onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load(); }} onChanged={load} />}
    </div>
  );
}

function DestEditor({ x, kind, onClose, onSaved, onChanged }: { x?: Destination; kind: DestKind; onClose: () => void; onSaved: () => void; onChanged: () => void }) {
  const toast = useToast();
  const init = { name: x?.name || kind.name, notes: x?.notes || '', settings: Object.fromEntries(kind.fields.map((f) => [f.key, x?.settings?.[f.key] ?? (f.kind === 'bool' ? false : f.kind === 'number' ? f.default : '')])) as Record<string, any> };
  const [f, setF] = useState(init);
  const [key, setKey] = useState('');
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [confirmDel, setConfirmDel] = useState(false);
  const dirty = !x || !!key || isChanged(f, init);
  const save = async () => {
    try {
      const body = { ...f, kind: kind.kind, ...(key ? { api_key: key } : {}) };
      await api(x ? 'PATCH' : 'POST', x ? `/api/destinations/${x.id}` : '/api/destinations', body);
      toast(x ? 'Saved' : 'Destination added'); onSaved(); return true;
    } catch (e: any) { toast(e.message, true); return false; }
  };
  const clearKey = async () => { try { await api('PATCH', `/api/destinations/${x!.id}`, { clear_api_key: true }); toast('Key removed: it\'s a dry run again'); onSaved(); } catch (e: any) { toast(e.message, true); } };
  const test = async () => { setTesting(true); try { setResult(await api('POST', `/api/destinations/${x!.id}/test`)); onChanged(); } catch (e: any) { setResult({ ok: false, message: e.message }); } finally { setTesting(false); } };
  const del = async () => { try { await api('DELETE', `/api/destinations/${x!.id}`); toast('Destination deleted'); onSaved(); } catch (e: any) { toast(e.message, true); } };
  const setS = (k: string, v: any) => setF({ ...f, settings: { ...f.settings, [k]: v } });
  return (
    <Modal narrow title={x ? `${kind.name}: ${x.name}` : `New ${kind.name} destination`} onClose={onClose} dirty={dirty} onSave={save}
      foot={confirmDel ? <><span className="small" style={{ color: 'var(--bad)', marginRight: 'auto' }}>Delete it? Its deliveries stay in the record.</span><button className="btn" onClick={() => setConfirmDel(false)}>Keep</button><button className="btn danger solid" onClick={del}>Delete</button></>
        : <>{x && <button className="btn danger" style={{ marginRight: 'auto' }} onClick={() => setConfirmDel(true)}>Delete</button>}
          {x && kind.needs_key && <button className="btn" disabled={testing || dirty} title={dirty ? 'Save first' : 'Checks it answers with its key, without sending an asset'} onClick={test}>{testing ? 'Testing…' : 'Test'}</button>}
          <CancelButton /><button className="btn primary" disabled={!f.name.trim()} onClick={save}>{x ? 'Save' : 'Add'}</button></>}>
      <div className="stack">
        <div className="small muted">{kind.about}</div>
        <label className="field"><span>Name</span><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} autoFocus={!x} /></label>
        {kind.fields.map((fld) => fld.kind === 'bool' ? (
          <label key={fld.key} className="row small" style={{ gap: 6 }}><input type="checkbox" style={{ width: 'auto' }} checked={!!f.settings[fld.key]} onChange={(e) => setS(fld.key, e.target.checked)} />{fld.label}</label>
        ) : (
          <label key={fld.key} className="field"><span>{fld.label}</span>
            <input type={fld.kind === 'number' ? 'number' : 'text'} value={f.settings[fld.key] ?? ''} placeholder={fld.placeholder} onChange={(e) => setS(fld.key, fld.kind === 'number' ? Number(e.target.value) : e.target.value)} /></label>))}
        {kind.kind === 'lob' && <div className="small muted">Lob's address is fixed: <code>https://api.lob.com/v1</code>. A test key (test_…) makes templates without printing anything.</div>}
        {kind.needs_key && (
          <label className="field"><span>API key</span>
            <input type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="new-password"
              placeholder={x?.api_key?.set ? `Saved${x.api_key.last4 ? ` (ends ${x.api_key.last4})` : ''}: type a new one to replace it` : 'None yet: a dry run until it has one'} />
            <div className="hint">Kept apart from everything else and never shown again. Without one, sending here writes the request out instead of sending it (a dry run), so you can see exactly what would go.
              {x?.api_key?.set && <> <a onClick={clearKey} style={{ cursor: 'pointer' }}>Remove the key</a></>}</div></label>)}
        <label className="field"><span>Notes</span><textarea rows={2} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} placeholder="Who owns it, what it's for" /></label>
        {result && <div className={`banner ${result.ok ? 'info' : 'bad'}`}>{result.message}</div>}
      </div>
    </Modal>
  );
}
