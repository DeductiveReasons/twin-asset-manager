// Unsaved changes. Nothing is saved until Save is pressed; an editor with changes registers a guard, and leaving it
// (closing its window, going to another page or tab, closing the browser tab) first asks: keep editing, discard the
// changes, or save them. Modal asks in its own footer; the app asks for page changes (main.tsx) and FunnelView for
// its tabs, through confirmLeave.
import { useEffect, useRef } from 'react';

export type SaveFn = () => Promise<boolean | void> | boolean | void; // false: the save failed, so stay
type Guard = { dirty: boolean; save?: SaveFn };
const guards: Guard[] = [];
let asker: ((save: SaveFn | undefined, go: () => void) => void) | null = null;

export const setLeaveAsker = (f: typeof asker) => { asker = f; };
export const hasUnsaved = () => guards.some((g) => g.dirty);
export const isChanged = (a: unknown, b: unknown) => JSON.stringify(a) !== JSON.stringify(b);

/** Runs go now, or once the person has saved or discarded their changes. */
export function confirmLeave(go: () => void) {
  const g = [...guards].reverse().find((x) => x.dirty);
  if (g && asker) asker(g.save, go);
  else go();
}

export function useLeaveGuard(dirty: boolean, save?: SaveFn) {
  const g = useRef<Guard>({ dirty, save });
  g.current.dirty = dirty;
  g.current.save = save;
  useEffect(() => {
    const x = g.current;
    guards.push(x);
    return () => { guards.splice(guards.indexOf(x), 1); };
  }, []);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    addEventListener('beforeunload', warn);
    return () => removeEventListener('beforeunload', warn);
  }, [dirty]);
}
