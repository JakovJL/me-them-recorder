import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

// Contrast audit for the studio-console design system. Parses the color
// tokens straight out of theme.css and asserts WCAG AA for the text/surface
// pairs the UI actually renders, in both themes. Guards the quality floor
// when someone retunes the palette.
const __dirname = dirname(fileURLToPath(import.meta.url));
const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');

function hexToRgb(hex) {
  const value = hex.replace('#', '');
  if (value.length !== 6) return null;
  return [
    parseInt(value.slice(0, 2), 16),
    parseInt(value.slice(2, 4), 16),
    parseInt(value.slice(4, 6), 16),
  ];
}

function luminance([r, g, b]) {
  const lin = (c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

function contrast(a, b) {
  const l1 = luminance(a);
  const l2 = luminance(b);
  const [hi, lo] = l1 >= l2 ? [l1, l2] : [l2, l1];
  return (hi + 0.05) / (lo + 0.05);
}

function parseBlock(regex, label) {
  const match = css.match(regex);
  assert.ok(match, `${label} block found`);
  const vars = {};
  for (const line of match[1].split('\n')) {
    const m = line.match(/--([\w-]+):\s*(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3});/);
    if (m) vars['--' + m[1]] = m[2];
  }
  return vars;
}

// Base tokens live in plain `:root { ... }`; theme blocks override them.
// Two visual styles share the same token names: ``studio`` (the default,
// plain :root) and ``indigo`` (the pre-redesign look, keyed on
// [data-style="indigo"]). Each style has its own base + dark/light blocks.
const base = parseBlock(/:root\s*\{([^}]+)\}/, 'base :root');
const themes = {
  dark: parseBlock(/:root\[data-theme="dark"\]\s*\{([^}]+)\}/, 'dark'),
  light: parseBlock(/:root\[data-theme="light"\]\s*\{([^}]+)\}/, 'light'),
};
const indigoBase = parseBlock(/:root\[data-style="indigo"\]\s*\{([^}]+)\}/, 'indigo base');
const indigoThemes = {
  dark: parseBlock(/:root\[data-style="indigo"\]\[data-theme="dark"\]\s*\{([^}]+)\}/, 'indigo dark'),
  light: parseBlock(/:root\[data-style="indigo"\]\[data-theme="light"\]\s*\{([^}]+)\}/, 'indigo light'),
};

const styles = {
  studio: { base, themes },
  indigo: { base: indigoBase, themes: indigoThemes },
};

function resolve(style, theme, name) {
  return hexToRgb(styles[style].themes[theme][name] || styles[style].base[name]);
}

// Text color (foreground) on a surface (background). Only tokens that are
// pure hex participate; rgba()/color-mix tokens are skipped.
const checks = {
  dark: [
    ['--text', '--bg', 4.5],
    ['--text-dim', '--bg', 4.5],
    ['--accent-ink', '--bg', 4.5],
    ['--me-color', '--bg', 4.5],
    ['--them-color', '--bg', 4.5],
    ['--success-text', '--bg', 4.5],
    ['--warning-text', '--bg', 4.5],
    ['--danger-text', '--bg', 4.5],
    ['--info-text', '--bg', 4.5],
    ['--on-accent', '--accent', 4.5], // primary lamp button label
  ],
  light: [
    ['--text', '--bg', 4.5],
    ['--text-dim', '--bg', 4.5],
    ['--accent-ink', '--bg', 4.5],
    ['--me-color', '--bg', 4.5],
    ['--them-color', '--bg', 4.5],
    ['--success-text', '--bg', 4.5],
    ['--warning-text', '--bg', 4.5],
    ['--danger-text', '--bg', 4.5],
    ['--info-text', '--bg', 4.5],
    ['--on-accent', '--accent', 4.5],
  ],
};

for (const style of Object.keys(styles)) {
  for (const theme of Object.keys(checks)) {
    test(`${style} ${theme}: keyboard focus contrasts against dialog, field and page surfaces`, () => {
      assert.match(css, /:focus-visible\s*\{\s*outline: 2px solid var\(--accent-ink\)/);
      for (const background of ['--bg', '--bg-elev', '--bg-elev-2']) {
        const ratio = contrast(resolve(style, theme, '--accent-ink'), resolve(style, theme, background));
        assert.ok(ratio >= 3, `${background}: ${ratio.toFixed(2)}:1`);
      }
    });
    for (const [fg, bg, min] of checks[theme]) {
      const f = resolve(style, theme, fg);
      const b = resolve(style, theme, bg);
      if (!f || !b) continue; // non-hex token (e.g. color-mix) — not auditable here
      const src = styles[style];
      test(`${style} ${theme}: ${fg} on ${bg} >= ${min}:1`, () => {
        const ratio = contrast(f, b);
        assert.ok(
          ratio >= min,
          `${style} ${theme} ${fg} (${src.themes[theme][fg] || src.base[fg]}) on ${bg} (${src.themes[theme][bg] || src.base[bg]}) is ${ratio.toFixed(2)}:1, need ${min}:1`,
        );
      });
    }
  }
}

// Notice text sits on a 5% tint of its own tone. The base is approximated
// with --bg in light themes (cards are transparent) and --bg-elev in dark
// themes (the card film over a panel); both are the worst realistic case.
function mix(fg, bg, pct) {
  return fg.map((c, i) => Math.round(c * pct + bg[i] * (1 - pct)));
}

for (const style of Object.keys(styles)) {
  for (const theme of Object.keys(checks)) {
    for (const tone of ['--success-text', '--warning-text', '--danger-text']) {
      const f = resolve(style, theme, tone);
      const b = resolve(style, theme, theme === 'light' ? '--bg' : '--bg-elev');
      if (!f || !b) continue;
      test(`${style} ${theme}: ${tone} on its 5% notice fill >= 4.5:1`, () => {
        const ratio = contrast(f, mix(f, b, 0.05));
        assert.ok(ratio >= 4.5, `${ratio.toFixed(2)}:1`);
      });
    }
  }
}
