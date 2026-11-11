// Textareas as tall as their text, so the pane around them is the only
// scroller. CSS `field-sizing: content` does this natively; the action below
// is the fallback for an engine without it.

export function nativeAutosize() {
  return typeof CSS !== 'undefined' && typeof CSS.supports === 'function'
    && CSS.supports('field-sizing', 'content');
}

function scrollParent(node) {
  for (let parent = node.parentElement; parent; parent = parent.parentElement) {
    const overflow = getComputedStyle(parent).overflowY;
    if (overflow === 'auto' || overflow === 'scroll') return parent;
  }
  return null;
}

// False while the field is not laid out (a hidden pane): nothing to measure.
export function fitHeight(node) {
  if (!node.clientWidth) return false;
  // Measuring needs the field collapsed first, which may clamp the scroll
  // position of the pane; put it back so typing never moves the page.
  const scroller = scrollParent(node);
  const top = scroller ? scroller.scrollTop : 0;
  node.style.height = 'auto';
  node.style.height = `${node.scrollHeight + node.offsetHeight - node.clientHeight}px`;
  if (scroller) scroller.scrollTop = top;
  return true;
}

// use:autosize={text} — pass the bound text so an outside change refits.
export function autosize(node, _text) {
  if (nativeAutosize()) return {};
  let width = 0;
  const fit = () => {
    if (fitHeight(node)) width = node.clientWidth;
  };
  // A width change rewraps the text: the pane was shown or the window resized.
  const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => {
    if (node.clientWidth !== width) fit();
  });
  observer?.observe(node);
  node.addEventListener('input', fit);
  fit();
  return {
    update() { Promise.resolve().then(fit); },
    destroy() {
      observer?.disconnect();
      node.removeEventListener('input', fit);
    },
  };
}
