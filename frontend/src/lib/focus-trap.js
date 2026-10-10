export function firstActionableIndex(controls) {
  const index = controls.findIndex((control) => !control?.disabled);
  return index < 0 ? 0 : index;
}

export function focusCycleIndex(currentIndex, count, backwards = false) {
  if (count <= 0) return -1;
  if (currentIndex < 0 || currentIndex >= count) return backwards ? count - 1 : 0;
  const step = backwards ? -1 : 1;
  return (currentIndex + step + count) % count;
}

export function restoreFocus(element) {
  if (!element || element.isConnected === false || typeof element.focus !== 'function') return false;
  if (element.nodeType && !isAvailable(element)) return false;
  element.focus({ preventScroll: true });
  return !element.nodeType || element.ownerDocument.activeElement === element;
}

const controlSelector = 'button, input, select, textarea, a[href], area[href], summary, [tabindex], [contenteditable="true"]';

export function isAvailable(element) {
  if (!element?.isConnected || element.matches(':disabled, input[type="hidden"]')) return false;
  for (let node = element; node; node = node.parentElement) {
    if (node.hidden || node.inert || node.hasAttribute('inert')) return false;
    const style = node.ownerDocument.defaultView.getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden' || style.visibility === 'collapse') return false;
    if (node.tagName === 'DETAILS' && !node.open && !node.querySelector('summary')?.contains(element)) return false;
  }
  return true;
}

export function tabbableControls(root) {
  if (!root) return [];
  const controls = [...root.querySelectorAll(controlSelector)]
    .filter((element) => element.tabIndex >= 0 && isAvailable(element));
  return controls.filter((element) => {
    if (element.type !== 'radio' || !element.name) return true;
    const group = controls.filter((other) => other.type === 'radio'
      && other.name === element.name && other.form === element.form);
    return element === (group.find((other) => other.checked) || group[0]);
  }).sort((a, b) => (a.tabIndex || Infinity) - (b.tabIndex || Infinity));
}

// One stack owns both modal focus and Escape. Portalling each layer avoids
// making an ancestor of a nested dialog inert and escapes clipping/animation
// containing blocks. Owned popups mount in the same layer (see popup.js).
const modals = [];
const inertBefore = new Map();
let sequence = 0;
let observer;
let focusRecovery;
const modalSubscribers = new Set();
let currentModalElement = null;
export function nextDialogOrder() { return ++sequence; }
export function hasOpenDialog() { return modals.length > 0; }
const topModal = () => modals[modals.length - 1];

// Global feedback belongs to the active dialog's accessible subtree. Notify
// before making body siblings inert, including when a nested dialog closes.
export function subscribeModal(callback) {
  modalSubscribers.add(callback);
  callback(topModal()?.element || null);
  return () => modalSubscribers.delete(callback);
}

function setInert(element, value) {
  if (Boolean(element.inert) !== value) element.inert = value;
  if (element.hasAttribute('inert') !== value) element.toggleAttribute('inert', value);
}

function syncLayers() {
  const top = topModal();
  const active = top?.element || null;
  if (active !== currentModalElement) {
    currentModalElement = active;
    for (const callback of modalSubscribers) callback(active);
  }
  for (const [element, value] of inertBefore) {
    if (!top || element === top.layer || element.parentElement !== top.layer.ownerDocument.body) {
      setInert(element, value);
      inertBefore.delete(element);
    }
  }
  if (!top) return;
  for (const element of top.layer.ownerDocument.body.children) {
    if (element === top.layer || /^(SCRIPT|STYLE|LINK)$/.test(element.tagName)) continue;
    if (!inertBefore.has(element)) inertBefore.set(element, Boolean(element.inert || element.hasAttribute('inert')));
    setInert(element, true);
  }
  let level = 0;
  for (const modal of modals) {
    level = Math.max(level + 1, modal.zIndex);
    if (modal.layer.style.zIndex !== String(level)) modal.layer.style.zIndex = String(level);
    modal.element.setAttribute('aria-modal', String(modal === top));
  }
}

function focusInside(modal, initial = false) {
  const preferred = initial ? modal.initialFocus() : modal.lastFocus;
  const target = typeof preferred === 'string' ? modal.element.querySelector(preferred) : preferred;
  if (target && modal.layer.contains(target) && restoreFocus(target)) return;
  restoreFocus(tabbableControls(modal.element)[0] || modal.element);
}

function containFocus() {
  const top = topModal();
  if (!top) return;
  const active = top.element.ownerDocument.activeElement;
  if (top.layer.contains(active) && isAvailable(active)) top.lastFocus = active;
  else focusInside(top);
}

function recoverBlurredFocus() {
  // A pointer press on a non-focusable surface can focus body without a
  // focusin event. Native mouse focus can run a microtask checkpoint between
  // blur and focus, so check in the next task without stealing the new focus.
  clearTimeout(focusRecovery);
  focusRecovery = setTimeout(containFocus, 0);
}

function modalKeydown(event) {
  const top = topModal();
  if (!top || event.defaultPrevented) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    top.close();
  } else if (event.key === 'Tab') {
    const controls = tabbableControls(top.element);
    const next = focusCycleIndex(controls.indexOf(document.activeElement), controls.length, event.shiftKey);
    event.preventDefault();
    (controls[next] || top.element).focus();
  }
}

export function registerModal(layer, element, options) {
  const doc = layer.ownerDocument;
  const modal = { layer, element, lastFocus: null, ...options };
  layer.setAttribute('data-dialog-layer', '');
  doc.body.append(layer);
  modals.push(modal);
  modals.sort((a, b) => a.order - b.order);
  syncLayers();
  if (modals.length === 1) {
    doc.addEventListener('keydown', modalKeydown);
    doc.addEventListener('focusin', containFocus);
    doc.addEventListener('focusout', recoverBlurredFocus);
    observer = new doc.defaultView.MutationObserver(() => {
      syncLayers();
      containFocus();
    });
    observer.observe(doc.body, { subtree: true, childList: true, attributes: true,
      attributeFilter: ['disabled', 'hidden', 'inert', 'class', 'style', 'tabindex'] });
  }
  if (topModal() === modal) focusInside(modal, true);
  return () => {
    const wasTop = topModal() === modal;
    const index = modals.indexOf(modal);
    if (index < 0) return;
    modals.splice(index, 1);
    // Remove the portal even when Svelte is destroying an ancestor subtree.
    layer.remove();
    if (!modals.length) {
      clearTimeout(focusRecovery);
      observer?.disconnect();
      observer = null;
      doc.removeEventListener('keydown', modalKeydown);
      doc.removeEventListener('focusin', containFocus);
      doc.removeEventListener('focusout', recoverBlurredFocus);
    }
    syncLayers();
    if (!wasTop) return;
    const parent = topModal();
    const opener = modal.returnFocus?.() || modal.opener;
    if ((!parent || parent.layer.contains(opener)) && restoreFocus(opener)) return;
    if (parent) focusInside(parent);
    else restoreFocus(tabbableControls(doc.querySelector('main'))[0] || tabbableControls(doc.body)[0]);
  };
}
