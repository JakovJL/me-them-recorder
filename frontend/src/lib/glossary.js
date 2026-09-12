export const MAX_TERMS = 250;
export const MAX_TERM_CHARS = 80;
export const MAX_VARIANTS = 8;
export const MAX_PROMPT_CHARS = 1024;
const PROMPT_PREFIX = 'Familiar terms: ';

export function normalizeGlossary(values) {
  if (!Array.isArray(values)) return [];
  const seen = new Set();
  const out = [];
  for (const raw of values) {
    if (typeof raw !== 'string') continue;
    let value = raw.replace(/\s+/g, ' ').trim();
    if (!value) continue;
    if (value.length > MAX_TERM_CHARS) value = value.slice(0, MAX_TERM_CHARS).trim();
    if (!value) continue;
    const key = value.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(value);
    if (out.length >= MAX_TERMS) break;
  }
  return out;
}

// --- glossary templates -----------------------------------------------------
// A template entry is either a plain string (legacy) or { term, variants }.
// These helpers mirror transcribe/glossary.py so the UI and the backend agree
// on normalization, bounds, and the serialized on-disk shape.

export function entryTerm(entry) {
  return typeof entry === 'string' ? entry : (entry && typeof entry === 'object' ? entry.term : '');
}

export function entryVariants(entry) {
  return entry && typeof entry === 'object' && Array.isArray(entry.variants) ? entry.variants : [];
}

export function normalizeTemplateEntries(values) {
  if (!Array.isArray(values)) return [];
  const seen = new Set();
  const out = [];
  for (const raw of values) {
    const term = entryTerm(raw);
    if (typeof term !== 'string') continue;
    let value = term.replace(/\s+/g, ' ').trim();
    if (!value) continue;
    if (value.length > MAX_TERM_CHARS) value = value.slice(0, MAX_TERM_CHARS).trim();
    if (!value) continue;
    const key = value.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    const variants = [];
    const seenVariants = new Set();
    for (const rawVariant of entryVariants(raw)) {
      if (typeof rawVariant !== 'string') continue;
      let variant = rawVariant.replace(/\s+/g, ' ').trim();
      if (!variant) continue;
      if (variant.length > MAX_TERM_CHARS) variant = variant.slice(0, MAX_TERM_CHARS).trim();
      const vkey = variant.toLowerCase();
      if (vkey === key || seenVariants.has(vkey)) continue;
      seenVariants.add(vkey);
      variants.push(variant);
      if (variants.length >= MAX_VARIANTS) break;
    }
    // Collapse to a plain string when there are no variants (mirrors the
    // backend's serialization rule so the stored shape stays compact).
    out.push(variants.length ? { term: value, variants } : value);
    if (out.length >= MAX_TERMS) break;
  }
  return out;
}

// Canonical terms only (one chip per entry) — the editable surface of the
// template manager; variants ride along in the entry structure.
export function templateCanonicalTerms(entries) {
  const out = [];
  for (const entry of Array.isArray(entries) ? entries : []) {
    const term = entryTerm(entry);
    if (typeof term === 'string' && term.trim()) out.push(term);
  }
  return out;
}

// Canonical + variants, deduped by casefold, capped at MAX_TERMS — mirrors
// transcribe/glossary.entries_to_terms (what ``apply_glossary_template``
// flattens into the per-meeting chips).
export function flattenTemplateEntries(entries) {
  return flattenAllTerms(entries).slice(0, MAX_TERMS);
}

// Uncapped flat list used by the prompt-budget counter: mirrors the flatten
// half of transcribe/glossary.py without its MAX_TERMS cutoff, so an
// over-limit stored list reports its real size instead of a capped 250.
export function flattenAllTerms(values) {
  if (!Array.isArray(values)) return [];
  const seen = new Set();
  const out = [];
  for (const raw of values) {
    // MAX_VARIANTS mirrors transcribe/glossary.normalize_entries: beyond it
    // the backend never feeds a variant to the prompt, so the counter must
    // not count it either.
    const variants = entryVariants(raw).slice(0, MAX_VARIANTS);
    for (const candidate of [entryTerm(raw), ...variants]) {
      if (typeof candidate !== 'string') continue;
      let value = candidate.replace(/\s+/g, ' ').trim();
      if (!value) continue;
      if (value.length > MAX_TERM_CHARS) value = value.slice(0, MAX_TERM_CHARS).trim();
      if (!value) continue;
      const key = value.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(value);
    }
  }
  return out;
}

// Simulates transcribe/glossary.build_glossary_prompt for an arbitrary entry
// list: flatten, cap at MAX_TERMS, then append terms while the
// ``Familiar terms: …, .`` candidate stays within MAX_PROMPT_CHARS. ``terms``
// is deliberately uncapped so the UI can warn honestly past the limit.
export function glossaryPromptStats(values) {
  const terms = flattenAllTerms(values);
  const parts = [];
  for (const term of terms.slice(0, MAX_TERMS)) {
    const candidate = PROMPT_PREFIX + [...parts, term].join(', ') + '.';
    if (candidate.length > MAX_PROMPT_CHARS) break;
    parts.push(term);
  }
  const prompt = parts.length ? PROMPT_PREFIX + parts.join(', ') + '.' : '';
  return {
    terms: terms.length,
    promptChars: prompt.length,
    truncated: parts.length < terms.length,
  };
}

// Rebuild template entries after the user edited the canonical chip list:
// untouched entries keep their variants, removed terms (and their variants)
// are dropped, and new terms become plain entries. Mirrors the backend's
// expectation that saved terms are a mixed list of strings/objects.
export function mergeTemplateTerms(prevEntries, nextCanonical) {
  const prev = normalizeTemplateEntries(prevEntries || []);
  const next = normalizeGlossary(nextCanonical);
  const lower = (value) => String(value).toLowerCase();
  const nextKeys = new Set(next.map(lower));
  const kept = prev.filter((entry) => nextKeys.has(lower(entryTerm(entry))));
  const keptKeys = new Set(kept.map((entry) => lower(entryTerm(entry))));
  const added = next.filter((term) => !keptKeys.has(lower(term)));
  return [...kept, ...added];
}
