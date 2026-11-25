import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { SaveFn, useLeaveGuard } from '../guard';

// A window over the page. With dirty (unsaved changes), closing it (✕, Escape, a click outside, or a CancelButton in
// the footer) first asks, in a box in the middle of the screen (wherever the window is scrolled to): keep editing,
// discard the changes, or save them (onSave).
const CloseCtx = createContext<() => void>(() => {});
export const useModalClose = () => useContext(CloseCtx);
export function CancelButton({ children = 'Cancel' }: { children?: ReactNode }) {
  const close = useModalClose();
  return <button className="btn" onClick={close}>{children}</button>;
}

const open: object[] = []; // the windows open now, the top one last: Escape closes only the top one

export default function Modal({ title, onClose, children, foot, narrow, dirty = false, onSave }: {
  title: ReactNode; onClose: () => void; children: ReactNode; foot?: ReactNode; narrow?: boolean; dirty?: boolean; onSave?: SaveFn;
}) {
  const [asking, setAsking] = useState(false);
  const [saving, setSaving] = useState(false);
  const me = useRef({});
  useLeaveGuard(dirty, onSave);
  useEffect(() => { const x = me.current; open.push(x); return () => { open.splice(open.indexOf(x), 1); }; }, []);
  useEffect(() => { if (!dirty) setAsking(false); }, [dirty]);
  const close = useCallback(() => (dirty ? setAsking(true) : onClose()), [dirty, onClose]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape' && open[open.length - 1] === me.current) (asking ? setAsking(false) : close()); };
    addEventListener('keydown', k);
    return () => removeEventListener('keydown', k);
  }, [close, asking]);
  const save = async () => {
    if (!onSave) return;
    setSaving(true);
    try { if ((await onSave()) !== false) setAsking(false); } finally { setSaving(false); }
  };
  return (
    <CloseCtx.Provider value={close}>
      <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) close(); }}>
        <div className={`modal ${narrow ? 'narrow' : ''}`} role="dialog" aria-modal>
          <div className="modal-head"><h2 className="grow">{title}</h2><button className="btn ghost icon-btn" onClick={close} aria-label="Close">✕</button></div>
          <div className="modal-body">{children}</div>
          {foot && <div className="modal-foot">{foot}</div>}
          {asking && (
            <div className="unsaved-scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) setAsking(false); }}>
              <div className="unsaved-pop" role="alertdialog" aria-modal aria-labelledby="unsaved-title">
                <h3 id="unsaved-title">Save your changes?</h3>
                <p>You have changes that aren't saved yet. Save them before you close this, or discard them?</p>
                <div className="row">
                  <button className="btn" style={{ marginRight: 'auto' }} onClick={() => setAsking(false)}>Keep editing</button>
                  <button className="btn danger" onClick={onClose}>Discard changes</button>
                  {onSave && <button className="btn primary" disabled={saving} onClick={save} autoFocus>{saving ? 'Saving…' : 'Save'}</button>}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </CloseCtx.Provider>
  );
}
