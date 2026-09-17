// Undeclared-reference guard: parse every component's instance `<script>`
// and check that every identifier it references is declared somewhere in the
// file. Catches the "Vite never complains, the component throws at mount"
// failure class — the settings dialog once died on a lost `recommendedQuant`
// declaration that no build step or existing test could see, because esbuild
// does not resolve identifiers and the node tests do not mount these
// components.
//
// The check is deliberately conservative: a reference is legal if ANY scope
// of the file declares the name (Svelte closes over instance declarations),
// so only names that appear nowhere at all are flagged. Binding positions
// understood: imports, let/const/var (destructured included), function and
// arrow parameters, catch parameters, class methods, `export let` props,
// and Svelte's `$:` reactive assignment targets. Markup-side: `on:x={(e) =>}`
// callback params, `{#each ... as item}` and `as { a, b }` destructuring,
// `{#await ... then v}` / `{:catch v}`, `{#snippet name(a, b)}`.
import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, globSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import * as acorn from 'acorn';

const __dirname = dirname(fileURLToPath(import.meta.url));
const COMPONENT_DIR = join(__dirname, '..', 'src', 'components');
const files = globSync(join(COMPONENT_DIR, '*.svelte'));

const GLOBALS = new Set([
  'window', 'document', 'navigator', 'location', 'history', 'localStorage',
  'sessionStorage', 'getComputedStyle', 'matchMedia', 'requestAnimationFrame',
  'cancelAnimationFrame', 'MutationObserver', 'ResizeObserver',
  'IntersectionObserver', 'customElements', 'getSelection', 'HTMLElement',
  'HTMLInputElement', 'HTMLTextAreaElement', 'HTMLSelectElement',
  'HTMLButtonElement', 'Element', 'Node', 'Event', 'CustomEvent',
  'KeyboardEvent', 'MouseEvent', 'FocusEvent', 'InputEvent', 'ClipboardEvent',
  'DragEvent', 'SVGElement', 'Range', 'performance', 'queueMicrotask',
  'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'fetch',
  'console', 'JSON', 'Math', 'Object', 'Array', 'String', 'Number', 'Boolean',
  'Date', 'Promise', 'Map', 'Set', 'WeakMap', 'WeakSet', 'Symbol', 'Error',
  'TypeError', 'RangeError', 'RegExp', 'Intl', 'URL', 'URLSearchParams',
  'structuredClone', 'parseInt', 'parseFloat', 'isNaN', 'isFinite',
  'encodeURIComponent', 'decodeURIComponent', 'Infinity', 'NaN', 'undefined',
  'globalThis', 'self', 'Blob', 'FileReader', 'File', 'Audio', 'Image',
  // Svelte store auto-subscription label: `$: x = ...` parses as a labeled
  // statement with label `$`; `$$props`/`$$restProps` and `$name` reads are
  // skipped by their `$` prefix.
  '$', '$$props', '$$restProps', '$$slots', '$$invalidate',
]);

function walkTree(node, visit, parent = null) {
  if (!node || typeof node.type !== 'string') return;
  visit(node, parent);
  for (const key of Object.keys(node)) {
    if (key === 'type' || key === 'start' || key === 'end') continue;
    const value = node[key];
    if (Array.isArray(value)) {
      for (const item of value) {
        if (item && typeof item === 'object' && typeof item.type === 'string') {
          walkTree(item, visit, node);
        }
      }
    } else if (value && typeof value === 'object' && typeof value.type === 'string') {
      walkTree(value, visit, node);
    }
  }
}

/** Names bound by a binding pattern (identifier / object / array / rest). */
function patternNames(pattern, into) {
  walkTree(pattern, (node, parent) => {
    if (node.type !== 'Identifier') return;
    if (parent?.type === 'MemberExpression' && parent.property === node && !parent.computed) return;
    if (parent?.type === 'Property' && parent.key === node && !parent.computed && parent.value !== node) return;
    if (parent?.type === 'VariableDeclarator' && parent.id === node) return;
    into.add(node.name);
  });
}

