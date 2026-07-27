export function setupPywebviewMock(overrides = {}) {
  const api = { ...overrides };
  globalThis.window = { pywebview: { api } };
  return api;
}
