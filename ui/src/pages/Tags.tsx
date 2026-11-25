// Tagging: the lists messages are filed under (Customer stage > Objective > Lifecycle journey, programs, journeys),
// and every free tag in use with how many assets of each kind carry it.
import { useEffect, useState } from 'react';
import { api, num, TagRow } from '../api';
import { useMe, useToast } from '../main';
import { useCopy } from '../components/Bits';

type Index = { tags: TagRow[]; taxonomy: Record<string, string[]>; filing: { field: string; list: string; label: string; values: { value: string; messages: number }[] }[] };

export default function Tags() {
  const toast = useToast();
  const { reload } = useMe();
  const [ix, setIx] = useState<Index | null>(null);
  const [adding, setAdding] = useState<Record<string, string>>({});
  const load = () => api<Index>('GET', '/api/tags').then(setIx).catch((e) => toast(e.message, true));
  useEffect(() => { load(); }, []);
  const saveList = async (list: string, values: string[]) => {
    try { await api('POST', '/api/taxonomy', { [list]: values }); load(); reload(); } catch (e: any) { toast(e.message, true); }
  };
  const copy = useCopy();
  if (!ix) return <div className="empty">Loading…</div>;
  // Everything that can go to Braze as a tag: the tags in use on emails and content blocks, and the filing values in use
  const forBraze = [...new Set([...ix.tags.filter((t) => t.emails + t.content_blocks > 0).map((t) => t.tag), ...ix.filing.flatMap((f) => f.values.filter((v) => v.messages > 0).map((v) => v.value))])];
  return (
    <div className="stack">
      <div><h1>Tags</h1><div className="muted">How every asset is filed and found. Filing is for messages; tags are free words on anything.</div></div>
      <div className="panel pad stack">
        <h3>Filing: Customer stage › Objective › Lifecycle journey</h3>
        <div className="small muted">The lists a message's filing is chosen from. A name typed on a message that isn't here yet is added. Taking one out of a list doesn't change the messages filed under it.</div>
        {ix.filing.map((f) => (
          <div key={f.field} className="field"><span className="label">{f.label}</span>
            <div className="tax-list">
              {f.values.map((v) => (
                <span key={v.value} className="tax-item"><a href={`#/?${f.field}=${encodeURIComponent(v.value)}`} style={{ color: 'inherit', textDecoration: 'none' }}>{v.value}</a><span className="n">{v.messages}</span>
                  <button title={v.messages ? 'Messages are filed under it: it stays on them' : 'Take it out of the list'} onClick={() => saveList(f.list, f.values.map((x) => x.value).filter((x) => x !== v.value))}>✕</button></span>))}
              {f.values.length === 0 && <span className="small muted">None yet.</span>}
              <input value={adding[f.list] || ''} onChange={(e) => setAdding({ ...adding, [f.list]: e.target.value })} placeholder={`Add a ${f.label.toLowerCase()}`} style={{ width: 220, height: 30 }}
                onKeyDown={(e) => { const v = (adding[f.list] || '').trim(); if (e.key === 'Enter' && v) { saveList(f.list, [...f.values.map((x) => x.value), v]); setAdding({ ...adding, [f.list]: '' }); } }} />
            </div>
          </div>))}
      </div>
      <div className="panel pad stack">
        <div className="row"><h3 className="grow">Tags Braze needs</h3><button className="btn sm" disabled={!forBraze.length} onClick={() => copy(forBraze.join('\n'), `${forBraze.length} tags copied`)}>Copy the list</button></div>
        <div className="small muted">Emails and content blocks go to Braze with their tags and their filing as Braze tags. Braze only takes tags it already has, and they can't be made from here: add each of these in Braze under Settings › Tags.
          Anything sent before a tag exists goes without tags, and its delivery says which were missing.</div>
        <div>{forBraze.length ? forBraze.map((t) => <span key={t} className="tag accent">{t}</span>) : <span className="small muted">Nothing is tagged or filed yet.</span>}</div>
      </div>
      <div className="panel pad">
        <h3>Tags in use</h3>
        {ix.tags.length === 0 ? <div className="empty">No tags yet. Add them on an image, a content block, a brand or a message.</div> : (
          <table className="list">
            <thead><tr><th>Tag</th><th>Assets</th><th>Emails</th><th>Direct mail</th><th>Ads</th><th>Images</th><th>Content blocks</th><th>Brands</th></tr></thead>
            <tbody>{ix.tags.map((t) => (
              <tr key={t.tag}><td><span className="tag accent">{t.tag}</span></td><td><b>{num(t.total)}</b></td>
                <td>{t.emails + t.direct_mail ? <a href={`#/?tag=${encodeURIComponent(t.tag)}`}>{t.emails}</a> : 0}</td>
                <td>{t.direct_mail ? <a href={`#/?tag=${encodeURIComponent(t.tag)}`}>{t.direct_mail}</a> : 0}</td>
                <td>{t.ads ? <a href={`#/?tag=${encodeURIComponent(t.tag)}`}>{t.ads}</a> : 0}</td>
                <td>{t.images ? <a href={`#/assets?tag=${encodeURIComponent(t.tag)}`}>{t.images}</a> : 0}</td>
                <td>{t.content_blocks ? <a href={`#/assets/blocks?tag=${encodeURIComponent(t.tag)}`}>{t.content_blocks}</a> : 0}</td>
                <td>{t.brands ? <a href="#/assets/brands">{t.brands}</a> : 0}</td></tr>))}
            </tbody>
          </table>)}
      </div>
    </div>
  );
}