/** All declarations in a parsed script AST, any scope (conservative). */
function declaredFromAst(ast) {
  const declared = new Set();
  walkTree(ast, (node) => {
    switch (node.type) {
      case 'ImportDeclaration':
        for (const spec of node.specifiers) declared.add(spec.local.name);
        break;
      case 'FunctionDeclaration':
      case 'ClassDeclaration':
        if (node.id) declared.add(node.id.name);
        if (node.params) for (const param of node.params) patternNames(param, declared);
        if (node.typeParameters) break;
        break;
      case 'FunctionExpression':
      case 'ArrowFunctionExpression':
        if (node.params) for (const param of node.params) patternNames(param, declared);
        break;
      case 'VariableDeclarator':
        patternNames(node.id, declared);
        break;
      case 'CatchClause':
        if (node.param) patternNames(node.param, declared);
        break;
      case 'MethodDefinition':
      case 'PropertyDefinition':
        if (node.key?.type === 'Identifier' && node.computed === false) {
          // method names are not references; harmless either way
        }
        break;
      default:
        break;
    }
  });
  // `$: name = ...` and `$: { a = b; }` bind reactively; the label `$` is a
  // LabeledStatement whose body's assignment targets become declarations.
  walkTree(ast, (node) => {
    if (node.type !== 'LabeledStatement' || node.label.name !== '$') return;
    const body = node.body;
    const expr = body?.type === 'ExpressionStatement' ? body.expression : null;
    if (expr?.type === 'AssignmentExpression') {
      patternNames(expr.left, declared);
    } else if (body?.type === 'BlockStatement') {
      for (const stmt of body.body) {
        if (stmt.type === 'ExpressionStatement' && stmt.expression.type === 'AssignmentExpression') {
          patternNames(stmt.expression.left, declared);
        } else if (stmt.type === 'VariableDeclaration') {
          for (const d of stmt.declarations) patternNames(d.id, declared);
        }
      }
    }
    // `$: if (cond) x = ...` / `$: fn(...)` declare nothing; the referenced
    // names must exist elsewhere.
  });
  return declared;
}

function parseScript(code) {
  return acorn.parse(code, { ecmaVersion: 'latest', sourceType: 'module' });
}

function scriptUndeclared(scriptCode, extraDeclared) {
  const ast = parseScript(scriptCode);
  const declared = new Set([...declaredFromAst(ast), ...(extraDeclared || [])]);
  const referenced = new Set();
  const isWriteTarget = (node, parent) => {
    if (!parent) return false;
    if (parent.type === 'AssignmentExpression' && parent.left === node) return true;
    if (parent.type === 'UpdateExpression' && parent.argument === node) return true;
    if (parent.type === 'UnaryExpression' && parent.operator === 'delete') return true;
    // for (x of y) / for (x in y) bind x
    if ((parent.type === 'ForOfStatement' || parent.type === 'ForInStatement') && parent.left === node) return true;
    return false;
  };
  walkTree(ast, (node, parent) => {
    if (node.type !== 'Identifier') return;
    if (node.name.startsWith('$')) return; // $store, $$props, $: label
    if (parent?.type === 'MemberExpression' && parent.property === node && !parent.computed) return;
    if (parent?.type === 'Property' && parent.key === node && !parent.computed) return;
    if (parent?.type === 'Property' && parent.value === node && parent.shorthand) return void 0; // read; check it
    if (isWriteTarget(node, parent)) return;
    // binding positions (also walked as children): skip declaration heads
    if (parent?.type === 'VariableDeclarator' && parent.id === node) return;
    if ((parent?.type === 'FunctionDeclaration' || parent?.type === 'ClassDeclaration') && parent.id === node) return;
    if ((parent?.type === 'FunctionDeclaration' || parent?.type === 'FunctionExpression' || parent?.type === 'ArrowFunctionExpression') && parent.params?.includes(node)) return;
    if (parent?.type === 'CatchClause' && parent.param === node) return;
    // Import heads: `Calendar as CalendarIcon` — the imported name is not a
    // reference, only `local` binds.
    if (parent?.type === 'ImportSpecifier' || parent?.type === 'ImportDefaultSpecifier' || parent?.type === 'ImportNamespaceSpecifier') return;
    if (parent?.type === 'ExportSpecifier') return;
    if (declared.has(node.name) || GLOBALS.has(node.name)) return;
    referenced.add(node.name);
  });
  return referenced;
}

// --- markup ----------------------------------------------------------------

