// Content blocks: the library (cb_...). Every block in every email comes from here: the same content is one content
// block however many emails use it, and changing it here changes every email that uses it (each becomes a new
// version). Subject lines and preheaders are content blocks too.
import { useEffect, useState } from 'react';
import { api, Block, LibraryBlock } from '../api';
import { useToast } from '../main';
import { isChanged } from '../guard';
import { AssetPicker, Id, SentChips, TagList } from './Bits';
import Modal, { CancelButton } from './Modal';
import SendPanel from './SendPanel';

export const BLOCK_TYPES: Block['type'][] = ['image', 'heading', 'text', 'button', 'divider', 'spacer'];
export const LINE_TYPES: Block['type'][] = ['subject', 'preheader'];
export const isLine = (t?: string) => t === 'subject' || t === 'preheader';
export const typeName = (t: string) => (t === 'subject' ? 'subject line' : t);
export const NEW_BLOCK: Record<string, Block> = {
  image: { type: 'image', asset_id: '', alt: '', link: '', width: 'full' },
  heading: { type: 'heading', text: 'A clear headline', level: 1 },
  text: { type: 'text', text: "Hi {{${first_name} | default: 'there'}},\n\nWrite your message here." },
  button: { type: 'button', text: 'Get started', url: 'https://', color: '' },
  divider: { type: 'divider' },
  spacer: { type: 'spacer', height: 24 },
  subject: { type: 'subject', text: '' }, preheader: { type: 'preheader', text: '' },
};

function Align({ b, onChange }: { b: Block; onChange: (p: Partial<Block>) => void }) {
  return (
    <select value={b.align || (b.type === 'button' ? 'center' : 'left')} onChange={(e) => onChange({ align: e.target.value })} style={{ width: 96 }}>
      <option value="left">Left</option><option value="center">Center</option><option value="right">Right</option>
    </select>);
}

