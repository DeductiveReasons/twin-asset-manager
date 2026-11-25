// What messages are built from: images, content blocks, and the brand kit (headers, footers, brands). Each has an id
// and tags, and images and content blocks can be sent to a destination by themselves.
import { useEffect, useRef, useState } from 'react';
import { api, Brand, Footer, Header, Image, kb, Kit, uploadImage } from '../api';
import { useMe, useToast } from '../main';
import { isChanged } from '../guard';
import { AssetPicker, Id, SentChips, TagList, useCopy } from '../components/Bits';
import { ContentLibrary } from '../components/Library';
import Modal, { CancelButton } from '../components/Modal';
import SendPanel from '../components/SendPanel';

type Tab = 'images' | 'blocks' | 'headers' | 'footers' | 'brands';
const TABS: [Tab, string][] = [['images', 'Images'], ['blocks', 'Content blocks'], ['headers', 'Headers'], ['footers', 'Footers'], ['brands', 'Brands']];

export default function Assets({ tab: initial, open }: { tab?: string; open?: string }) {
  const [tab, setTabState] = useState<Tab>(TABS.some(([k]) => k === initial) ? (initial as Tab) : 'images');
  const tag = new URLSearchParams(location.hash.split('?')[1] || '').get('tag') || '';
  const setTab = (t: Tab) => { setTabState(t); history.replaceState(null, '', `#/assets${t === 'images' ? '' : `/${t}`}`); };
  return (
    <div className="stack">
      <div><h1>Assets</h1><div className="muted">What emails and mail pieces are built from. Change one here and everything that uses it changes.</div></div>
      <div className="tabs" style={{ marginBottom: 0 }}>{TABS.map(([k, l]) => <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}</button>)}</div>
      {tag && <div><span className="tag accent">tag: {tag}</span> <a href={`#/assets${tab === 'images' ? '' : `/${tab}`}`} className="small">Clear</a></div>}
      {tab === 'images' ? <Images tag={tag} /> : tab === 'blocks' ? <ContentLibrary open={open} tag={tag} /> : <KitPanel which={tab} key={tab} />}
    </div>
  );
}

