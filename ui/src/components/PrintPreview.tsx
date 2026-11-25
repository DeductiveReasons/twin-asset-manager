// One printed side of a mail piece at scale: its whole page (bleed included, at 96 px to the inch, as the browser
// lays out inches) in an iframe, shrunk to `width` pixels. The HTML comes merged for a sample person from the API,
// with the address block outlined.
export const PAGE_IN: Record<string, [number, number]> = { '4x6': [6.25, 4.25], '6x9': [9.25, 6.25], '6x11': [11.25, 6.25], letter: [8.5, 11] };

export default function PrintPreview({ html, size, width, title, onClick }: { html: string; size: string; width: number; title: string; onClick?: () => void }) {
  const [w, h] = PAGE_IN[size] || PAGE_IN['4x6'];
  const scale = width / (w * 96);
  return (
    <div className="print-frame" style={{ width, height: Math.round(h * 96 * scale) }} onClick={onClick} title={title}>
      <iframe srcDoc={html} sandbox="allow-same-origin" tabIndex={-1} title={title} style={{ width: w * 96, height: h * 96, transform: `scale(${scale})` }} />
    </div>
  );
}
