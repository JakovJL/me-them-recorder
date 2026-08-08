// Test helper: mount Svelte 5 components in jsdom under plain `node --test`.
//
// Node cannot import `.svelte` files, so we compile each component with
// `svelte/compiler` (client mode) and rewrite its imports:
//   - relative `./x.svelte` -> the mirrored compiled module (`.mjs`)
//   - relative `./x.js`     -> the real source file (absolute file URL)
//   - `lucide-svelte`       -> a stub module (icons are irrelevant to the
//                              behaviors under test; the real package ships
//                              extensionless internal imports that Node ESM
//                              cannot resolve)
// Bare imports (`svelte`, `svelte/internal/client`) resolve normally from
// `tests/.compiled/` up through `frontend/node_modules`.
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { compile } from 'svelte/compiler';
import { JSDOM } from 'jsdom';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SRC_ROOT = path.resolve(HERE, '../src');
const OUT_DIR = path.join(HERE, '.compiled');
const LUCIDE_STUB = path.join(OUT_DIR, '_lucide-stub-component.svelte.mjs');
const LUCIDE_WRAPPER = path.join(OUT_DIR, '_lucide-stub.mjs');
// `svelte` resolves to the server entry under Node (no `browser` condition),
// which lacks mount()/unmount(). Point compiled components at the client
// entry directly via its file URL (absolute URLs bypass the exports map).
const SVELTE_CLIENT = pathToFileURL(
  path.resolve(HERE, '../node_modules/svelte/src/index-client.js'),
).href;

const RELATIVE_IMPORT_RE = /(from\s*|import\s*)(['"])(\.[^'"]+)\2/g;
const BARE_SVELTE_RE = /(from\s*)(['"])svelte\2/g;
const LUCIDE_IMPORT_RE = /import\s*\{([^}]*)\}\s*from\s*['"]lucide-svelte['"]/g;
const LUCIDE_STUB_SOURCE = `
<script>
  export let size = 24;
</script>
<svg width={size} height={size} aria-hidden="true" />
`;

// Icon names imported from lucide-svelte by the components under test.
const lucideNames = new Set();

/** Set up a jsdom document and mirror its globals onto globalThis. */
export function setupJsdom() {
  const dom = new JSDOM('<!doctype html><html><head></head><body></body></html>', {
    url: 'http://localhost/',
    pretendToBeVisual: true,
  });
  const { window } = dom;
  const keys = [
    'window', 'document', 'navigator', 'history', 'location', 'localStorage',
    'HTMLElement', 'HTMLButtonElement', 'HTMLInputElement', 'HTMLSelectElement',
    'HTMLTextAreaElement', 'HTMLDialogElement',
    'Element', 'Node', 'SVGElement', 'CharacterData', 'Text', 'Comment',
    'Document', 'DocumentFragment', 'DocumentType', 'Range', 'ShadowRoot',
    'customElements', 'getSelection',
    'Event', 'CustomEvent', 'KeyboardEvent', 'MouseEvent', 'FocusEvent',
    'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame',
    'MutationObserver', 'matchMedia', 'CSSStyleSheet',
    // Svelte's event system probes HTMLMediaElement at module scope.
    ...Object.getOwnPropertyNames(window).filter((key) => /^HTML[A-Za-z]+Element$/.test(key)),
  ];
  for (const key of keys) {
    // Some Node globals (e.g. navigator) are getter-only; redefine instead of assigning.
    Object.defineProperty(globalThis, key, {
      value: window[key],
      writable: true,
      configurable: true,
    });
  }
  globalThis.self = window;
  return dom;
}

// Compiled modules get a .mjs suffix so Node accepts the extension.
const outPathFor = (relPath) => path.join(OUT_DIR, relPath) + '.mjs';

function compileSource(source, filename, outPath) {
  const { js } = compile(source, { generate: 'client', filename });
  const abs = path.resolve(SRC_ROOT, filename);
  let code = js.code;
  code = code.replace(BARE_SVELTE_RE, (match, prefix, quote) => `${prefix}${quote}${SVELTE_CLIENT}${quote}`);
  code = code.replace(LUCIDE_IMPORT_RE, (match, names) => {
    for (const part of names.split(',')) {
      const name = part.trim().split(/\s+as\s+/)[0].trim();
      if (name) lucideNames.add(name);
    }
    return `import {${names}} from ${JSON.stringify(pathToFileURL(LUCIDE_WRAPPER).href)};`;
  });
  code = code.replace(RELATIVE_IMPORT_RE, (match, prefix, quote, spec) => {
    const resolved = path.resolve(path.dirname(abs), spec);
    const target = resolved.endsWith('.svelte')
      ? outPathFor(path.relative(SRC_ROOT, resolved))
      : resolved;
    return `${prefix}${quote}${pathToFileURL(target).href}${quote}`;
  });
  mkdirSync(path.dirname(outPath), { recursive: true });
  writeFileSync(outPath, code, 'utf8');
  return outPath;
}

function compileToFile(relPath) {
  const abs = path.resolve(SRC_ROOT, relPath);
  return compileSource(readFileSync(abs, 'utf8'), relPath, outPathFor(relPath));
}

function writeLucideStub() {
  // The icon components themselves: one compiled svg component, re-exported
  // under every name the components import. Icons carry no behavior we test.
  compileSource(LUCIDE_STUB_SOURCE, '_lucide-stub-component.svelte', LUCIDE_STUB);
  const exports = [...lucideNames]
    .map((name) => `export { Stub as ${name} };`)
    .join('\n');
  writeFileSync(
    LUCIDE_WRAPPER,
    `import Stub from ${JSON.stringify(pathToFileURL(LUCIDE_STUB).href)};\n${exports}\n`,
    'utf8',
  );
}

/**
 * Compile the given components (relative to src/) and import them.
 * All files are written before any import runs so that `.svelte` imports
 * between components resolve regardless of load order.
 * Returns { [basename]: component } — e.g. `Dialog`, `EmptyState`.
 */
export async function loadComponents(relPaths) {
  // Clear stale compiled modules: the lucide stub only re-exports the names
  // used by the current run, and leftover modules from earlier runs would
  // reference exports that no longer exist.
  rmSync(OUT_DIR, { recursive: true, force: true });
  const outputs = relPaths.map((rel) => [rel, compileToFile(rel)]);
  if (lucideNames.size) writeLucideStub();
  const result = {};
  for (const [rel, outPath] of outputs) {
    const mod = await import(pathToFileURL(outPath).href);
    result[path.basename(rel, '.svelte')] = mod.default;
  }
  return result;
}