// --- images ------------------------------------------------------------------------------------------------------------
function Images({ tag }: { tag: string }) {
  const toast = useToast();
  const [items, setItems] = useState<Image[] | null>(null);
  const [search, setSearch] = useState('');
  const [over, setOver] = useState(false);
  const [uploading, setUploading] = useState(0);
  const [tags, setTags] = useState('');
  const [open, setOpen] = useState<Image | null>(null);
  const [layout, setLayout] = useState<'grid' | 'table'>('grid');
  const input = useRef<HTMLInputElement>(null);
  const load = () => api<{ images: Image[] }>('GET', `/api/images?search=${encodeURIComponent(search)}&tag=${encodeURIComponent(tag)}`).then((r) => setItems(r.images)).catch((e) => toast(e.message, true));
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t); }, [search, tag]);
  const upload = async (files: FileList | null) => {
    const list = Array.from(files || []);
    if (!list.length) return;
    setUploading(list.length);
    let ok = 0;
    for (const file of list) {
      try { await uploadImage(file, tags); ok++; } catch (e: any) { toast(`${file.name}: ${e.message}`, true); }
      setUploading((n) => n - 1);
    }
    if (ok) toast(`${ok} image${ok === 1 ? '' : 's'} added`);
    load();
  };
  return (
    <div className="stack">
      <div className={`drop ${over ? 'over' : ''}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); upload(e.dataTransfer.files); }}>
        <input ref={input} type="file" multiple accept="image/png,image/jpeg,image/gif,image/webp" hidden onChange={(e) => { upload(e.target.files); e.target.value = ''; }} />
        {uploading ? <b>Uploading {uploading} image{uploading === 1 ? '' : 's'}…</b> : <>
          <div><b>Drop images here</b> or <button className="btn sm" onClick={() => input.current?.click()}>choose files</button> <span className="small muted">PNG, JPEG, GIF or WebP, up to 5 MB.</span></div>
          <div className="row" style={{ justifyContent: 'center', marginTop: 10 }}>
            <span className="small">Tag new uploads:</span><input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="hero, fall-campaign" style={{ width: 220 }} />
          </div></>}
      </div>
      <div className="row wrap"><input placeholder="Search by name, tag or id" value={search} onChange={(e) => setSearch(e.target.value)} style={{ maxWidth: 320 }} />
        <span className="grow small muted">Each image has an id (ast_…) and a fixed public address, which is what emails and partners use.</span>
        <div className="seg"><button className={layout === 'grid' ? 'on' : ''} onClick={() => setLayout('grid')}>Grid</button><button className={layout === 'table' ? 'on' : ''} onClick={() => setLayout('table')}>Table with ids</button></div></div>
      {items === null ? <div className="empty">Loading…</div> : items.length === 0 ? <div className="panel empty">No images{search || tag ? ' match' : ' yet'}.</div> : layout === 'table' ? (
        <div className="panel pad table-scroll">
          <table className="list">
            <thead><tr><th style={{ width: 56 }} /><th>Image id</th><th>Name</th><th>Size</th><th>Tags</th><th>Used in</th><th>Uploaded</th></tr></thead>
            <tbody>{items.map((a) => (
              <tr key={a.id} className="pick" onClick={() => setOpen(a)}>
                <td><img src={a.url} alt="" className="mini-thumb" loading="lazy" /></td><td><Id id={a.id} /></td>
                <td><b>{a.name}</b>{a.alt && <div className="small muted">{a.alt}</div>}</td>
                <td className="small">{a.width}×{a.height}<div className="muted">{kb(a.size)} · {a.content_type.replace('image/', '')}</div></td>
                <td><TagList tags={a.tags} /></td>
                <td className="small">{a.used_in.length ? `${a.used_in.length} place${a.used_in.length === 1 ? '' : 's'}` : <span className="muted">Not used</span>}</td>
                <td className="small muted">{new Date(a.uploaded_at).toLocaleDateString()}</td>
              </tr>))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="assets">
          {items.map((a) => (
            <div key={a.id} className="panel asset pick" onClick={() => setOpen(a)}>
              <div className="thumb"><img src={a.url} alt={a.alt || a.name} loading="lazy" /></div>
              <div className="meta">
                <div className="bold" style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{a.name}</div>
                <div className="small muted">{a.width}×{a.height} · {kb(a.size)}{a.used_in.length ? ` · used in ${a.used_in.length}` : ''}</div>
                <div className="small muted mono" style={{ marginTop: 2 }}>{a.id}</div>
                <div style={{ marginTop: 6 }}><TagList tags={a.tags} /></div>
              </div>
            </div>))}
        </div>)}
      {open && <ImageDetail a={open} onClose={() => { setOpen(null); load(); }} onChanged={() => { setOpen(null); load(); }} />}
    </div>
  );
}

const usedLink = (u: { kind: string; id: string }) => (u.kind === 'email' || u.kind === 'direct mail' ? `#/message/${u.id}` : u.kind === 'content block' ? `#/assets/blocks/${u.id}` : u.kind === 'header' ? '#/assets/headers' : '#/assets/brands');

function ImageDetail({ a, onClose, onChanged }: { a: Image; onClose: () => void; onChanged: () => void }) {
  const toast = useToast();
  const copy = useCopy();
  const [form, setForm] = useState({ name: a.name, tags: a.tags.join(', '), alt: a.alt });
  const [confirmDel, setConfirmDel] = useState(false);
  const [tab, setTab] = useState<'detail' | 'send'>('detail');
  const [full, setFull] = useState<Image>(a);
  const loadFull = () => { api<Image>('GET', `/api/images/${a.id}`).then(setFull).catch(() => {}); };
  useEffect(loadFull, [a.id]);
  const dirty = isChanged(form, { name: a.name, tags: a.tags.join(', '), alt: a.alt });
  const save = async () => { try { await api('PATCH', `/api/images/${a.id}`, form); toast('Saved'); onChanged(); return true; } catch (e: any) { toast(e.message, true); return false; } };
  const del = async () => { try { await api('DELETE', `/api/images/${a.id}`); toast('Image deleted'); onChanged(); } catch (e: any) { toast(e.message, true); setConfirmDel(false); } };
  return (
    <Modal title={a.name} onClose={onClose} dirty={dirty && tab === 'detail'} onSave={save}
      foot={tab === 'send' ? <CancelButton>Close</CancelButton> : confirmDel ? <><span className="small" style={{ color: 'var(--bad)', marginRight: 'auto' }}>Delete this image for good?</span>
        <button className="btn" onClick={() => setConfirmDel(false)}>Keep</button><button className="btn danger solid" onClick={del}>Delete</button></>
        : <><button className="btn danger" style={{ marginRight: 'auto' }} disabled={a.used_in.length > 0} title={a.used_in.length ? 'In use: take it out of where it\'s used first' : ''} onClick={() => setConfirmDel(true)}>Delete</button>
          {dirty && <span className="small muted">Unsaved changes</span>}<CancelButton>Close</CancelButton><button className="btn primary" onClick={save}>Save</button></>}>
      <div className="tabs"><button className={tab === 'detail' ? 'on' : ''} onClick={() => setTab('detail')}>Image</button><button className={tab === 'send' ? 'on' : ''} onClick={() => setTab('send')}>Send to a destination</button></div>
      {tab === 'send' ? <SendPanel assetType="image" assetId={a.id} sent={full.sent_to || []} onSent={loadFull} /> : (
        <div className="grid2" style={{ gridTemplateColumns: 'minmax(0, 1.4fr) 1fr', gap: 20 }}>
          <div className="asset"><div className="thumb" style={{ borderRadius: 12, aspectRatio: 'auto', minHeight: 240 }}><img src={a.url} alt={a.alt} /></div></div>
          <div className="stack">
            <label className="field"><span>Name</span><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <label className="field"><span>Tags</span><input value={form.tags} onChange={(e) => setForm({ ...form, tags: e.target.value })} placeholder="hero, t2d" /></label>
            <label className="field"><span>Default alt text</span><input value={form.alt} onChange={(e) => setForm({ ...form, alt: e.target.value })} /></label>
            <label className="field"><span>Public address</span><div className="row"><input readOnly value={a.url} className="mono" onFocus={(e) => e.target.select()} /><button className="btn sm" onClick={() => copy(a.url, 'Address copied')}>Copy</button></div></label>
            <div className="small muted">Image id <Id id={a.id} /><br />{a.width}×{a.height} · {kb(a.size)} · {a.content_type}<br />Uploaded {new Date(a.uploaded_at).toLocaleString()} by {a.uploaded_by}</div>
            <div><div className="small bold">Used in</div>
              {a.used_in.length ? a.used_in.map((u, i) => <div key={i} className="small"><span className="muted">{u.kind}</span> <a href={usedLink(u)}>{u.name}</a></div>) : <div className="small muted">Nothing yet.</div>}</div>
            <div><SentChips sent={full.sent_to || []} /></div>
          </div>
        </div>)}
    </Modal>
  );
}

// --- the brand kit -----------------------------------------------------------------------------------------------------
function KitPreview({ part, config, brand, height = 110 }: { part: 'header' | 'footer'; config: object; brand?: string; height?: number }) {
  const [html, setHtml] = useState('');
  useEffect(() => {
    const t = setTimeout(() => api<{ html: string }>('POST', '/api/preview', { part, config, brand_id: brand || '' }).then((r) => setHtml(r.html)).catch(() => {}), 200);
    return () => clearTimeout(t);
  }, [JSON.stringify(config), brand]);
  return <div className="preview-box kit-preview" style={{ height }}><iframe srcDoc={html} sandbox="allow-same-origin" title={part} /></div>;
}

function KitPanel({ which }: { which: 'headers' | 'footers' | 'brands' }) {
  const toast = useToast();
  const { me, reload } = useMe();
  const [kit, setKit] = useState<Kit | null>(null);
  const [thumbs, setThumbs] = useState<Record<string, string>>({});
  const [editing, setEditing] = useState<any | 'new' | null>(null);
  const load = () => api<Kit>('GET', '/api/kit').then(setKit).catch((e) => toast(e.message, true));
  useEffect(() => { load(); api<{ images: Image[] }>('GET', '/api/images').then((r) => setThumbs(Object.fromEntries(r.images.map((a) => [a.id, a.url])))).catch(() => {}); }, []);
  const one = which.slice(0, -1) as 'header' | 'footer' | 'brand';
  const done = () => { setEditing(null); load(); reload(); };
  const about = { headers: "What's at the top of an email: the brand's logo (co-branded), or the Twin logo for everyone. One is the default; an email can choose another, or none.",
    footers: "What's at the bottom of an email: social icons, the privacy line and who sent it. One is the default; an email can choose another, or none.",
    brands: 'Who a piece is rendered for: a partner\'s name, logo, color and its own content, which emails and mail pieces use as {{account:key}}. Preview and send any asset for a brand, or for none.' }[which];
  return (
    <div className="stack">
      <div className="row"><span className="grow small muted">{about}</span><button className="btn primary" onClick={() => setEditing('new')}>+ New {one}</button></div>
      {!kit ? <div className="empty">Loading…</div> : (
        <div className="kit-grid">
          {which === 'brands' ? kit.brands.map((b) => (
            <div key={b.id} className="panel kit-card pick" onClick={() => setEditing(b)}>
              <div className="row" style={{ marginBottom: 6 }}><b className="grow"><i className="swatch" style={{ background: b.brand_color || '#4f46e5' }} />{b.name}</b><Id id={b.id} /></div>
              <div className="row" style={{ minHeight: 48 }}>{thumbs[b.logo_asset_id] ? <img src={thumbs[b.logo_asset_id]} alt="" style={{ maxHeight: 44, maxWidth: 180 }} /> : <span className="small muted">No logo</span>}</div>
              <div className="small muted" style={{ marginTop: 6 }}>{Object.keys(b.content).length} content key{Object.keys(b.content).length === 1 ? '' : 's'}: {Object.keys(b.content).slice(0, 4).join(', ') || 'none'}</div>
              <div style={{ marginTop: 6 }}><TagList tags={b.tags || []} /></div>
            </div>))
            : (which === 'headers' ? kit.headers : kit.footers).map((x: any) => (
              <div key={x.id} className="panel kit-card pick" onClick={() => setEditing(x)}>
                <div className="row" style={{ marginBottom: 6 }}><b className="grow">{x.name}</b>{x.is_default && <span className="pill live">default</span>}</div>
                <div className="row small" style={{ marginBottom: 8, gap: 6 }}><Id id={x.id} /><span className="muted">{x.emails} email{x.emails === 1 ? '' : 's'}</span></div>
                <KitPreview part={one as 'header' | 'footer'} config={x} brand={me.brands[0]?.id} />
              </div>))}
        </div>)}
      {editing && which === 'headers' && <HeaderEditor x={editing === 'new' ? undefined : editing} thumbs={thumbs} onClose={() => setEditing(null)} onSaved={done} />}
      {editing && which === 'footers' && <FooterEditor x={editing === 'new' ? undefined : editing} onClose={() => setEditing(null)} onSaved={done} />}
      {editing && which === 'brands' && <BrandEditor x={editing === 'new' ? undefined : editing} thumbs={thumbs} onClose={() => setEditing(null)} onSaved={done} />}
    </div>
  );
}

function useKitSave(kind: string, id: string | undefined, onSaved: () => void) {
  const toast = useToast();
  return {
    save: async (body: object) => { try { await api(id ? 'PATCH' : 'POST', id ? `/api/kit/${kind}/${id}` : `/api/kit/${kind}`, body); toast('Saved'); onSaved(); return true; } catch (e: any) { toast(e.message, true); return false; } },
    del: async () => { try { await api('DELETE', `/api/kit/${kind}/${id}`); toast('Deleted'); onSaved(); } catch (e: any) { toast(e.message, true); } },
  };
}

function KitFoot({ exists, canDelete, dirty, onDelete, onSave, ok }: { exists: boolean; canDelete: boolean; dirty: boolean; onDelete: () => void; onSave: () => void; ok: boolean }) {
  const [confirm, setConfirm] = useState(false);
  if (confirm) return <><span className="small" style={{ color: 'var(--bad)', marginRight: 'auto' }}>Delete it?</span><button className="btn" onClick={() => setConfirm(false)}>Keep</button><button className="btn danger solid" onClick={onDelete}>Delete</button></>;
  return <>{exists && <button className="btn danger" style={{ marginRight: 'auto' }} disabled={!canDelete} title={canDelete ? '' : 'The default can\'t be deleted: make another one the default first'} onClick={() => setConfirm(true)}>Delete</button>}
    {exists && dirty && <span className="small muted">Unsaved changes</span>}<CancelButton /><button className="btn primary" disabled={!ok} onClick={onSave}>Save</button></>;
}

function LogoField({ value, thumbs, onChange, label = 'Logo' }: { value: string; thumbs: Record<string, string>; onChange: (id: string, url?: string) => void; label?: string }) {
  const [picking, setPicking] = useState(false);
  const [mine, setMine] = useState<Record<string, string>>({});
  const url = thumbs[value] || mine[value];
  return (
    <div className="field"><span className="label">{label}</span>
      <div className="row">{url ? <img src={url} alt="" style={{ maxHeight: 40, maxWidth: 160 }} /> : <span className="small muted">None chosen</span>}
        <button className="btn sm" onClick={() => setPicking(true)}>{value ? 'Change' : 'Choose'}</button>{value && <button className="btn sm ghost" onClick={() => onChange('')}>Remove</button>}</div>
      {picking && <AssetPicker current={value} onClose={() => setPicking(false)} onPick={(a) => { setMine((m) => ({ ...m, [a.id]: a.url })); onChange(a.id, a.url); setPicking(false); }} />}
    </div>);
}

function HeaderEditor({ x, thumbs, onClose, onSaved }: { x?: Header; thumbs: Record<string, string>; onClose: () => void; onSaved: () => void }) {
  const { me } = useMe();
  const init = { name: x?.name || '', kind: x?.kind || 'cobranded', logo_asset_id: x?.logo_asset_id || '', show_twin_logo: x?.show_twin_logo || false, link: x?.link || '', is_default: x?.is_default || false };
  const [f, setF] = useState(init);
  const [brand, setBrand] = useState(me.brands[0]?.id || '');
  const { save, del } = useKitSave('header', x?.id, onSaved);
  const dirty = !x || isChanged(f, init);
  return (
    <Modal title={x ? `Header: ${x.name}` : 'New header'} onClose={onClose} dirty={dirty} onSave={() => save(f)}
      foot={<KitFoot exists={!!x} canDelete={!x?.is_default} dirty={dirty} onDelete={del} onSave={() => save(f)} ok={!!f.name.trim()} />}>
      <div className="editor" style={{ gridTemplateColumns: 'minmax(0, 1fr) 460px' }}>
        <div className="stack">
          <label className="field"><span>Name</span><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} autoFocus={!x} /></label>
          <div className="field"><span className="label">What it shows</span>
            <div className="seg"><button className={f.kind === 'cobranded' ? 'on' : ''} onClick={() => setF({ ...f, kind: 'cobranded' })}>Co-branded: the brand's logo</button>
              <button className={f.kind === 'twin' ? 'on' : ''} onClick={() => setF({ ...f, kind: 'twin' })}>Twin Health: the Twin logo for everyone</button></div></div>
          <LogoField label="The Twin logo" value={f.logo_asset_id} thumbs={thumbs} onChange={(id) => setF({ ...f, logo_asset_id: id })} />
          {f.kind === 'cobranded' && <label className="row small" style={{ gap: 6 }}><input type="checkbox" style={{ width: 'auto' }} checked={f.show_twin_logo} onChange={(e) => setF({ ...f, show_twin_logo: e.target.checked })} />Show the Twin logo beside the brand's</label>}
          <label className="field"><span>Where the logo links (optional)</span><input value={f.link} onChange={(e) => setF({ ...f, link: e.target.value })} placeholder="https://… (a brand's landing_page_url is used first)" /></label>
          <label className="row small" style={{ gap: 6 }}><input type="checkbox" style={{ width: 'auto' }} checked={f.is_default} disabled={x?.is_default} onChange={(e) => setF({ ...f, is_default: e.target.checked })} />The default: every email that hasn't chosen a header uses it</label>
        </div>
        <div className="stack">
          <select value={brand} onChange={(e) => setBrand(e.target.value)}><option value="">Preview with no brand</option>{me.brands.map((b) => <option key={b.id} value={b.id}>Preview for {b.name}</option>)}</select>
          <KitPreview part="header" config={f} brand={brand} height={130} />
        </div>
      </div>
    </Modal>
  );
}

function FooterEditor({ x, onClose, onSaved }: { x?: Footer; onClose: () => void; onSaved: () => void }) {
  const init = { name: x?.name || '', text: x?.text || '', background: x?.background || '', social: x?.social || [], privacy_url: x?.privacy_url || '', sent_by: x?.sent_by || '', is_default: x?.is_default || false };
  const [f, setF] = useState(init);
  const { save, del } = useKitSave('footer', x?.id, onSaved);
  const dirty = !x || isChanged(f, init);
  const setSocial = (i: number, p: object) => setF({ ...f, social: f.social.map((s, j) => (j === i ? { ...s, ...p } : s)) });
  return (
    <Modal title={x ? `Footer: ${x.name}` : 'New footer'} onClose={onClose} dirty={dirty} onSave={() => save(f)}
      foot={<KitFoot exists={!!x} canDelete={!x?.is_default} dirty={dirty} onDelete={del} onSave={() => save(f)} ok={!!f.name.trim()} />}>
      <div className="editor" style={{ gridTemplateColumns: 'minmax(0, 1fr) 460px' }}>
        <div className="stack">
          <label className="field"><span>Name</span><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} autoFocus={!x} /></label>
          <label className="field"><span>Sent by</span><input value={f.sent_by} onChange={(e) => setF({ ...f, sent_by: e.target.value })} placeholder="Twin Health, 2525 Charleston Rd, Mountain View, CA 94043" /></label>
          <div className="grid2"><label className="field"><span>Privacy policy link</span><input value={f.privacy_url} onChange={(e) => setF({ ...f, privacy_url: e.target.value })} placeholder="https://…" /></label>
            <label className="field"><span>Page background</span><input value={f.background} onChange={(e) => setF({ ...f, background: e.target.value })} placeholder="#f3f4f6" /></label></div>
          <label className="field"><span>Footer text (for emails with none of their own)</span><input value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} /></label>
          <div className="field"><span className="label">Social icons</span>
            {f.social.map((s, i) => (
              <div className="row" key={i} style={{ marginBottom: 6 }}><input placeholder="Name" value={s.name} onChange={(e) => setSocial(i, { name: e.target.value })} style={{ width: 120 }} />
                <input placeholder="Icon image address (https://…)" value={s.icon} onChange={(e) => setSocial(i, { icon: e.target.value })} /><input placeholder="Link (https://…)" value={s.url} onChange={(e) => setSocial(i, { url: e.target.value })} />
                <button className="btn ghost icon-btn sm danger" onClick={() => setF({ ...f, social: f.social.filter((_, j) => j !== i) })}>✕</button></div>))}
            <button className="btn sm" disabled={f.social.length >= 6} onClick={() => setF({ ...f, social: [...f.social, { name: '', icon: '', url: '' }] })}>+ Add an icon</button>
            <div className="hint">An icon is an image's public address: upload it under Images and copy its address.</div></div>
          <label className="row small" style={{ gap: 6 }}><input type="checkbox" style={{ width: 'auto' }} checked={f.is_default} disabled={x?.is_default} onChange={(e) => setF({ ...f, is_default: e.target.checked })} />The default: every email that hasn't chosen a footer uses it</label>
        </div>
        <KitPreview part="footer" config={f} height={260} />
      </div>
    </Modal>
  );
}