export function BlockFields({ b, thumb, onChange, onPick }: { b: Block; thumb?: string; onChange: (p: Partial<Block>) => void; onPick: () => void }) {
  if (isLine(b.type)) return <input value={b.text || ''} onChange={(e) => onChange({ text: e.target.value })} placeholder={b.type === 'subject' ? 'The subject line' : 'The preview line after the subject in the inbox'} />;
  if (b.type === 'image') return (
    <div className="row" style={{ alignItems: 'flex-start' }}>
      <div className="asset" style={{ width: 120, flex: 'none' }}>
        <div className="thumb" style={{ borderRadius: 8, cursor: 'pointer' }} onClick={onPick}>{thumb ? <img src={thumb} alt="" /> : <span className="small muted">No image</span>}</div>
      </div>
      <div className="grow stack" style={{ marginTop: 0 }}>
        <div className="row"><button className="btn sm" onClick={onPick}>{b.asset_id ? 'Change image' : 'Choose image'}</button>
          <select value={b.width || 'full'} onChange={(e) => onChange({ width: e.target.value })} style={{ width: 170 }}><option value="full">Full width</option><option value="padded">With margins</option><option value="150">Small, 150px (signature)</option><option value="300">Medium, 300px</option></select></div>
        <input placeholder="Alt text (what the image shows)" value={b.alt || ''} onChange={(e) => onChange({ alt: e.target.value })} />
        <input placeholder="Link (optional)" value={b.link || ''} onChange={(e) => onChange({ link: e.target.value })} />
      </div>
    </div>);
  if (b.type === 'heading') return (
    <div className="row"><input value={b.text || ''} onChange={(e) => onChange({ text: e.target.value })} />
      <select value={b.level || 1} onChange={(e) => onChange({ level: Number(e.target.value) })} style={{ width: 90 }}><option value={1}>Large</option><option value={2}>Medium</option><option value={3}>Small</option></select>
      <Align b={b} onChange={onChange} /></div>);
  if (b.type === 'text') return (
    <div><textarea value={b.text || ''} onChange={(e) => onChange({ text: e.target.value })} rows={4} />
      <div className="row"><label className="row small" style={{ gap: 4 }}><input type="checkbox" style={{ width: 'auto' }} checked={b.size === 'small'} onChange={(e) => onChange({ size: e.target.checked ? 'small' : '' })} />small print</label>
        <div className="hint grow">**bold** · Liquid like <code>{"{{${first_name} | default: 'there'}}"}</code> is left for the tool that sends it · <code>{'{{account:name}}'}</code> is the brand's</div><Align b={b} onChange={onChange} /></div></div>);
  if (b.type === 'button') return (
    <div className="grid3">
      <input placeholder="Button text" value={b.text || ''} onChange={(e) => onChange({ text: e.target.value })} />
      <input placeholder="https://…" value={b.url || ''} onChange={(e) => onChange({ url: e.target.value })} />
      <div className="row">
        <label className="row small" title="Use each brand's color" style={{ gap: 4 }}><input type="checkbox" checked={!b.color} style={{ width: 'auto' }}
          onChange={(e) => onChange({ color: e.target.checked ? '' : '#4f46e5' })} />brand</label>
        {b.color && <input type="color" value={b.color} onChange={(e) => onChange({ color: e.target.value })} style={{ width: 40, padding: 2, height: 34 }} />}
        <Align b={b} onChange={onChange} />
      </div>
    </div>);
  if (b.type === 'spacer') return <div className="row"><span className="small muted">Height</span><input type="number" value={b.height || 24} style={{ width: 100 }} onChange={(e) => onChange({ height: Number(e.target.value) || 24 })} /><span className="small muted">px</span></div>;
  return <div className="small muted">A thin line between sections.</div>;
}

/** A content block's look, on its own. */
export function BlockPreview({ block, height = 140 }: { block: Block; height?: number }) {
  const [html, setHtml] = useState('');
  const line = isLine(block.type);
  useEffect(() => {
    if (line) return;
    const t = setTimeout(() => api<{ html: string }>('POST', '/api/preview', { blocks: [block], part: 'blocks' }).then((r) => setHtml(r.html)).catch(() => {}), 200);
    return () => clearTimeout(t);
  }, [JSON.stringify(block)]);
  if (line) return (
    <div className="preview-box kit-preview" style={{ height: 'auto', padding: 12, background: '#fff' }}>
      <div className="small muted">In the inbox</div>
      <div style={{ fontWeight: block.type === 'subject' ? 700 : 400, color: block.type === 'subject' ? 'var(--ink)' : 'var(--muted)', marginTop: 4 }}>{block.text || (block.type === 'subject' ? 'The subject line' : 'The preheader')}</div>
    </div>);
  return <div className="preview-box kit-preview" style={{ height }}><iframe srcDoc={html} sandbox="allow-same-origin" title="Content block" /></div>;
}

export function useLibrary(search = '', type = '', tag = '') {
  const toast = useToast();
  const [items, setItems] = useState<LibraryBlock[] | null>(null);
  const load = () => api<{ blocks: LibraryBlock[] }>('GET', `/api/content-blocks?search=${encodeURIComponent(search)}&type=${type}&tag=${encodeURIComponent(tag)}`)
    .then((r) => setItems(r.blocks)).catch((e) => toast(e.message, true));
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t); }, [search, type, tag]);
  return { items, load };
}

