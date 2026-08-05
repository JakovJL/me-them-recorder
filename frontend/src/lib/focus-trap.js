export function firstActionableIndex(controls) {
  const index = controls.findIndex((control) => !control?.disabled);
  return index < 0 ? 0 : index;
}

export function focusCycleIndex(currentIndex, count, backwards = false) {
  if (count <= 0) return -1;
  if (currentIndex < 0 || currentIndex >= count) return 0;
  const step = backwards ? -1 : 1;
  return (currentIndex + step + count) % count;
}

export function restoreFocus(element) {
  if (element && typeof element.focus === 'function') element.focus();
}