function BrandEditor({ x, thumbs, onClose, onSaved }: { x?: Brand; thumbs: Record<string, string>; onClose: () => void; onSaved: () => void }) {
  const init = { name: x?.name || '', brand_color: x?.brand_color || '#4f46e5', logo_asset_id: x?.logo_asset_id || '', footer: x?.footer || '', tags: (x?.tags || []).join(', '),
    content: Object.entries(x?.content || { landing_page_url: '' }).map(([k, v]) => ({ k, v })) };
  const [f, setF] = useState(init);
  const { save, del } = useKitSave('brand', x?.id, onSaved);
  const dirty = !x || isChanged(f, init);
  const body = () => ({ ...f, content: Object.fromEntries(f.content.filter((c) => c.k.trim()).map((c) => [c.k.trim(), c.v])) });
  const setC = (i: number, p: object) => setF({ ...f, content: f.content.map((c, j) => (j === i ? { ...c, ...p } : c)) });
  return (
    <Modal title={x ? `Brand: ${x.name}` : 'New brand'} onClose={onClose} dirty={dirty} onSave={() => save(body())}
      foot={<KitFoot exists={!!x} canDelete dirty={dirty} onDelete={del} onSave={() => save(body())} ok={!!f.name.trim()} />}>
      <div className="stack">
        <div className="grid2"><label className="field"><span>Name</span><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} autoFocus={!x} placeholder="Northwind Health Plan" /><span className="hint">{'{{account:name}}'} in an email, {'{{account_name}}'} on a mail piece.</span></label>
          <label className="field"><span>Brand color</span><div className="row"><input type="color" value={f.brand_color || '#4f46e5'} onChange={(e) => setF({ ...f, brand_color: e.target.value })} style={{ width: 48, padding: 2, height: 36 }} />
            <input value={f.brand_color} onChange={(e) => setF({ ...f, brand_color: e.target.value })} /></div><span className="hint">Buttons left on "brand", and a postcard's front.</span></label></div>
        <LogoField value={f.logo_asset_id} thumbs={thumbs} onChange={(id) => setF({ ...f, logo_asset_id: id })} />
        <label className="field"><span>Tags</span><input value={f.tags} onChange={(e) => setF({ ...f, tags: e.target.value })} placeholder="partner, health-plan" /></label>
        <label className="field"><span>Footer text (optional)</span><input value={f.footer} onChange={(e) => setF({ ...f, footer: e.target.value })} placeholder="Used by emails with no footer text of their own" /></label>
        <div className="field"><span className="label">Content</span>
          {f.content.map((c, i) => (
            <div className="row" key={i} style={{ marginBottom: 6 }}><input placeholder="key (landing_page_url)" value={c.k} onChange={(e) => setC(i, { k: e.target.value })} style={{ width: 220 }} className="mono" />
              <input placeholder="What it says for this brand" value={c.v} onChange={(e) => setC(i, { v: e.target.value })} />
              <button className="btn ghost icon-btn sm danger" onClick={() => setF({ ...f, content: f.content.filter((_, j) => j !== i) })}>✕</button></div>))}
          <button className="btn sm" onClick={() => setF({ ...f, content: [...f.content, { k: '', v: '' }] })}>+ Add content</button>
          <div className="hint">Each key is used as <code>{'{{account:key}}'}</code> in text, buttons and links. <code>landing_page_url</code> is also where the header's logo links.</div></div>
      </div>
    </Modal>
  );
}
