// One message: an email, a direct mail piece or an ad. Content (built from the library's blocks, the brand kit's header and
// footer and the images; or a print-ready design), its filing, tags and tracking, sending it on, and its versions.
// Nothing is saved until Save; a change to what it says makes a new version.
import { useEffect, useMemo, useRef, useState } from 'react';
import { AdImage, api, Block, channelName, downloadFile, Filing, Image, Kit, LibraryBlock, MailPreview, Message, stamp, Utm } from '../api';
import { useMe, useToast } from '../main';
import { isChanged, useLeaveGuard } from '../guard';
import { AssetPicker, FilingFields, Id, SentChips, Status } from '../components/Bits';
import { BLOCK_TYPES, BlockFields, LibraryEditor, LibraryPicker, NEW_BLOCK } from '../components/Library';
import PrintPreview from '../components/PrintPreview';
import SendPanel from '../components/SendPanel';

type Tab = 'content' | 'filing' | 'send' | 'history';
const TABS: [Tab, string][] = [['content', 'Content'], ['filing', 'Filing, tags and tracking'], ['send', 'Send'], ['history', 'History']];
const NO_UTM: Utm = { source: '', medium: '', campaign: '', content: '', term: '' };
const MAIL_FIELDS = ['first_name', 'last_name', 'account_name', 'account_logo', 'logo_url', 'brand_color', 'brand_ink', 'qr_code_url', 'tracking_url', 'short_link', 'landing_page', 'site', 'account:key'];
const LIMIT = 10000;

type Draft = Filing & {
  name: string; description: string; status: string; tags: string;
  subject: string; preheader: string; blocks: Block[]; footer: string; html_override: string; header_id: string; footer_id: string; link_tracking: Utm & { enabled: boolean };
  mail_type: 'postcard' | 'letter'; size: string; front_html: string; back_html: string; html: string; template_id: string; back_template_id: string; landing_url: string; utm: Utm;
  creative: { headline: string; offer_code: string; image_asset_id: string }; print_copy: string;
  platform: string; headline: string; primary_text: string; link_description: string; cta: string; images: AdImage[];
};
const toDraft = (m: Message): Draft => ({
  name: m.name, description: m.description || '', status: m.status, tags: (m.tags || []).join(', '),
  stage: m.stage || '', objective: m.objective || '', lifecycle: m.lifecycle || '', program: m.program || '', journey: m.journey || '', campaign_id: m.campaign_id || '',
  subject: m.subject || '', preheader: m.preheader || '', blocks: Array.isArray(m.blocks) ? m.blocks : [], footer: m.footer || '', html_override: m.html_override || '',
  header_id: m.header_id || '', footer_id: m.footer_id || '', link_tracking: { enabled: false, ...NO_UTM, ...(m.link_tracking || {}) },
  mail_type: m.mail_type || 'postcard', size: m.size || '6x9', front_html: m.front_html || '', back_html: m.back_html || '', html: m.html || '',
  template_id: m.template_id || '', back_template_id: m.back_template_id || '', landing_url: m.landing_url || '', utm: { ...NO_UTM, ...(m.utm || {}) },
  creative: { headline: '', offer_code: '', image_asset_id: '', ...(m.creative || {}) }, print_copy: m.print_copy || '',
  platform: m.platform || 'meta', headline: m.headline || '', primary_text: m.primary_text || '', link_description: m.link_description || '', cta: m.cta || '', images: m.images || [],
});

