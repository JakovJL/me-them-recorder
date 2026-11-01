// Knowledge snapshots are Start reports, separate from per-press failures.
export const KNOWLEDGE_LIMITS = { index: 32000, file: 15000, entries: 200, files: 3 };

export function emptyKnowledge() {
  return { enabled: false, status: 'disabled', summary: { ok: 0, problems: 0 }, problems: [] };
}

export function normalizeKnowledge(value) {
  if (!value || typeof value !== 'object') return emptyKnowledge();
  const summary = Object.fromEntries(Object.entries(value.summary || {})
    .filter(([, count]) => Number.isFinite(count) && count >= 0)
    .map(([key, count]) => [key, Math.floor(count)]));
  return {
    enabled: value.enabled === true,
    status: typeof value.status === 'string' ? value.status : 'disabled',
    summary: { ok: 0, problems: 0, ...summary },
    problems: Array.isArray(value.problems)
      ? value.problems.filter((problem) => problem && typeof problem === 'object').map((problem) => ({ ...problem }))
      : [],
  };
}

export function knowledgeWarningCount(value) {
  const knowledge = normalizeKnowledge(value);
  if (!knowledge.enabled || ['disabled', 'unchecked', 'checking'].includes(knowledge.status)) return 0;
  return knowledge.status === 'ok' ? knowledge.summary.problems : Math.max(1, knowledge.summary.problems);
}

const STATUSES = new Set([
  'ok', 'disabled', 'unchecked', 'checking', 'no_entries', 'missing_dir', 'missing_index',
  'index_not_utf8', 'index_too_large', 'error', 'missing', 'outside', 'unsupported',
  'too_large', 'not_utf8', 'empty', 'duplicate', 'legacy_format', 'over_limit', 'unreadable',
]);

export function knowledgeStatusKey(status) {
  return `knowledge.status.${STATUSES.has(status) ? status : 'unknown'}`;
}
