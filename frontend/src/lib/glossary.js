export const MAX_TERMS = 250;
export const MAX_TERM_CHARS = 80;
export const MAX_VARIANTS = 8;
export const MAX_PROMPT_CHARS = 1024;
// Mirrors templates.MAX_TEMPLATE_NAME_CHARS: the backend's clean_template_name
// cap shared by the hub's name fields.
export const MAX_TEMPLATE_NAME_CHARS = 64;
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

// True when the entry carries the explicit "exclude from prompt" flag.
// Mirrors transcribe/glossary.normalize_entries: only an exact ``false``
// excludes — absent, true, or unknown values stay in the prompt.
export function entryExcluded(entry) {
  return entry !== null && typeof entry === 'object' && entry.prompt === false;
}

export function normalizeTemplateEntries(values) {
  if (!Array.isArray(values)) return [];
  const seen = new Set();
  const out = [];
  for (const raw of values) {
    const excluded = entryExcluded(raw);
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
    // backend's serialization rule so the stored shape stays compact). An
    // excluded entry always stays an object carrying ``prompt: false`` —
    // a plain string has nowhere to keep the flag.
    if (excluded) {
      const item = { term: value, prompt: false };
      if (variants.length) item.variants = variants;
      out.push(item);
    } else {
      out.push(variants.length ? { term: value, variants } : value);
    }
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
    // Excluded entries spend no prompt budget — mirrors
    // transcribe/glossary.entries_to_terms skipping ``prompt: false``.
    if (entryExcluded(raw)) continue;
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

// Mirrors transcribe/glossary.prompt_budget for an arbitrary entry list:
// flatten (main list first, then ``extra``), cap at MAX_TERMS, then append
// terms while the ``Familiar terms: …, .`` candidate stays within the
// character budget. ``terms`` is deliberately uncapped so the UI can warn
// honestly past the limit; ``included``/``excluded``/``boundaries`` expose
// exactly which terms reach the model and where the cut line falls.
export function glossaryBudget(values, extra = [], maxChars = MAX_PROMPT_CHARS) {
  const terms = flattenAllTerms([
    ...(Array.isArray(values) ? values : []),
    ...(Array.isArray(extra) ? extra : []),
  ]);
  const parts = [];
  for (const term of terms.slice(0, MAX_TERMS)) {
    const candidate = PROMPT_PREFIX + [...parts, term].join(', ') + '.';
    if (candidate.length > maxChars) break;
    parts.push(term);
  }
  const prompt = parts.length ? PROMPT_PREFIX + parts.join(', ') + '.' : '';
  const overflow = terms.slice(parts.length);
  return {
    terms: terms.length,
    promptChars: prompt.length,
    truncated: overflow.length > 0,
    included: parts,
    excluded: overflow,
    prompt,
    boundaries: [
      ...parts.map((term) => [term, true]),
      ...overflow.map((term) => [term, false]),
    ],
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
  // Editing an excluded entry keeps it excluded — the flag rides term/variant
  // edits the same way the backend's normalize/serialize round-trip keeps it.
  if (entryExcluded(current)) {
    next[index] = variants.length
      ? { term, variants, prompt: false }
      : { term, prompt: false };
  } else {
    next[index] = variants.length ? { term, variants } : term;
  }
  // Re-normalizing applies the same cleanup as the backend; an emptied term
  // is dropped here, which is the editor's delete-by-clearing behavior.
  return normalizeTemplateEntries(next);
}

// Append comma-split alternative spellings to one entry. The merged list is
// built through the same cleaning as ``normalizeTemplateEntries`` (whitespace
// collapse, 80-char cap, casefold dedupe against the term and earlier
// variants), but an addition that would push the entry past MAX_VARIANTS is
// REFUSED WHOLE — ``{ok: false, error: 'variant-overflow', remaining}`` —
// because re-normalizing would otherwise slice the excess away silently.
// Duplicates only never count as an overflow: they add nothing. On success
// the entry is replaced in place and ``added`` reports how many distinct
// spellings actually landed.
export function appendGlossaryVariants(entries, index, parts) {
  const normalized = normalizeTemplateEntries(entries);
  if (!Number.isInteger(index) || index < 0 || index >= normalized.length) {
    return { ok: false, error: 'invalid-index' };
  }
  const current = normalized[index];
  const key = entryTerm(current).toLowerCase();
  const seen = new Set([key]);
  const clean = (raw) => {
    if (typeof raw !== 'string') return '';
    let value = raw.replace(/\s+/g, ' ').trim();
    if (!value) return '';
    if (value.length > MAX_TERM_CHARS) value = value.slice(0, MAX_TERM_CHARS).trim();
    return value;
  };
  for (const variant of entryVariants(current)) {
    const value = clean(variant);
    if (value) seen.add(value.toLowerCase());
  }
  const additions = [];
  for (const raw of Array.isArray(parts) ? parts : []) {
    const value = clean(raw);
    if (!value) continue;
    const vkey = value.toLowerCase();
    if (vkey === key || seen.has(vkey)) continue;
    seen.add(vkey);
    additions.push(value);
  }
  const remaining = Math.max(0, MAX_VARIANTS - entryVariants(current).length);
  if (additions.length > remaining) {
    return { ok: false, error: 'variant-overflow', remaining };
  }
  if (!additions.length) {
    return { ok: true, entries: normalized, added: 0 };
  }
  return {
    ok: true,
    entries: setGlossaryEntry(normalized, index, {
      variants: [...entryVariants(current), ...additions],
    }),
    added: additions.length,
  };
}

// Rename the canonical term of one entry. A rename that lands on an existing
// canonical term (case-insensitive) MERGES the two entries instead of letting
// normalization drop either side: the edited row keeps its position and takes
// the target spelling, both variant lists combine (casefold-deduped), the
// previous canonical spelling survives as a variant when it is genuinely a
// different spelling, and the prompt exclusion is retained conservatively —
// an exclusion on either side keeps the merged entry out of the prompt.
// A merge whose combined distinct variants would exceed MAX_VARIANTS is
// REFUSED — ``{ok: false, error: 'variant-overflow'}`` — leaving both entries
// untouched, because normalization would otherwise silently slice the excess.
// Returns ``{ok: true, term, entries}``; ``term`` is '' when clearing the
// field deleted the row (the editor's clear-to-remove), otherwise the stored
// canonical spelling.
export function renameGlossaryEntry(entries, index, rawTerm) {
  const normalized = normalizeTemplateEntries(entries);
  if (!Number.isInteger(index) || index < 0 || index >= normalized.length) {
    return { ok: false, error: 'invalid-index' };
  }
  const current = normalized[index];
  let term = typeof rawTerm === 'string' ? rawTerm.replace(/\s+/g, ' ').trim() : '';
  if (term.length > MAX_TERM_CHARS) term = term.slice(0, MAX_TERM_CHARS).trim();
  if (!term) {
    return { ok: true, term: '', entries: setGlossaryEntry(normalized, index, { term }) };
  }
  const key = term.toLowerCase();
  const otherIndex = normalized.findIndex(
    (entry, i) => i !== index && entryTerm(entry).toLowerCase() === key,
  );
  if (otherIndex < 0) {
    const next = setGlossaryEntry(normalized, index, { term });
    return { ok: true, term: entryTerm(next[index]) || term, entries: next };
  }
  const other = normalized[otherIndex];
  const variants = [];
  const seen = new Set([key]);
  const push = (candidate) => {
    if (typeof candidate !== 'string') return;
    let value = candidate.replace(/\s+/g, ' ').trim();
    if (!value) return;
    if (value.length > MAX_TERM_CHARS) value = value.slice(0, MAX_TERM_CHARS).trim();
    if (!value) return;
    const vkey = value.toLowerCase();
    if (vkey === key || seen.has(vkey)) return;
    seen.add(vkey);
    variants.push(value);
  };
  entryVariants(current).forEach(push);
  const oldTerm = entryTerm(current);
  if (oldTerm.toLowerCase() !== key) push(oldTerm);
  entryVariants(other).forEach(push);
  if (variants.length > MAX_VARIANTS) {
    return { ok: false, error: 'variant-overflow' };
  }
  const excluded = entryExcluded(current) || entryExcluded(other);
  const merged = excluded
    ? (variants.length ? { term, variants, prompt: false } : { term, prompt: false })
    : (variants.length ? { term, variants } : term);
  const next = normalized.slice();
  next[index] = merged;
  next.splice(otherIndex, 1);
  return { ok: true, term, entries: next };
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

// Position is the priority signal inside the prompt (earlier terms get their
// budget first), so reordering is the primary overflow management action.
export function moveGlossaryEntry(entries, from, to) {
  const normalized = normalizeTemplateEntries(entries);
  if (
    !Number.isInteger(from)
    || !Number.isInteger(to)
    || from < 0
    || from >= normalized.length
    || to < 0
    || to >= normalized.length
    || from === to
  ) {
    return normalized;
  }
  const next = normalized.slice();
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}

// True when every flattened term of the entry falls outside the prompt
// budget (``includedTerms``: Set of lowercased terms that made it into the
// prompt, from glossaryBudget(...).included). Rows beyond the cut line
// render dimmed with a crossed eye — their spellings still rewrite through
// the deterministic post pass, but the model never sees them. A null/empty
// set means "no budget info" and marks nothing.
export function entryOutOfBudget(entry, includedTerms) {
  if (!includedTerms || includedTerms.size === 0) return false;
  const terms = [entryTerm(entry), ...entryVariants(entry)].map(
    (term) => String(term).toLowerCase(),
  );
  if (!terms.length) return false;
  return terms.every((term) => !includedTerms.has(term));
}

// Flip an entry's "exclude from prompt" flag: excluded entries spend no
// prompt budget, but the deterministic post pass still rewrites their
// spellings. Re-enabling restores the compact included shape (plain string
// when there are no variants), mirroring the backend serialization.
export function toggleGlossaryPrompt(entries, index) {
  const normalized = normalizeTemplateEntries(entries);
  if (!Number.isInteger(index) || index < 0 || index >= normalized.length) {
    return normalized;
  }
  const current = normalized[index];
  const next = normalized.slice();
  const variants = entryVariants(current);
  if (entryExcluded(current)) {
    next[index] = variants.length ? { term: entryTerm(current), variants } : entryTerm(current);
  } else {
    const item = { term: entryTerm(current), prompt: false };
    if (variants.length) item.variants = variants;
    next[index] = item;
  }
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
        || (a.prompt === false) !== (b.prompt === false)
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