export default function MessageView({ id, tab: initial }: { id: string; tab?: string }) {
  const toast = useToast();
  const { me, reload } = useMe();
  const [m, setM] = useState<Message | null>(null);
  const [d, setD] = useState<Draft | null>(null);
  const [saved, setSaved] = useState('');
  const [tab, setTabState] = useState<Tab>(TABS.some(([k]) => k === initial) ? (initial as Tab) : 'content');
  const [brand, setBrand] = useState(me.brands[0]?.id || '');  // the preview's brand
  const [saving, setSaving] = useState(false);
  const [gone, setGone] = useState('');
  const [confirmDel, setConfirmDel] = useState(false);
  const setTab = (t: Tab) => { setTabState(t); history.replaceState(null, '', `#/message/${id}${t === 'content' ? '' : `/${t}`}`); };
  const take = (x: Message) => { setM(x); const nd = toDraft(x); setD(nd); setSaved(JSON.stringify(nd)); };
  const load = () => api<Message>('GET', `/api/messages/${id}`).then(take).catch((e) => setGone(e.message));
  useEffect(() => { load(); }, [id]);
  const dirty = !!d && isChanged(d, JSON.parse(saved || 'null'));
  const mail = m?.channel === 'direct_mail';
  const ad = m?.channel === 'ad';

  const save = async (): Promise<boolean> => {
    if (!d || !m) return false;
    setSaving(true);
    const meta = { name: d.name, description: d.description, status: d.status, tags: d.tags, stage: d.stage, objective: d.objective, lifecycle: d.lifecycle, program: d.program, journey: d.journey, campaign_id: d.campaign_id };
    const body = ad
      ? { ...meta, platform: d.platform, headline: d.headline, primary_text: d.primary_text, link_description: d.link_description, cta: d.cta, images: d.images, landing_url: d.landing_url, utm: d.utm }
      : mail
      ? { ...meta, mail_type: d.mail_type, size: d.size, front_html: d.front_html, back_html: d.back_html, html: d.html, template_id: d.template_id, back_template_id: d.back_template_id,
          landing_url: d.landing_url, utm: d.utm, creative: d.creative, print_copy: d.print_copy }
      : { ...meta, subject: d.subject, preheader: d.preheader, blocks: d.blocks, footer: d.footer, html_override: d.html_override, header_id: d.header_id, footer_id: d.footer_id,
          link_tracking: d.link_tracking };
    try {
      const out = await api<Message>('PATCH', `/api/messages/${id}`, body);
      toast(out.version !== m.version ? `Saved as version ${out.version}` : 'Saved');
      take(out); reload();
      return true;
    } catch (e: any) { toast(e.message, true); return false; } finally { setSaving(false); }
  };
  useLeaveGuard(dirty, save);
  const copy = async () => { try { const c = await api<Message>('POST', `/api/messages/${id}/copy`); toast('Copied'); location.hash = `#/message/${c.id}`; } catch (e: any) { toast(e.message, true); } };
  const del = async () => { try { await api('DELETE', `/api/messages/${id}`); toast('Deleted'); setSaved(JSON.stringify(d)); setTimeout(() => { location.hash = '#/'; }, 0); } catch (e: any) { toast(e.message, true); } };

  if (gone) return <div className="panel empty">{gone} <a href="#/">Back to messages</a></div>;
  if (!m || !d) return <div className="empty">Loading…</div>;
  const set = (p: Partial<Draft>) => setD((x) => ({ ...x!, ...p }));
  return (
    <div className="stack">
      <div className="row wrap">
        <a href="#/" className="small">← Messages</a>
        <input className="title-input grow" value={d.name} onChange={(e) => set({ name: e.target.value })} aria-label="Name" />
        <select value={d.status} onChange={(e) => set({ status: e.target.value })} style={{ width: 130 }} title="Status">{me.statuses.map((s) => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}</select>
        {confirmDel ? <><span className="small" style={{ color: 'var(--bad)' }}>Delete it for good?</span><button className="btn sm" onClick={() => setConfirmDel(false)}>Keep</button><button className="btn sm danger solid" onClick={del}>Delete</button></>
          : <><button className="btn sm" onClick={copy} disabled={dirty} title={dirty ? 'Save first' : 'A new message with the same content'}>Copy</button>
            <button className="btn sm danger" onClick={() => setConfirmDel(true)}>Delete</button></>}
        <button className="btn primary" disabled={saving || !dirty} onClick={save}>{saving ? 'Saving…' : dirty ? 'Save' : 'Saved'}</button>
      </div>
      <div className="row wrap small" style={{ gap: 8 }}>
        <span className="tag accent">{mail ? (d.mail_type === 'letter' ? 'Letter' : `Postcard ${d.size}`) : ad ? `Ad · ${(me.ad.platforms.find((p) => p.id === d.platform)?.name || '').split(' (')[0]}` : channelName(m.channel)}</span><Id id={m.id} /><span className="muted">v{m.version}</span><Status s={m.status} />
        <span className="muted">Changed {stamp(m.updated_at)} by {m.updated_by}</span><span className="grow" /><SentChips sent={m.sent_to} />
      </div>
      <div className="tabs" style={{ marginBottom: 0 }}>{TABS.map(([k, l]) => <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}{k === 'send' && m.sent_to.some((s) => !s.current) ? ' ●' : ''}</button>)}</div>
      {tab === 'content' && (ad ? <AdContent id={id} d={d} set={set} brand={brand} setBrand={setBrand} /> : mail ? <MailContent id={id} d={d} set={set} brand={brand} setBrand={setBrand} /> : <EmailContent id={id} d={d} set={set} brand={brand} setBrand={setBrand} />)}
      {tab === 'filing' && <FilingTab m={m} d={d} set={set} brand={brand} />}
      {tab === 'send' && <div className="panel pad"><SendPanel assetType={m.channel} assetId={m.id} sent={m.sent_to} checks={m.checks} dirty={dirty} onSent={load} /></div>}
      {tab === 'history' && <History id={id} current={m.version} dirty={dirty} onRestored={take} />}
    </div>
  );
}

