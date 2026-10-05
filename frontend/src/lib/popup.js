// Viewport placement for dropdowns/disclosures, independent of scroll panes.
export function popupPlacement(anchor, height, viewport, { align = 'start', minWidth = 0, maxHeight = 240 } = {}) {
  const margin = 8;
  const gap = 4;
  const width = Math.min(Math.max(anchor.width, minWidth), Math.max(0, viewport.width - margin * 2));
  const left = Math.max(margin, Math.min(align === 'end' ? anchor.right - width : anchor.left, viewport.width - margin - width));
  const below = Math.max(0, viewport.height - anchor.bottom - gap - margin);
  const above = Math.max(0, anchor.top - gap - margin);
  const up = below < Math.min(height, maxHeight) && above > below;
  const available = Math.min(maxHeight, up ? above : below);
  const top = up ? anchor.top - gap - Math.min(height, available) : anchor.bottom + gap;
  return { left, top: Math.max(margin, Math.min(top, viewport.height - margin - Math.min(height, available))), width, maxHeight: available };
}

export function floatingPopup(node, { anchor, ...options }) {
  const doc = node.ownerDocument;
  const win = doc.defaultView;
  const modal = anchor.closest('[role="dialog"]');
  let portalled = false;
  // Top-layer popovers keep their DOM/AT ancestry and escape overflow and
  // transforms. The fallback is for older embedded WebView2 runtimes/jsdom.
  if (typeof node.showPopover === 'function') {
    node.setAttribute('popover', 'manual');
    node.showPopover();
  } else {
    (anchor.closest('[data-dialog-layer]') || doc.body).append(node);
    if (modal) modal.setAttribute('aria-owns', node.id);
    portalled = true;
  }
  function position(event) {
    if (event && node.contains(event.target)) return;
    const rect = anchor.getBoundingClientRect();
    const viewport = { width: doc.documentElement.clientWidth || win.innerWidth, height: doc.documentElement.clientHeight || win.innerHeight };
    // Apply width before measuring wrapped option rows.
    const preliminary = popupPlacement(rect, 0, viewport, options);
    node.style.width = `${preliminary.width}px`;
    const placement = popupPlacement(rect, node.scrollHeight + 2, viewport, options);
    for (const [key, value] of Object.entries(placement)) {
      const css = `${value}px`;
      if (node.style[key] !== css) node.style[key] = css;
    }
  }
  position();
  win.addEventListener('resize', position);
  win.addEventListener('scroll', position, true);
  const observer = typeof win.ResizeObserver === 'function' ? new win.ResizeObserver(() => position()) : null;
  observer?.observe(anchor);
  observer?.observe(node);
  return {
    destroy() {
      observer?.disconnect();
      win.removeEventListener('resize', position);
      win.removeEventListener('scroll', position, true);
      if (portalled) {
        if (modal?.getAttribute('aria-owns') === node.id) modal.removeAttribute('aria-owns');
        node.remove();
      }
    },
  };
}
