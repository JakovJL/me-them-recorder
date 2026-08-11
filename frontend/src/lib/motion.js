// Reduced-motion signal: the single definition of when decorative motion is
// disabled. The app "Animations" preference (Settings → Appearance, on by
// default) OR the OS prefers-reduced-motion preference — either one wins.
export function motionReduced(animationsEnabled, prefersReducedMotion) {
  return animationsEnabled === false || prefersReducedMotion === true;
}