export function ContentLibrary({ open, tag = '' }: { open?: string; tag?: string }) {
  const [search, setSearch] = useState('');
  const [type, setType] = useState('');
  const [named, setNamed] = useState(false);
  const { items, load } = useLibrary(search, type, tag);
  const [editing, setEditing] = useState<LibraryBlock | 'new' | null>(null);
  useEffect(() => { if (open && items) { const x = items.find((i) => i.content_block_id === open); if (x) setEditing(x); } }, [open, items === null]);
  const shown = (items || []).filter((x) => !named || !x.auto);
  return (
    <div className="stack">
      <div className="row wrap">
        <input placeholder="Search by name, id, words or tag" value={search} onChange={(e) => setSearch(e.target.value)} style={{ maxWidth: 360 }} />
        <select value={type} onChange={(e) => setType(e.target.value)} style={{ width: 150 }}><option value="">Every type</option>{[...LINE_TYPES, ...BLOCK_TYPES].map((t) => <option key={t} value={t}>{typeName(t)}</option>)}</select>
        <label className="row small" style={{ gap: 4 }}><input type="checkbox" style={{ width: 'auto' }} checked={named} onChange={(e) => setNamed(e.target.checked)} />Only ones a person named</label>
        <span className="grow" />
        <button className="btn primary" onClick={() => setEditing('new')}>+ New content block</button>
      </div>
      <div className="small muted">Every block in every email comes from here: the same content is one content block however many emails use it, and changing it here changes every email that uses it.
        A block written in an email joins the library when the email is saved. Each has a content block id (cb_…) and can be sent to a destination by itself.</div>
      {items === null ? <div className="empty">Loading…</div> : shown.length === 0 ? <div className="panel empty">No content blocks{search || type || tag ? ' match' : ' yet'}.</div> : (
        <div className="kit-grid">
          {shown.map((x) => (
            <div key={x.content_block_id} className="panel kit-card pick" onClick={() => setEditing(x)}>
              <div className="row" style={{ marginBottom: 6 }}><b className="grow">{x.name}</b><span className="tag">{typeName(x.block_type)}</span></div>
              <div className="row small wrap" style={{ marginBottom: 8, gap: 6 }}>
                <Id id={x.content_block_id} /><span className="muted">v{x.version} · {x.emails} email{x.emails === 1 ? '' : 's'}</span><TagList tags={x.tags} />
              </div>
              <BlockPreview block={x.block} />
            </div>))}
        </div>)}
      {editing && <LibraryEditor x={editing === 'new' ? undefined : editing} onClose={() => { setEditing(null); load(); }} onSaved={() => { setEditing(null); load(); }} />}
    </div>
  );
}

