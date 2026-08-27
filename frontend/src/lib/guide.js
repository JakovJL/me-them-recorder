// First-run guide step machine: pure, node-testable. The wizard cannot
// advance past a step until that step produced its one fact.
export const GUIDE_STEPS = ['scenario', 'mic', 'path'];

export function nextStep(step) {
  const index = GUIDE_STEPS.indexOf(step);
  return index >= 0 && index < GUIDE_STEPS.length - 1 ? GUIDE_STEPS[index + 1] : null;
}

export function canAdvance(step, { mode = '', micSeen = false, pathReady = false } = {}) {
  if (step === 'scenario') return mode === 'call' || mode === 'room';
  if (step === 'mic') return Boolean(micSeen);
  if (step === 'path') return Boolean(pathReady);
  return false;
}
