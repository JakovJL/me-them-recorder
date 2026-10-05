function point(matrix, x, y) {
  return `${(matrix.a * x + matrix.c * y + matrix.e).toFixed(2)} ${(matrix.b * x + matrix.d * y + matrix.f).toFixed(2)}`;
}

// Both endpoints and their tangents follow the rendered paper transforms,
// including rotation, drift and phase transitions, in SVG user coordinates.
export function summaryConnectionPath(source, sheet, { width, left, y }) {
  const edge = left ? width : 0;
  const sheetEdge = left ? 204 : 316;
  const direction = left ? 1 : -1;
  return `M${point(source, edge, 16)} C${point(source, edge + direction * 48, 16)}, ${point(sheet, sheetEdge - direction * 44, y)}, ${point(sheet, sheetEdge, y)}`;
}

export function connectSummaryFragments(svg, fragments) {
  // SVG layout is unavailable in non-rendering test/SSR environments.
  if (typeof svg.getCTM !== 'function') return {};
  const doc = svg.ownerDocument;
  const win = doc.defaultView;
  const media = win.matchMedia('(prefers-reduced-motion: reduce)');
  const cards = [...svg.querySelectorAll('.fragment-paper')];
  const sheet = svg.querySelector('.document-drift');
  const paths = [...svg.querySelectorAll('.thread')];
  const signals = [...svg.querySelectorAll('.thread-signal')];
  let frame = 0;
  let visible = true;
  let destroyed = false;

  function update() {
    const rootMatrix = svg.getCTM();
    const sheetMatrix = sheet.getCTM();
    if (!rootMatrix || !sheetMatrix) return;
    const inverse = rootMatrix.inverse();
    const target = inverse.multiply(sheetMatrix);
    cards.forEach((card, i) => {
      const matrix = card.getCTM();
      if (!matrix) return;
      const d = summaryConnectionPath(inverse.multiply(matrix), target, {
        width: fragments[i].width, left: fragments[i].x < 0, y: 58 + (i % 3) * 36,
      });
      if (paths[i].getAttribute('d') !== d) {
        paths[i].setAttribute('d', d);
        signals[i].setAttribute('d', d);
      }
    });
  }
  function animate() {
    if (destroyed) return;
    // Match the same rendered frame as the CSS transforms; throttling here
    // would detach the curves during fast transitions. No Svelte state writes.
    update();
    frame = win.requestAnimationFrame(animate);
  }
  function refresh() {
    if (destroyed) return;
    win.cancelAnimationFrame(frame);
    frame = 0;
    if (doc.visibilityState === 'hidden' || !visible) return;
    update();
    if (!media.matches && !doc.documentElement.classList.contains('motion-off')) {
      frame = win.requestAnimationFrame(animate);
    }
  }
  const observer = new win.MutationObserver(refresh);
  const intersection = new win.IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    refresh();
  });
  intersection.observe(svg);
  observer.observe(doc.documentElement, { attributes: true, attributeFilter: ['class'] });
  observer.observe(svg.closest('.summary-machine'), { attributes: true, attributeFilter: ['data-phase'] });
  doc.addEventListener('visibilitychange', refresh);
  media.addEventListener('change', refresh);
  refresh();

  return {
    destroy() {
      destroyed = true;
      win.cancelAnimationFrame(frame);
      observer.disconnect();
      intersection.disconnect();
      doc.removeEventListener('visibilitychange', refresh);
      media.removeEventListener('change', refresh);
    },
  };
}