export function LibraryEditor({ x, onClose, onSaved }: { x?: LibraryBlock; onClose: () => void; onSaved: (b: LibraryBlock) => void }) {
  const toast = useToast();
  const init = { name: x?.name || '', tags: (x?.tags || []).join(', '), block: { ...(x?.block || NEW_BLOCK.text) } as Block };
  const [f, setF] = useState(init);
  const [picking, setPicking] = useState(false);
  const [thumb, setThumb] = useState<string | undefined>(x?.image_url || undefined);
  const [confirmDel, setConfirmDel] = useState(false);
  const [tab, setTab] = useState<'content' | 'send'>('content');
  const [full, setFull] = useState<LibraryBlock | undefined>(x);
  const loadFull = () => { if (x) api<LibraryBlock>('GET', `/api/content-blocks/${x.content_block_id}`).then(setFull).catch(() => {}); };
  useEffect(loadFull, [x?.content_block_id]);
  const dirty = !x || isChanged(f, init);
  const { id: _id, content_block_id: _cb, content_block_name: _n, ...content } = f.block;
  const save = async () => {
    try {
      const out = await api<LibraryBlock>(x ? 'PATCH' : 'POST', x ? `/api/content-blocks/${x.content_block_id}` : '/api/content-blocks', { name: f.name, tags: f.tags, block: content });
      toast(x ? (x.emails ? `Saved: ${x.emails} email${x.emails === 1 ? '' : 's'} use it` : 'Saved') : 'Added to the library'); onSaved(out); return true;
    } catch (e: any) { toast(e.message, true); return false; }
  };
  const del = async () => { try { await api('DELETE', `/api/content-blocks/${x!.content_block_id}`); toast('Content block deleted'); onSaved(x!); } catch (e: any) { toast(e.message, true); setConfirmDel(false); } };
  return (
    <Modal title={x ? `Content block: ${x.name}` : 'New content block'} onClose={onClose} dirty={dirty && tab === 'content'} onSave={f.name.trim() ? save : undefined}
      foot={tab === 'send' ? <CancelButton>Close</CancelButton> : confirmDel ? <><span className="small" style={{ color: 'var(--bad)', marginRight: 'auto' }}>Delete this content block?</span>
        <button className="btn" onClick={() => setConfirmDel(false)}>Keep</button><button className="btn danger solid" onClick={del}>Delete</button></>
        : <>{x && <button className="btn danger" style={{ marginRight: 'auto' }} disabled={x.emails > 0} title={x.emails ? 'In use: unlink it from its emails first' : ''} onClick={() => setConfirmDel(true)}>Delete</button>}
          {x && dirty && <span className="small muted">Unsaved changes</span>}<CancelButton /><button className="btn primary" disabled={!f.name.trim()} onClick={save}>{x ? 'Save' : 'Add to the library'}</button></>}>
      {x && <div className="tabs"><button className={tab === 'content' ? 'on' : ''} onClick={() => setTab('content')}>Content</button>
        <button className={tab === 'send' ? 'on' : ''} onClick={() => setTab('send')}>Send to a destination</button></div>}
      {tab === 'send' && x ? <SendPanel assetType="content_block" assetId={x.content_block_id} sent={full?.sent_to || []} dirty={dirty} onSent={loadFull} /> : (
        <div className="editor" style={{ gridTemplateColumns: 'minmax(0, 1fr) 420px' }}>
          <div className="stack">
            {x && <div className="small muted"><Id id={x.content_block_id} /> · v{x.version} · in {x.emails} email{x.emails === 1 ? '' : 's'}
              {x.used_in.length > 0 && <>: {x.used_in.slice(0, 6).map((u, i) => <span key={u.block_id}>{i ? ', ' : ''}<a href={`#/message/${u.message_id}`}>{u.name || u.subject}</a></span>)}</>}
              <div style={{ marginTop: 6 }}><SentChips sent={full?.sent_to || []} /></div></div>}
            <label className="field"><span>Name</span><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="CTA: Check my eligibility" autoFocus={!x} /></label>
            <label className="field"><span>Tags</span><input value={f.tags} onChange={(e) => setF({ ...f, tags: e.target.value })} placeholder="cta, registration" /></label>
            {!x && <div className="field"><span className="label">Type</span>
              <div className="seg">{[...LINE_TYPES, ...BLOCK_TYPES].map((t) => <button key={t} className={f.block.type === t ? 'on' : ''} onClick={() => setF({ ...f, block: { ...NEW_BLOCK[t], ...(isLine(t) ? {} : {}) } })}>{typeName(t)}</button>)}</div></div>}
            <div className="block"><div className="block-head"><span className="ty">{typeName(f.block.type)}</span></div>
              <BlockFields b={f.block} thumb={thumb} onChange={(p) => setF({ ...f, block: { ...f.block, ...p } })} onPick={() => setPicking(true)} /></div>
            {x && x.emails > 0 && <div className="banner info">Saving a change here changes {x.emails} email{x.emails === 1 ? '' : 's'}: each becomes a new version, and shows as out of date wherever it's been sent.</div>}
          </div>
          <div><BlockPreview block={f.block} height={320} /></div>
        </div>)}
      {picking && <AssetPicker current={f.block.asset_id} onClose={() => setPicking(false)}
        onPick={(a) => { setThumb(a.url); setF({ ...f, block: { ...f.block, asset_id: a.id, alt: f.block.alt || a.alt || a.name } }); setPicking(false); }} />}
    </Modal>
  );
}

/** Choose a content block for an email (only: just subject lines or preheaders). */
export function LibraryPicker({ only, onPick, onClose }: { only?: string; onPick: (x: LibraryBlock) => void; onClose: () => void }) {
  const [search, setSearch] = useState('');
  const { items } = useLibrary(search, only || '');
  const shown = (items || []).filter((x) => (only ? true : !isLine(x.block_type)));
  return (
    <Modal title={only ? `Choose a ${typeName(only)}` : 'Add a content block from the library'} onClose={onClose}>
      <input placeholder="Search by name, words or tag" value={search} onChange={(e) => setSearch(e.target.value)} autoFocus style={{ marginBottom: 14 }} />
      {items === null ? <div className="empty">Loading…</div> : shown.length === 0 ? <div className="empty">Nothing in the library{search ? ' matches' : ' yet'}.</div> : (
        <div className="kit-grid">
          {shown.map((x) => (
            <div key={x.content_block_id} className="panel kit-card pick" onClick={() => onPick(x)}>
              <div className="row" style={{ marginBottom: 6 }}><b className="grow">{x.name}</b><span className="tag">{typeName(x.block_type)}</span></div>
              <div className="small muted" style={{ marginBottom: 6 }}>{x.emails} email{x.emails === 1 ? '' : 's'} <TagList tags={x.tags} /></div>
              <BlockPreview block={x.block} height={110} />
            </div>))}
        </div>)}
    </Modal>
  );
}
