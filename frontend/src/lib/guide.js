// First-run guide step machine: pure, node-testable. The wizard cannot
// advance past a step until that step produced its one fact. Scenario choice
// left onboarding in v2: mode stays whatever settings saved (call by default),
// Room is picked in the sidebar like any other time. The final personalize
// step carries only optional appearance/saving choices with defaults, so it
// never gates.
export const GUIDE_STEPS = ['mic', 'path', 'personalize'];

export function nextStep(step) {
  const index = GUIDE_STEPS.indexOf(step);
  return index >= 0 && index < GUIDE_STEPS.length - 1 ? GUIDE_STEPS[index + 1] : null;
}

export function canAdvance(step, { micSeen = false, pathReady = false } = {}) {
  if (step === 'mic') return Boolean(micSeen);
  if (step === 'path') return Boolean(pathReady);
  if (step === 'personalize') return true;
  return false;
}

export function guideLocalCardKind(hasNvidia) {
  // GPU machines keep the Whisper path; everyone else gets the light
  // Nemotron card that works on the processor.
  return hasNvidia ? 'whisper' : 'nemotron';
}

export function guideNemotronQuant(current, models) {
  // A guide re-run must not yank a user who already downloaded a different
  // verified quant back to the Q4 fresh-install default: keep the current
  // selection only when the live-streaming snapshot shows it downloaded,
  // otherwise fall back to Q4.
  const downloaded = (models || []).some(
    (model) => model && model.downloaded && model.id === current,
  );
  return downloaded ? current : 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M';
}
