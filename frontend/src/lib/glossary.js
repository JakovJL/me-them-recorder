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

// --- editor operations ------------------------------------------------------
// Pure list transforms behind the shared GlossaryEditor; each returns a
// normalized entry list in the same mixed string/object shape the backend
// stores, so callers never hand-build the wire format.

export function filterGlossaryEntries(entries, query) {
  const normalized = normalizeTemplateEntries(entries);
  const needle = String(query || '').trim().toLowerCase();
  if (!needle) return normalized;
  return normalized.filter((entry) => {
    if (entryTerm(entry).toLowerCase().includes(needle)) return true;
    return entryVariants(entry).some((variant) => variant.toLowerCase().includes(needle));
  });
}

export function addGlossaryEntry(entries, term) {
  const base = Array.isArray(entries) ? entries : [];
  return normalizeTemplateEntries([...base, term]);
}

export function setGlossaryEntry(entries, index, patch = {}) {
  const normalized = normalizeTemplateEntries(entries);
  if (!Number.isInteger(index) || index < 0 || index >= normalized.length) {
    return normalized;
  }
  const current = normalized[index];
  const term = typeof patch.term === 'string' ? patch.term : entryTerm(current);
  const variants = Array.isArray(patch.variants) ? patch.variants : entryVariants(current);
  const next = normalized.slice();
  next[index] = variants.length ? { term, variants } : term;
  // Re-normalizing applies the same cleanup as the backend; an emptied term
  // is dropped here, which is the editor's delete-by-clearing behavior.
  return normalizeTemplateEntries(next);
}

export function removeGlossaryEntry(entries, index) {
  const normalized = normalizeTemplateEntries(entries);
  if (!Number.isInteger(index) || index < 0 || index >= normalized.length) {
    return normalized;
  }
  const next = normalized.slice();
  next.splice(index, 1);
  return next;
}

// The glossary auto-apply card is a review surface for the deterministic
// post pass: it belongs to the meeting it was applied to, disappears when
// that meeting is replaced (a new stem) or when a pass is running again
// (the card would describe stale text), and never appears for a no-op
// (the backend simply emits nothing when nothing changed).
export function glossaryAutoApplyVisible(card, ctx) {
  if (!card || !ctx) return false;
  if (!card.applied || card.applied <= 0) return false;
  if (ctx.running) return false;
  if (!ctx.stem || card.stem !== ctx.stem) return false;
  return true;
}

// The AI draft lives in local dialog state and never auto-saves. "Dirty"
// means the draft's entries differ from the last saved snapshot — an entry
// list that was never saved is always dirty, because leaving the dialog
// would silently discard user-visible content. Comparison runs on the
// serialized on-disk form (variant-free entries collapse to strings), so an
// unsaved-but-equal representation never reads as a modification.
export function draftIsDirty(draft) {
  if (!draft) return false;
  const current = normalizeTemplateEntries(draft.entries || []).map((entry) =>
    typeof entry === 'string' ? entry : entry);
  if (draft.saved === null || draft.saved === undefined) return current.length > 0;
  const saved = normalizeTemplateEntries(draft.saved || []);
  if (current.length !== saved.length) return true;
  return current.some((entry, index) => {
    const other = saved[index];
    if (typeof entry !== typeof other) {
      // ``митап`` and {term: 'митап', variants: []} are the same entry once
      // saved; compare by canonical term plus variants content.
      const a = typeof entry === 'string' ? { term: entry, variants: [] } : entry;
      const b = typeof other === 'string' ? { term: other, variants: [] } : other;
      return a.term !== b.term
        || JSON.stringify(a.variants || []) !== JSON.stringify(b.variants || []);
    }
    return JSON.stringify(entry) !== JSON.stringify(other);
  });
}

// Stage machine for the hub's draft pane: which confirmations apply.
// ``empty`` — nothing generated yet; ``dirty`` — unsaved edits present
// (regenerating or leaving needs a confirm); ``clean`` — nothing to lose.
export function draftStage(draft) {
  if (!draft) return 'empty';
  return draftIsDirty(draft) ? 'dirty' : 'clean';
}
