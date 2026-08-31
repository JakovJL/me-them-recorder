// First-run guide step machine: pure, node-testable. The wizard cannot
// advance past a step until that step produced its one fact. Scenario choice
// left onboarding in v2: mode stays whatever settings saved (call by default),
// Room is picked in the sidebar like any other time.
export const GUIDE_STEPS = ['mic', 'path'];

export function nextStep(step) {
  const index = GUIDE_STEPS.indexOf(step);
  return index >= 0 && index < GUIDE_STEPS.length - 1 ? GUIDE_STEPS[index + 1] : null;
}

export function canAdvance(step, { micSeen = false, pathReady = false } = {}) {
  if (step === 'mic') return Boolean(micSeen);
  if (step === 'path') return Boolean(pathReady);
  return false;
}