const THEN_CATCH_RE = /\{[:#]\s*(?:then|catch)\s+([A-Za-z_$][\w$]*)/g;
const SNIPPET_RE = /\{#\s*snippet\s+[A-Za-z_$][\w$]*\s*\(([^)]*)\)\s*\}/g;

/**
 * The `as <clause>` part of every `{#each ...}` header, extracted with a
 * brace-balancing scan (a regex would cut a destructured clause at its own
 * closing brace).
 */
function eachAsClauses(body) {
  const clauses = [];
  const re = /\{#\s*each\s+/g;
  let match;
  while ((match = re.exec(body))) {
    let depth = 0;
    let end = -1;
    for (let i = match.index; i < body.length; i++) {
      if (body[i] === '{') depth++;
      else if (body[i] === '}') {
        depth--;
        if (depth === 0) { end = i; break; }
      }
    }
    if (end < 0) break;
    const header = body.slice(match.index + 1, end); // header without braces
    const asMatch = header.match(/\bas\s+([\s\S]+)$/);
    if (asMatch) clauses.push(asMatch[1].trim().replace(/\([^)]*\)\s*$/, '').trim());
    re.lastIndex = end + 1;
  }
  return clauses;
}

/** Extract JS expressions from template markup, with their bound names. */
function markupExpressions(source) {
  const body = source
    .replace(/<script[^>]*>[\s\S]*?<\/script>/g, '')
    .replace(/<style[^>]*>[\s\S]*?<\/style>/g, '');

  const bound = new Set();
  const bindPattern = (pattern) => {
    try {
      walkTree(acorn.parse(`(${pattern})`, { ecmaVersion: 'latest' }).body[0].expression, (node, parent) => {
        if (node.type === 'Identifier'
          && !(parent?.type === 'Property' && parent.key === node && !parent.computed && parent.value !== node)
          && !(parent?.type === 'MemberExpression' && parent.property === node && !parent.computed)) {
          bound.add(node.name);
        }
      });
    } catch {
      // An exotic pattern would only under-bind; the conservative direction.
    }
  };
  for (const clause of eachAsClauses(body)) {
    // Top-level commas separate the item from the index (`as item, i`).
    let depth = 0;
    let part = '';
    const parts = [];
    for (const ch of clause) {
      if (ch === '{' || ch === '[' || ch === '(') depth++;
      else if (ch === '}' || ch === ']' || ch === ')') depth--;
      if (ch === ',' && depth === 0) { parts.push(part); part = ''; continue; }
      part += ch;
    }
    parts.push(part);
    for (const raw of parts) {
      const name = raw.trim();
      if (!name) continue;
      if (/^[A-Za-z_$][\w$]*$/.test(name)) bound.add(name);
      else if (name.startsWith('{') || name.startsWith('[')) bindPattern(name);
    }
  }
  for (const match of body.matchAll(THEN_CATCH_RE)) bound.add(match[1]);
  for (const match of body.matchAll(SNIPPET_RE)) {
    for (const part of match[1].split(',')) {
      const name = part.trim();
      if (/^[A-Za-z_$][\w$]*$/.test(name)) bound.add(name);
    }
  }
  // {@const name = expr} is a template-level declaration.
  for (const match of body.matchAll(/\{@const\s+([A-Za-z_$][\w$]*)\s*=/g)) {
    bound.add(match[1]);
  }

  // Expressions: {expr} interpolations plus attribute/handler values expr={..}.
  // Extracted with a brace-balanced scan that skips string and template
  // literal contents: a naive [^{}]* regex would cut an expression like
  // `{list.map((e) => `${e.term}`)}` at the template's own brace and then
  // misread the template's inner `${e.term}` as a standalone expression,
  // flagging its arrow parameter as undeclared. Block markers ({#if},
  // {:else}, {/if}) are skipped by their leading marker character.
  const exprs = [];
  let i = 0;
  while (i < body.length) {
    if (body[i] === '{') {
      const end = matchBrace(body, i);
      if (end < 0) break; // unterminated; nothing more to extract
      const expr = body.slice(i + 1, end).trim();
      if (expr && !/^[#/:@]/.test(expr)) exprs.push(expr);
      i = end + 1;
      continue;
    }
    i++;
  }
  return { exprs, bound };
}

/** Index of the `}` closing the group opened at `open` (-1 unterminated). */
function matchBrace(src, open) {
  let depth = 1;
  for (let i = open + 1; i < src.length; i++) {
    const ch = src[i];
    if (ch === '{') depth++;
    else if (ch === '}') {
      depth--;
      if (depth === 0) return i;
    } else if (ch === "'" || ch === '"' || ch === '`') {
      i = skipLiteral(src, i);
      if (i < 0) return -1;
    }
  }
  return -1;
}

/** Index of the closing quote of the literal starting at `open` (-1 none). */
function skipLiteral(src, open) {
  const quote = src[open];
  for (let i = open + 1; i < src.length; i++) {
    const ch = src[i];
    if (ch === '\\') { i++; continue; }
    if (quote === '`' && ch === '$' && src[i + 1] === '{') {
      // Template substitution: its braces may contain nested literals, so
      // reuse the brace matcher (which skips literals again in turn).
      const end = matchBrace(src, i + 1);
      if (end < 0) return -1;
      i = end;
      continue;
    }
    if (ch === quote) return i;
  }
  return -1;
}

function markupUndeclared(source, scriptDeclared) {
  const { exprs, bound } = markupExpressions(source);
  const undeclared = new Set();
  const legal = new Set([...bound, ...scriptDeclared, ...GLOBALS]);
  for (const expr of exprs) {
    let ast;
    try {
      ast = acorn.parse(`(${expr})`, { ecmaVersion: 'latest', sourceType: 'module' });
    } catch {
      continue; // not a plain expression; nothing else in a template is JS
    }
    // Inline arrow/function params scope their own expression: collect them
    // first so `(e) => setLocalDevice(e.detail)` and `.map((entry) => entry.term)`
    // resolve their own parameter names.
    const local = new Set(legal);
    walkTree(ast, (node) => {
      if (node.type === 'ArrowFunctionExpression' || node.type === 'FunctionExpression' || node.type === 'FunctionDeclaration') {
        for (const param of node.params) patternNames(param, local);
      }
      if (node.type === 'CatchClause' && node.param) patternNames(node.param, local);
    });
    walkTree(ast, (node, parent) => {
      if (node.type !== 'Identifier') return;
      if (node.name.startsWith('$')) return;
      if (parent?.type === 'MemberExpression' && parent.property === node && !parent.computed) return;
      if (parent?.type === 'Property' && parent.key === node && !parent.computed) return;
      if (parent?.type === 'ArrowFunctionExpression' && parent.params?.includes(node)) return;
      if (isMarkupWrite(node, parent, ast)) return;
      if (local.has(node.name)) return;
      undeclared.add(node.name);
    });
  }
  return undeclared;
}

function isMarkupWrite(node, parent) {
  if (!parent) return false;
  if (parent.type === 'AssignmentExpression' && parent.left === node) return true;
  if (parent.type === 'UpdateExpression' && parent.argument === node) return true;
  if ((parent.type === 'ForOfStatement' || parent.type === 'ForInStatement') && parent.left === node) return true;
  return false;
}

// --- the test ----------------------------------------------------------------

describe('component references resolve', () => {
  test('every component references only declared identifiers', () => {
    assert.ok(files.length > 10, `components discovered: ${files.length}`);
    const offenders = [];
    for (const file of files) {
      const rel = relative(COMPONENT_DIR, file);
      const source = readFileSync(file, 'utf8');
      // A component may carry both a `context="module"` script (shared state)
      // and the instance script; markup can reference either, so declarations
      // from both are legal, while only the instance script is walkable for
      // per-instance references.
      const scripts = [...source.matchAll(/<script([^>]*)>([\s\S]*?)<\/script>/g)];
      const instance = scripts.find((m) => !/context\s*=\s*["']module["']/.test(m[1]));
      const scriptCode = instance ? instance[2] : '';

      let declared;
      let undeclaredScript;
      try {
        declared = new Set();
        for (const m of scripts) {
          if (m[2].trim()) for (const name of declaredFromAst(parseScript(m[2]))) declared.add(name);
        }
        // The instance script may reference module-script declarations (a
        // shared Escape stack, cross-render caches), so the module script's
        // names are legal here too.
        undeclaredScript = scriptCode.trim()
          ? scriptUndeclared(scriptCode, declared)
          : new Set();
      } catch (error) {
        offenders.push(`${rel}: script parse error: ${error.message}`);
        continue;
      }

      const missingMarkup = markupUndeclared(source, declared);
      if (missingMarkup.size) {
        offenders.push(`${rel}: markup references undeclared ${[...missingMarkup].join(', ')}`);
      }
      if (undeclaredScript.size) {
        offenders.push(`${rel}: script references undeclared ${[...undeclaredScript].join(', ')}`);
      }
    }
    assert.deepEqual(offenders, [], 'undeclared identifier references found');
  });
});