function BrandSelect({ brand, setBrand }: { brand: string; setBrand: (b: string) => void }) {
  const { me } = useMe();
  return (
    <select value={brand} onChange={(e) => setBrand(e.target.value)} style={{ width: 'auto', height: 28, padding: '2px 6px' }} title="Preview with a brand's logo, color and content">
      <option value="">No brand</option>{me.brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
    </select>);
}

// --- an email ----------------------------------------------------------------------------------------------------------
function EmailContent({ id, d, set, brand, setBrand }: { id: string; d: Draft; set: (p: Partial<Draft>) => void; brand: string; setBrand: (b: string) => void }) {
  const toast = useToast();
  const [html, setHtml] = useState('');
  const [mode, setMode] = useState<'blocks' | 'html'>(d.html_override ? 'html' : 'blocks');
  const [kit, setKit] = useState<Kit | null>(null);
  const [thumbs, setThumbs] = useState<Record<string, string>>({});
  const [picking, setPicking] = useState<number | null>(null);
  const [fromLibrary, setFromLibrary] = useState<'block' | 'subject' | 'preheader' | null>(null);
  const [libEdit, setLibEdit] = useState<{ i: number; x: LibraryBlock } | null>(null);
  const kept = useRef(d.html_override);  // the custom HTML, while the blocks are showing
  const content = useMemo(() => ({ subject: d.subject, preheader: d.preheader, blocks: d.blocks, footer: d.footer, html_override: d.html_override, header_id: d.header_id, footer_id: d.footer_id,
    link_tracking: d.link_tracking, journey: d.journey, campaign_id: d.campaign_id }), [d]);
  useEffect(() => {
    const t = setTimeout(() => api<{ html: string }>('POST', '/api/preview', { ...content, channel: 'email', id, brand_id: brand }).then((r) => setHtml(r.html)).catch(() => {}), 300);
    return () => clearTimeout(t);
  }, [content, brand, id]);
  useEffect(() => {
    api<Kit>('GET', '/api/kit').then(setKit).catch(() => {});
    api<{ images: Image[] }>('GET', '/api/images').then((r) => setThumbs(Object.fromEntries(r.images.map((a) => [a.id, a.url])))).catch(() => {});
  }, []);
  const setBlock = (i: number, p: Partial<Block>) => set({ blocks: d.blocks.map((b, j) => (j === i ? { ...b, ...p } : b)) });
  const move = (i: number, by: number) => { const b = [...d.blocks]; const [x] = b.splice(i, 1); b.splice(i + by, 0, x); set({ blocks: b }); };
  const editInLibrary = async (i: number) => {
    try { setLibEdit({ i, x: await api<LibraryBlock>('GET', `/api/content-blocks/${d.blocks[i].content_block_id}`) }); } catch (e: any) { toast(e.message, true); }
  };
  const switchMode = (to: 'blocks' | 'html') => {
    if (to === 'html') set({ html_override: kept.current || '<!doctype html>\n<html>\n<body>\n\n</body>\n</html>' });
    else { kept.current = d.html_override; set({ html_override: '' }); }
    setMode(to);
  };
  const download = async () => {
    try {
      const r = await api<{ html: string }>('POST', '/api/preview', { ...content, channel: 'email', id, brand_id: brand, raw: true });
      downloadFile(`${(d.subject || d.name || 'email').replace(/[^\w-]+/g, '-').toLowerCase()}.html`, r.html);
    } catch (e: any) { toast(e.message, true); }
  };
  const pickKit = (which: 'header' | 'footer') => {
    const list = (which === 'header' ? kit?.headers : kit?.footers) || [];
    const key = which === 'header' ? 'header_id' : 'footer_id';
    const def = list.find((x) => x.is_default);
    return (
      <div className="block kit-row"><div className="row"><span className="ty">{which}</span>
        <select value={d[key]} onChange={(e) => set({ [key]: e.target.value } as Partial<Draft>)} style={{ maxWidth: 320 }}>
          <option value="">The default{def ? `: ${def.name}` : ''}</option>
          {list.filter((x) => !x.is_default).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          <option value="none">No {which}</option>
        </select>
        <a className="small" href={`#/assets/${which}s`}>Edit {which}s →</a></div></div>);
  };
  return (
    <div className="editor">
      <div className="stack">
        <label className="field"><span className="row label"><span className="grow">Subject</span><button type="button" className="btn sm ghost" onClick={() => setFromLibrary('subject')}>+ From library</button></span>
          <input value={d.subject} onChange={(e) => set({ subject: e.target.value })} placeholder="Welcome to Twin" /></label>
        <label className="field"><span className="row label"><span className="grow">Preheader</span><button type="button" className="btn sm ghost" onClick={() => setFromLibrary('preheader')}>+ From library</button></span>
          <input value={d.preheader} onChange={(e) => set({ preheader: e.target.value })} placeholder="The preview line after the subject in the inbox" /></label>
        <div className="tabs" style={{ marginBottom: 0 }}>
          <button className={mode === 'blocks' ? 'on' : ''} onClick={() => switchMode('blocks')}>Build with blocks</button>
          <button className={mode === 'html' ? 'on' : ''} onClick={() => switchMode('html')}>Custom HTML</button>
        </div>
        {mode === 'html' ? (
          <label className="field"><span>Email HTML</span>
            <textarea className="mono" style={{ minHeight: 420 }} value={d.html_override} onChange={(e) => set({ html_override: e.target.value })} placeholder="<html>…</html>" spellCheck={false} />
            <div className="hint">Use <code>{'{{asset:ast_…}}'}</code> for an image, <code>{'{{account:name}}'}</code> for the brand's content, and Braze Liquid such as <code>{'{{${first_name}}}'}</code> and <code>{'{{${unsubscribe_url}}}'}</code>.
              While there's custom HTML, it's what's sent: the blocks aren't.</div>
          </label>
        ) : (<>
          {pickKit('header')}
          {d.blocks.map((b, i) => (
            <div className="block" key={i}>
              <div className="block-head">
                <span className="ty">{b.type}</span>
                <code className="small muted" title={b.id ? "This block's id in this email" : 'Gets its id when the email is saved'}>{b.id || 'new block'}</code>
                <span className="grow" />
                <button className="btn ghost icon-btn sm" disabled={i === 0} onClick={() => move(i, -1)} title="Move up">↑</button>
                <button className="btn ghost icon-btn sm" disabled={i === d.blocks.length - 1} onClick={() => move(i, 1)} title="Move down">↓</button>
                <button className="btn ghost icon-btn sm danger" onClick={() => set({ blocks: d.blocks.filter((_, j) => j !== i) })} title="Remove block">✕</button>
              </div>
              {b.content_block_id ? (
                <div className="linked-block">
                  <div className="row small wrap"><span className="grow">Content block <b>{b.content_block_name || b.content_block_id}</b> <code className="muted">{b.content_block_id}</code></span>
                    <button className="btn sm" onClick={() => editInLibrary(i)} title="Change the content block: every email that uses it changes">Edit for every email</button>
                    <button className="btn sm" onClick={() => setBlock(i, { content_block_id: undefined, content_block_name: undefined })} title="Change it here only: it becomes its own content block when you save">Change in this email only</button></div>
                  {b.type === 'image' ? (
                    <div className="row small">{b.asset_id && thumbs[b.asset_id] && <img src={thumbs[b.asset_id]} alt="" className="mini-thumb" />}<span className="muted">{b.alt || 'Image'} · image <code>{b.asset_id}</code></span></div>
                  ) : <div className="small muted">{b.type === 'button' ? `${b.text} → ${b.url}` : String(b.text || b.type).slice(0, 200)}</div>}
                </div>
              ) : (<>
                <BlockFields b={b} thumb={b.asset_id ? thumbs[b.asset_id] : undefined} onChange={(p) => setBlock(i, p)} onPick={() => setPicking(i)} />
                <div className="hint">In this email only: when you save, it's linked to the library's content block with the same content, or becomes a new one.</div>
              </>)}
            </div>))}
          <div className="row wrap">
            <span className="small muted">Add:</span>
            <button className="btn sm primary" onClick={() => setFromLibrary('block')} title="A reusable content block">+ From library</button>
            {BLOCK_TYPES.map((t) => <button key={t} className="btn sm" onClick={() => set({ blocks: [...d.blocks, { ...NEW_BLOCK[t] }] })}>+ {t}</button>)}
          </div>
          {pickKit('footer')}
          <label className="field"><span>Footer text (optional)</span><input value={d.footer} onChange={(e) => set({ footer: e.target.value })} placeholder="Empty: the brand's footer text, or the footer's own" />
            <div className="hint">An unsubscribe link (<code>{'{{${unsubscribe_url}}}'}</code>) is always added below it.</div></label>
        </>)}
      </div>
      <div className="preview">
        <div className="row small muted" style={{ padding: '8px 12px', background: '#fff', borderBottom: '1px solid var(--line)' }}>
          <b style={{ color: 'var(--ink)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{d.subject || 'No subject'}</b><span className="grow" />
          <button className="btn sm ghost" onClick={download} title="The email as an HTML file, with Liquid left in">Download HTML</button>
          <BrandSelect brand={brand} setBrand={setBrand} />
        </div>
        <iframe srcDoc={html} sandbox="allow-same-origin" title="Email preview" />
      </div>
      {picking !== null && <AssetPicker current={d.blocks[picking]?.asset_id} onClose={() => setPicking(null)}
        onPick={(a) => { setThumbs((t) => ({ ...t, [a.id]: a.url })); setBlock(picking, { asset_id: a.id, alt: d.blocks[picking].alt || a.alt || a.name }); setPicking(null); }} />}
      {fromLibrary && <LibraryPicker only={fromLibrary === 'block' ? undefined : fromLibrary} onClose={() => setFromLibrary(null)} onPick={(x) => {
        if (fromLibrary !== 'block') set({ [fromLibrary]: x.block.text || '' } as Partial<Draft>);
        else {
          if (x.image_url && x.block.asset_id) setThumbs((t) => ({ ...t, [x.block.asset_id!]: x.image_url! }));
          set({ blocks: [...d.blocks, { ...x.block, content_block_id: x.content_block_id, content_block_name: x.name }] });
        }
        setFromLibrary(null);
      }} />}
      {libEdit && <LibraryEditor x={libEdit.x} onClose={() => setLibEdit(null)}
        onSaved={(x) => { setBlock(libEdit.i, { ...x.block, content_block_id: x.content_block_id, content_block_name: x.name }); setLibEdit(null); }} />}
    </div>
  );
}

// --- an ad ---------------------------------------------------------------------------------------------------------------
function useAdPreview(id: string, d: Draft, brand: string, on = true) {
  const [p, setP] = useState<{ html: string; tracking_url: string; params: Record<string, string> } | null>(null);
  const body = { channel: 'ad', id, brand_id: brand, journey: d.journey, campaign_id: d.campaign_id, platform: d.platform, headline: d.headline, primary_text: d.primary_text, link_description: d.link_description, cta: d.cta,
    landing_url: d.landing_url, utm: d.utm, images: d.images };
  const key = JSON.stringify(body);
  useEffect(() => {
    if (!on) return;
    const t = setTimeout(() => api<any>('POST', '/api/preview', body).then(setP).catch(() => {}), 300);
    return () => clearTimeout(t);
  }, [key, on]);
  return p;
}

function AdContent({ id, d, set, brand, setBrand }: { id: string; d: Draft; set: (p: Partial<Draft>) => void; brand: string; setBrand: (b: string) => void }) {
  const { me } = useMe();
  const p = useAdPreview(id, d, brand);
  const [picking, setPicking] = useState(false);
  const [imgs, setImgs] = useState<Record<string, Image>>({});
  useEffect(() => { api<{ images: Image[] }>('GET', '/api/images').then((r) => setImgs(Object.fromEntries(r.images.map((a) => [a.id, a])))).catch(() => {}); }, []);
  const lim = me.ad.platforms.find((x) => x.id === d.platform)?.limits || { headline: 0, primary_text: 0, description: 0 };
  const count = (v: string, n: number) => <span className={`count ${n && v.length > n ? 'over' : ''}`} style={{ marginLeft: 'auto', fontWeight: 400 }}>{v.length}{n ? ` / about ${n}` : ''}</span>;
  const fit = (a: Image) => {  // the placement its shape is closest to
    const r = a.width / a.height; const shapes: [string, number][] = [['square', 1], ['landscape', 1.91], ['portrait', 0.8], ['story', 0.5625]];
    return shapes.sort((x, y) => Math.abs(x[1] - r) - Math.abs(y[1] - r))[0][0];
  };
  const setImage = (i: number, patch: Partial<AdImage>) => set({ images: d.images.map((x, j) => (j === i ? { ...x, ...patch } : x)) });
  return (
    <div className="editor">
      <div className="stack">
        <div className="grid2">
          <label className="field"><span>Platform</span><select value={d.platform} onChange={(e) => set({ platform: e.target.value })}>{me.ad.platforms.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
            <div className="hint">Sets the UTM source and medium, and how long the words can be before they're cut off.</div></label>
          <label className="field"><span>Call to action</span><select value={d.cta} onChange={(e) => set({ cta: e.target.value })}><option value="">None</option>{me.ad.ctas.map((c) => <option key={c} value={c}>{c}</option>)}</select></label>
        </div>
        <div className="field"><span className="label">Images</span>
          {d.images.length === 0 && <div className="small muted">None yet. An ad needs at least one; add one for each shape it runs in.</div>}
          {d.images.map((x, i) => {
            const a = imgs[x.asset_id];
            return (
              <div className="block" key={x.asset_id} style={{ marginBottom: 8 }}>
                <div className="row">
                  {a ? <img src={a.url} alt="" className="mini-thumb" style={{ width: 64, height: 64 }} /> : <span className="small muted">…</span>}
                  <div className="grow"><b>{a?.name || x.asset_id}</b><div className="small muted">{a ? `${a.width}×${a.height}` : ''} · <code>{x.asset_id}</code></div></div>
                  <select value={x.placement} onChange={(e) => setImage(i, { placement: e.target.value })} style={{ width: 170 }} title="Where this image runs">{me.ad.placements.map((pl) => <option key={pl.id} value={pl.id}>{pl.name}</option>)}</select>
                  <button className="btn ghost icon-btn sm danger" onClick={() => set({ images: d.images.filter((_, j) => j !== i) })} title="Take it out of the ad">✕</button>
                </div>
              </div>);
          })}
          <div><button className="btn sm primary" onClick={() => setPicking(true)}>+ Add an image</button></div>
          <div className="hint">From Assets › Images (or upload one here). Each gets the placement its shape fits: square 1:1, landscape 1.91:1, portrait 4:5, story 9:16. Change it if it's meant for another.</div>
        </div>
        <label className="field"><span className="row label"><span>Primary text</span>{count(d.primary_text, lim.primary_text)}</span>
          <textarea rows={3} value={d.primary_text} onChange={(e) => set({ primary_text: e.target.value })} placeholder="The words above the image" /></label>
        <label className="field"><span className="row label"><span>Headline</span>{count(d.headline, lim.headline)}</span>
          <input value={d.headline} onChange={(e) => set({ headline: e.target.value })} placeholder="You may be eligible for Twin" /></label>
        <label className="field"><span className="row label"><span>Description</span>{count(d.link_description, lim.description)}</span>
          <input value={d.link_description} onChange={(e) => set({ link_description: e.target.value })} placeholder="A short line under the headline (optional)" /></label>
        <div className="hint">A brand's content goes in with <code>{'{{account:key}}'}</code>, in the words and in the landing page. The landing page and its UTM tags are under Filing, tags and tracking.</div>
      </div>
      <div className="preview">
        <div className="row small muted" style={{ padding: '8px 12px', background: '#fff', borderBottom: '1px solid var(--line)' }}>
          <b style={{ color: 'var(--ink)' }}>How it reads</b><span className="small muted">a likeness, not the platform's exact layout</span><span className="grow" /><BrandSelect brand={brand} setBrand={setBrand} />
        </div>
        <iframe srcDoc={p?.html || ''} sandbox="allow-same-origin" title="Ad preview" />
      </div>
      {picking && <AssetPicker onClose={() => setPicking(false)} onPick={(a) => {
        setImgs((m) => ({ ...m, [a.id]: a }));
        if (!d.images.some((x) => x.asset_id === a.id)) set({ images: [...d.images, { asset_id: a.id, placement: fit(a) }] });
        setPicking(false);
      }} />}
    </div>
  );
}

// --- a mail piece ------------------------------------------------------------------------------------------------------
function useMailPreview(id: string, d: Draft, brand: string, on = true) {
  const [p, setP] = useState<MailPreview | null>(null);
  const body = { channel: 'direct_mail', id, brand_id: brand, journey: d.journey, campaign_id: d.campaign_id, mail_type: d.mail_type, size: d.size, front_html: d.front_html, back_html: d.back_html, html: d.html,
    template_id: d.template_id, back_template_id: d.back_template_id, landing_url: d.landing_url, utm: d.utm, creative: d.creative };
  const key = JSON.stringify(body);
  useEffect(() => {
    if (!on) return;
    const t = setTimeout(() => api<MailPreview>('POST', '/api/preview', body).then(setP).catch((e) => setP({ tracking_url: '', params: {}, error: e.message })), 300);
    return () => clearTimeout(t);
  }, [key, on]);
  return { p, ask: (extra: object) => api<MailPreview>('POST', '/api/preview', { ...body, ...extra }) };
}

function MailContent({ id, d, set, brand, setBrand }: { id: string; d: Draft; set: (p: Partial<Draft>) => void; brand: string; setBrand: (b: string) => void }) {
  const toast = useToast();
  const { p, ask } = useMailPreview(id, d, brand);
  const [pdfing, setPdfing] = useState(false);
  const [picking, setPicking] = useState(false);
  const letter = d.mail_type === 'letter';
  const sides: ['front_html' | 'back_html' | 'html', string][] = letter ? [['html', 'Letter']] : [['front_html', 'Front'], ['back_html', 'Back']];
  const hasDesign = sides.some(([k]) => (d[k] || '').trim());
  const starter = async () => {
    if (hasDesign && !confirm(`Replace the design with the standard ${letter ? 'letter' : `${d.size} postcard`}?`)) return;
    try { const r = await ask({ starter: true }); if (r.starter) set(letter ? { html: r.starter.html } : { front_html: r.starter.front_html, back_html: r.starter.back_html }); } catch (e: any) { toast(e.message, true); }
  };
  const showPdf = async () => {
    const tab = window.open('', '_blank');
    setPdfing(true);
    try {
      const r = await ask({ pdf: true });
      if (!r.pdf) throw new Error(r.error || "Couldn't make the PDF");
      const bytes = Uint8Array.from(atob(r.pdf.split(',')[1]), (c) => c.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' }));
      if (tab) tab.location.href = url; else window.open(url, '_blank');
    } catch (e: any) { tab?.close(); toast(e.message, true); } finally { setPdfing(false); }
  };
  const setCreative = (c: Partial<Draft['creative']>) => set({ creative: { ...d.creative, ...c } });
  return (
    <div className="editor">
      <div className="stack">
        <div className="field"><span className="label">Mail piece</span>
          <div className="row wrap">
            <div className="seg">
              <button className={d.mail_type === 'postcard' ? 'on' : ''} onClick={() => set({ mail_type: 'postcard' })}>Postcard</button>
              <button className={d.mail_type === 'letter' ? 'on' : ''} onClick={() => set({ mail_type: 'letter' })}>Letter</button>
            </div>
            {!letter && <select value={d.size} onChange={(e) => set({ size: e.target.value })} style={{ width: 110 }}>{['4x6', '6x9', '6x11'].map((x) => <option key={x} value={x}>{x} in</option>)}</select>}
            <button className="btn sm" onClick={starter}>{hasDesign ? 'Replace with' : 'Start from'} the standard {letter ? 'letter' : `${d.size} postcard`}</button>
          </div>
          <div className="hint">Print-ready HTML: {letter ? '8.5x11 pages, the top of page one left for the address' : 'full bleed, the right side of the back left blank for the address and postage'}.</div>
        </div>
        {sides.map(([k, label]) => {
          const n = (d[k] || '').length, merged = p?.lengths?.[k];
          return (
            <label className="field html-field" key={k}><span className="row"><span className="grow">{label} HTML</span>
              <span className={`count ${n > LIMIT || (merged ?? 0) > LIMIT ? 'over' : ''}`} title="Lob takes at most 10,000 characters a side">{n.toLocaleString()}{merged != null && merged !== n ? ` (${merged.toLocaleString()} merged)` : ''} / {LIMIT.toLocaleString()}</span></span>
              <textarea rows={8} value={d[k] || ''} spellCheck={false} onChange={(e) => set({ [k]: e.target.value } as Partial<Draft>)}
                placeholder={`Empty: the ${label.toLowerCase()} is printed from the partner's template id below.`} />
            </label>);
        })}
        <div className="hint" style={{ marginTop: 4 }}>Merge fields: {MAIL_FIELDS.map((f) => <code key={f} style={{ marginRight: 4 }}>{`{{${f}}}`}</code>)}. <b>first_name</b> and <b>last_name</b> are left for the print partner to fill in per person; the rest are filled in here, for the brand it's sent for.
          {p?.unknown_fields?.length ? <b className="count over"> Not known (would print empty): {p.unknown_fields.map((f) => `{{${f}}}`).join(', ')}</b> : null}</div>
        <div className={letter ? '' : 'grid2'}>
          <label className="field"><span>{letter ? 'Template id' : 'Front template id'}</span><input value={d.template_id} onChange={(e) => set({ template_id: e.target.value })} placeholder="The partner's own template, for a side without HTML" /></label>
          {!letter && <label className="field"><span>Back template id</span><input value={d.back_template_id} onChange={(e) => set({ back_template_id: e.target.value })} placeholder="Empty: the front's" /></label>}
        </div>
        <div className="field">
          <div className="row"><span className="grow" style={{ fontWeight: 650 }}>The print-ready PDF (the proof)</span>
            <button className="btn sm" disabled={pdfing} onClick={showPdf}>{pdfing ? 'Making…' : '⤓ See the proof PDF'}</button></div>
          <div className="hint">Goes along whenever the piece is sent to a destination, as a link. Its words come from the design; these replace them when filled in.</div>
          <div className="grid3">
            <label className="field sub"><span>Headline</span><input value={d.creative.headline} onChange={(e) => setCreative({ headline: e.target.value })} placeholder="{{first_name}}, this is for you!" /></label>
            <label className="field sub"><span>Offer code</span><input value={d.creative.offer_code} onChange={(e) => setCreative({ offer_code: e.target.value })} placeholder="SAVE20" /></label>
            <label className="field sub"><span>Front image</span><div className="row"><input value={d.creative.image_asset_id} onChange={(e) => setCreative({ image_asset_id: e.target.value.trim() })} placeholder="ast_…" />
              <button type="button" className="btn sm" onClick={() => setPicking(true)}>Choose</button></div></label>
          </div>
        </div>
        <label className="field"><span>Words, as plain text</span>
          <textarea rows={3} value={d.print_copy} onChange={(e) => set({ print_copy: e.target.value })} placeholder="FRONT: … BACK: Hi {{first_name}}, …" />
          <div className="hint">For reading and review, and for whoever designs a partner template. It goes along in the package; it isn't what's printed.</div></label>
      </div>
      <div className="preview mail-preview">
        <div className="row small muted" style={{ padding: '8px 12px', background: '#fff', borderBottom: '1px solid var(--line)' }}>
          <b style={{ color: 'var(--ink)' }}>The printed piece</b><span className="grow" /><BrandSelect brand={brand} setBrand={setBrand} />
        </div>
        <div className="mail-preview-body">
          {sides.map(([k, label]) => (
            <div key={k}>
              <div className="print-side">{label}{p?.[k] ? '' : ' · from the partner template'}</div>
              {p?.[k] ? <PrintPreview html={p[k]!} size={letter ? 'letter' : d.size} width={letter ? 460 : 606} title={`${label} for a sample person`} />
                : <div className="mail-qr-big none" style={{ width: '100%', height: 80 }}>{(d[k] || '').trim() ? 'Loading…' : 'No HTML: the partner template is printed'}</div>}
            </div>))}
          <div className="small muted">For a sample person{brand ? '' : ' and no brand (choose one above for its logo and color)'}.{!letter && ' The dashed box is where the partner prints the address and postage.'}</div>
          {p?.error && <div className="small" style={{ color: 'var(--bad)' }}>{p.error} It's set under Filing, tags and tracking.</div>}
        </div>
      </div>
      {picking && <AssetPicker current={d.creative.image_asset_id} onClose={() => setPicking(false)} onPick={(a) => { setCreative({ image_asset_id: a.id }); setPicking(false); }} />}
    </div>
  );
}

// --- filing, tags and tracking -----------------------------------------------------------------------------------------
function FilingTab({ m, d, set, brand }: { m: Message; d: Draft; set: (p: Partial<Draft>) => void; brand: string }) {
  const ad = m.channel === 'ad';
  const mail = m.channel === 'direct_mail' || ad;  // tagged the same way: a landing page with UTM tags
  const u: Utm = mail ? d.utm : d.link_tracking;
  const setU = (p: Partial<Utm>) => (mail ? set({ utm: { ...d.utm, ...p } }) : set({ link_tracking: { ...d.link_tracking, ...p } }));
  const { me } = useMe();
  const mailP = useMailPreview(m.id, d, brand, m.channel === 'direct_mail').p;
  const adP = useAdPreview(m.id, d, brand, ad);
  const p = ad ? adP : mailP;
  const plat = ad ? d.platform : '';
  const src = ad ? ({ meta: 'meta', google: 'google', linkedin: 'linkedin', display: 'display' } as Record<string, string>)[plat] || 'paid' : mail ? 'direct_mail' : 'email';
  const med = ad ? ({ meta: 'paid_social', google: 'cpc', linkedin: 'paid_social', display: 'display' } as Record<string, string>)[plat] || 'paid' : mail ? 'print' : 'email';
  void me;
  const slug = d.journey.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const on = mail || d.link_tracking.enabled;
  const params: Record<string, string> = on ? Object.fromEntries(Object.entries({ utm_source: u.source || src, utm_medium: u.medium || med,
    utm_campaign: u.campaign || d.campaign_id.trim() || slug || m.id, utm_content: u.content || m.id, utm_term: u.term, utm_id: d.campaign_id.trim() }).filter(([, v]) => v)) : {};
  return (
    <div className="grid2" style={{ alignItems: 'start' }}>
      <div className="panel pad stack">
        <h3>Filing</h3>
        <div className="small muted">How it's found: Customer stage › Objective › Lifecycle journey, the program, the journey it belongs to and its campaign id. A name that isn't in the lists yet is added to them.
          The campaign id goes wherever the message does: it's the default <code>utm_campaign</code> and <code>utm_id</code> of its links, and a tag on it and on each content block it's built from.</div>
        <FilingFields value={d} onChange={set} />
        <label className="field"><span>Tags</span><input value={d.tags} onChange={(e) => set({ tags: e.target.value })} placeholder="welcome, t2d, q1-campaign" />
          <div className="hint">Free words, separated by commas. They go along to destinations that take tags.</div></label>
        <label className="field"><span>Description</span><textarea rows={2} value={d.description} onChange={(e) => set({ description: e.target.value })} placeholder="What it's for, and anything a partner should know" /></label>
        <div className="small muted">Ids: message <Id id={m.id} />{Array.isArray(m.blocks) && m.blocks.length > 0 && <> · {m.blocks.length} blocks ({m.blocks.filter((b) => b.content_block_id).length} from the library)</>}</div>
      </div>
      <div className="panel pad stack">
        <h3>{mail ? 'Landing page and UTM tags' : 'UTM tracking'}</h3>
        {mail ? (
          <label className="field"><span>Landing page</span><input value={d.landing_url} onChange={(e) => set({ landing_url: e.target.value })} placeholder="https://www.twinhealth.com/start" />
            <div className="hint">Where the {ad ? 'ad' : 'QR code'} goes, with the tags below added. A full https:// address.</div></label>
        ) : (
          <label className="row small" style={{ gap: 6 }}><input type="checkbox" style={{ width: 'auto' }} checked={d.link_tracking.enabled} onChange={(e) => set({ link_tracking: { ...d.link_tracking, enabled: e.target.checked } })} />
            Add UTM tags to every link in the email</label>)}
        {on && (<>
          <div className="grid3">
            <label className="field sub"><span>Source</span><input value={u.source} onChange={(e) => setU({ source: e.target.value })} placeholder={src} /></label>
            <label className="field sub"><span>Medium</span><input value={u.medium} onChange={(e) => setU({ medium: e.target.value })} placeholder={med} /></label>
            <label className="field sub"><span>Campaign</span><input value={u.campaign} onChange={(e) => setU({ campaign: e.target.value })} placeholder={d.campaign_id.trim() || slug || m.id} /></label>
            <label className="field sub"><span>Content</span><input value={u.content} onChange={(e) => setU({ content: e.target.value })} placeholder={m.id} /></label>
            <label className="field sub"><span>Term</span><input value={u.term} onChange={(e) => setU({ term: e.target.value })} placeholder="optional" /></label>
          </div>
          <div className="hint">Empty fields use the default shown: the campaign is the campaign id (or else the journey), the content is the message id. {mail ? 'Tags only: nothing about who gets it.'
            : 'Not added to mailto:, tel:, #anchors, links with Liquid in them (the unsubscribe link) or images; a utm_ tag already on a link is kept.'}</div>
          <table className="list"><tbody>{Object.entries(params).map(([k, v]) => <tr key={k}><td className="small muted">{k}</td><td><code className="wrap-code">{v}</code></td></tr>)}</tbody></table>
          {mail && p?.tracking_url && <div><div className="small bold">What the {ad ? 'ad' : 'QR code'} opens</div><code className="wrap-code">{p.tracking_url}</code></div>}
        </>)}
      </div>
    </div>
  );
}

function History({ id, current, dirty, onRestored }: { id: string; current: number; dirty: boolean; onRestored: (m: Message) => void }) {
  const toast = useToast();
  const [rows, setRows] = useState<{ version: number; at: string; by: string; note: string }[] | null>(null);
  useEffect(() => { api<{ versions: any[] }>('GET', `/api/messages/${id}/versions`).then((r) => setRows(r.versions)).catch((e) => toast(e.message, true)); }, [id, current]);
  const back = async (v: number) => { try { onRestored(await api<Message>('POST', `/api/messages/${id}/restore`, { version: v })); toast(`Version ${v} is back, as a new version`); } catch (e: any) { toast(e.message, true); } };
  return (
    <div className="panel pad">
      <div className="small muted" style={{ marginBottom: 10 }}>A change to what the message says or shows is a new version; its name, status, filing and tags aren't. Putting one back makes a new version with that content.</div>
      {rows === null ? <div className="empty">Loading…</div> : (
        <table className="list"><thead><tr><th>Version</th><th>When</th><th>By</th><th>What</th><th /></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.version}><td><b>v{r.version}</b> {r.version === current && <span className="pill live">current</span>}</td><td className="small">{stamp(r.at)}</td><td className="small">{r.by}</td><td className="small muted">{r.note}</td>
              <td style={{ textAlign: 'right' }}>{r.version !== current && <button className="btn sm" disabled={dirty} title={dirty ? 'Save or discard your changes first' : ''} onClick={() => back(r.version)}>Put back</button>}</td></tr>))}
          </tbody></table>)}
    </div>
  );
}
