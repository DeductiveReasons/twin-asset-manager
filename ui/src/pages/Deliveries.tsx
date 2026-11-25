// The record of everything sent on: which asset and version, to which destination, for which brand, by whom, and what
// came back. Open one to see the request it made.
import { Fragment, useEffect, useState } from 'react';
import { api, channelName, Delivery, Destination, stamp } from '../api';
import { useToast } from '../main';
import { Id, Status } from '../components/Bits';
import { DeliveryRow } from '../components/SendPanel';

export default function Deliveries({ asset }: { asset?: string }) {
  const toast = useToast();
  const [rows, setRows] = useState<Delivery[] | null>(null);
  const [dests, setDests] = useState<Destination[]>([]);
  const [f, setF] = useState({ search: '', destination_id: '', status: '', asset_type: '' });
  const [open, setOpen] = useState('');
  useEffect(() => { api<{ destinations: Destination[] }>('GET', '/api/destinations').then((r) => setDests(r.destinations)).catch(() => {}); }, []);
  useEffect(() => {
    const q = new URLSearchParams(Object.entries({ ...f, asset_id: asset || '' }).filter(([, v]) => v) as [string, string][]);
    const t = setTimeout(() => api<{ deliveries: Delivery[] }>('GET', `/api/deliveries?${q}`).then((r) => setRows(r.deliveries)).catch((e) => toast(e.message, true)), 200);
    return () => clearTimeout(t);
  }, [f, asset]);
  const link = (d: Delivery) => (d.asset_type === 'image' ? '#/assets' : d.asset_type === 'content_block' ? `#/assets/blocks/${d.asset_id}` : `#/message/${d.asset_id}`);
  return (
    <div className="stack">
      <div><h1>Deliveries</h1><div className="muted">Everything sent to a destination, newest first.{asset && <> Only <code>{asset}</code>. <a href="#/deliveries">Show everything</a></>}</div></div>
      <div className="filters">
        <input placeholder="Search by asset, destination, person or id" value={f.search} onChange={(e) => setF({ ...f, search: e.target.value })} style={{ minWidth: 300 }} />
        <select value={f.destination_id} onChange={(e) => setF({ ...f, destination_id: e.target.value })}><option value="">Every destination</option>{dests.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
        <select value={f.asset_type} onChange={(e) => setF({ ...f, asset_type: e.target.value })}><option value="">Every kind of asset</option>{['email', 'direct_mail', 'ad', 'image', 'content_block'].map((t) => <option key={t} value={t}>{channelName(t)}</option>)}</select>
        <select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="">Sent, dry runs and failed</option><option value="sent">Sent</option><option value="dry_run">Dry runs</option><option value="failed">Failed</option></select>
      </div>
      {rows === null ? <div className="empty">Loading…</div> : rows.length === 0 ? <div className="panel empty">Nothing has been sent{Object.values(f).some(Boolean) || asset ? ' that matches' : ' yet. Open a message and use Send'}.</div> : (
        <div className="panel pad table-scroll">
          <table className="list">
            <thead><tr><th>When</th><th>Asset</th><th>Version</th><th>Destination</th><th>Brand</th><th>Result</th><th>By</th></tr></thead>
            <tbody>{rows.map((d) => (<Fragment key={d.id}>
              <tr className="pick" onClick={() => setOpen(open === d.id ? '' : d.id)}>
                <td className="small">{stamp(d.at)}<div><Id id={d.id} /></div></td>
                <td><a href={link(d)} onClick={(e) => e.stopPropagation()}><b>{d.asset_name}</b></a><div className="small muted">{channelName(d.asset_type)} · {d.asset_id}</div></td>
                <td>v{d.asset_version}</td><td>{d.destination_name}</td><td className="small">{d.brand_name || <span className="muted">None</span>}</td>
                <td><Status s={d.status} /></td><td className="small muted">{d.by}</td>
              </tr>
              {open === d.id && <tr><td colSpan={7} style={{ background: 'var(--line2)' }}><DeliveryRow d={d} open />{d.note && <div className="small" style={{ marginTop: 6 }}>Note: {d.note}</div>}</td></tr>}
            </Fragment>))}
            </tbody>
          </table>
        </div>)}
    </div>
  );
}
