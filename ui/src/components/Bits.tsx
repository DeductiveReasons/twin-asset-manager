// Small pieces every page uses: an id you can copy, tags, a status, the filing fields, where an asset has been sent.
import { useEffect, useState } from 'react';
import { ago, api, Filing, Image, pill, SentTo, uploadImage, words } from '../api';
import { useMe, useToast } from '../main';
import Modal from './Modal';

export function useCopy() {
  const toast = useToast();
  return async (text: string, what = 'Copied') => { try { await navigator.clipboard.writeText(text); toast(what); } catch { toast('Copy failed; select it instead', true); } };
}

export function Id({ id }: { id: string }) {
  const copy = useCopy();
  return <code className="id-chip" title="Click to copy" onClick={(e) => { e.stopPropagation(); e.preventDefault(); copy(id, `${id} copied`); }}>{id}</code>;
}

export const TagList = ({ tags, onPick }: { tags: string[]; onPick?: (t: string) => void }) => (
  <>{tags.map((t) => <span key={t} className={`tag ${onPick ? 'pick' : ''}`} onClick={onPick ? (e) => { e.stopPropagation(); onPick(t); } : undefined}>{t}</span>)}</>
);

export const Status = ({ s }: { s: string }) => <span className={`pill ${pill(s)}`}>{words(s)}</span>;

/** Customer stage > Objective > Lifecycle journey, the program, the journey and the campaign id: chosen from the taxonomy, or typed in new. */
export function FilingFields({ value, onChange }: { value: Filing; onChange: (p: Partial<Filing>) => void }) {
  const { me } = useMe();
  return (
    <div className="grid3">
      {me.filing.map((f) => (
        <label className="field" key={f.field}><span>{f.label}</span>
          <input list={`tax-${f.list}`} value={value[f.field] || ''} onChange={(e) => onChange({ [f.field]: e.target.value } as Partial<Filing>)}
            placeholder={f.field === 'journey' ? 'The journey this belongs to' : f.field === 'campaign_id' ? 'The campaign it runs in' : 'Not filed'} />
          <datalist id={`tax-${f.list}`}>{(me.taxonomy[f.list] || []).map((v) => <option key={v} value={v} />)}</datalist>
        </label>))}
    </div>
  );
}

export const filingLine = (m: Filing) => [m.stage, m.objective, m.lifecycle].filter(Boolean).join(' › ');

/** Where an asset has gone: one chip per destination, amber when that destination has an older version. */
export function SentChips({ sent }: { sent: SentTo[] }) {
  if (!sent.length) return <span className="small muted">Not sent anywhere yet</span>;
  return (
    <>{sent.map((s) => (
      <span key={s.destination_id + s.brand_id} className={`pill ${!s.current ? 'paused' : s.status === 'dry_run' ? 'draft' : 'live'}`}
        title={`${s.status === 'dry_run' ? 'Dry run' : 'Sent'} v${s.version} ${ago(s.at)} by ${s.by}${s.brand_name ? ` for ${s.brand_name}` : ''}${s.current ? '' : ': out of date, the asset has changed since'}`}>
        {s.destination_name}{s.brand_name ? ` · ${s.brand_name}` : ''} v{s.version}{!s.current ? ' · out of date' : s.status === 'dry_run' ? ' · dry run' : ''}
      </span>))}</>
  );
}

/** Choose an image (or upload one). */
export function AssetPicker({ current, onPick, onClose }: { current?: string; onPick: (a: Image) => void; onClose: () => void }) {
  const toast = useToast();
  const [items, setItems] = useState<Image[] | null>(null);
  const [search, setSearch] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => api<{ images: Image[] }>('GET', `/api/images?search=${encodeURIComponent(search)}`).then((r) => setItems(r.images)).catch((e) => toast(e.message, true)), 200);
    return () => clearTimeout(t);
  }, [search]);
  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    setBusy(true);
    try { onPick(await uploadImage(files[0])); } catch (e: any) { toast(e.message, true); } finally { setBusy(false); }
  };
  return (
    <Modal title="Choose an image" onClose={onClose}>
      <div className="row" style={{ marginBottom: 14 }}>
        <input placeholder="Search by name, tag or id" value={search} onChange={(e) => setSearch(e.target.value)} autoFocus />
        <label className={`btn primary ${busy ? 'disabled' : ''}`} style={{ whiteSpace: 'nowrap' }}>{busy ? 'Uploading…' : 'Upload new'}
          <input type="file" accept="image/png,image/jpeg,image/gif,image/webp" hidden onChange={(e) => upload(e.target.files)} /></label>
      </div>
      {items === null ? <div className="empty">Loading…</div> : items.length === 0 ? <div className="empty">No images{search ? ' match' : ' yet'}. Upload one.</div> : (
        <div className="assets">
          {items.map((a) => (
            <div key={a.id} className={`panel asset pick ${a.id === current ? 'chosen' : ''}`} onClick={() => onPick(a)}>
              <div className="thumb"><img src={a.url} alt={a.alt || a.name} loading="lazy" /></div>
              <div className="meta"><div className="bold">{a.name}</div><div className="small muted">{a.width}×{a.height}</div><div><TagList tags={a.tags} /></div></div>
            </div>))}
        </div>)}
    </Modal>
  );
}
