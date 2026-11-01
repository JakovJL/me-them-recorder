import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

test('concurrent component-cache builds serialize through the lock', () => {
  // `node --test` runs test files in separate child processes. With default
  // concurrency, several files rebuild tests/.compiled at once; without a
  // cross-process lock one process's rmSync deletes modules another is
  // importing (the documented command sidesteps this with
  // --test-concurrency=1, but a bare parallel run must not corrupt the
  // cache). Simulate it directly: three workers racing loadComponents.
  const here = path.dirname(fileURLToPath(import.meta.url));
  const fixture = path.join(here, 'helpers.compiled-fixture.mjs');
  const workers = [1, 2, 3].map(() =>
    spawnSync(process.execPath, [fixture], {
      encoding: 'utf8',
      // The workers serialize through the lock, so the last one waits for
      // two full cache compiles before its own. A loaded machine (release
      // pipeline running the whole suite) pushes that past a short budget
      // and the SIGKILL masquerades as a lock failure.
      timeout: 120_000,
      killSignal: 'SIGKILL',
    }),
  );
  for (const worker of workers) {
    assert.equal(worker.status, 0, worker.stderr || worker.stdout);
  }
});

test('withCompiledCacheLock serializes overlapping sections', async () => {
  const { withCompiledCacheLock } = await import('./svelte-components.mjs');
  const order = [];
  const slow = withCompiledCacheLock(async () => {
    order.push('slow-enter');
    await new Promise((resolve) => setTimeout(resolve, 80));
    order.push('slow-exit');
  });
  const fast = withCompiledCacheLock(async () => {
    order.push('fast-enter');
  });
  await Promise.all([slow, fast]);
  // The overlapping section must wait: fast may only enter after slow left.
  assert.ok(
    order.indexOf('slow-exit') < order.indexOf('fast-enter'),
    order.join(','),
  );
});

test('a lock left by a dead process is broken promptly', async () => {
  const { withCompiledCacheLock } = await import('./svelte-components.mjs');
  const here = path.dirname(fileURLToPath(import.meta.url));
  const lock = path.join(here, '.compiled.lock');
  // A worker that died holding the lock (e.g. killed by a test timeout).
  const dead = spawnSync(process.execPath, ['-e', '']);
  writeFileSync(lock, String(dead.pid), 'utf8');
  try {
    const started = Date.now();
    await withCompiledCacheLock(async () => {});
    assert.ok(
      Date.now() - started < 2_000,
      'a dead holder must not cost the stale-wait period',
    );
    assert.ok(!existsSync(lock), 'lock released on success');
  } finally {
    if (existsSync(lock)) {
      assert.notEqual(readFileSync(lock, 'utf8').trim(), String(dead.pid));
    }
  }
});

test('temporary Windows file locks do not abort component-cache rebuilding', { skip: process.platform !== 'win32', timeout: 15_000 }, async () => {
  const { loadComponents, setupJsdom } = await import('./svelte-components.mjs');
  const dom = setupJsdom();
  const here = path.dirname(fileURLToPath(import.meta.url));
  const cacheDir = path.join(here, '.compiled');
  mkdirSync(cacheDir, { recursive: true });
  const holder = spawn('powershell.exe', ['-NoProfile', '-Command', [
    '$stream = [IO.File]::Open($env:ME_THEM_TEST_CACHE_LOCK, [IO.FileMode]::Create, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)',
    '[Console]::Out.WriteLine("held")',
    '[Console]::Out.Flush()',
    'Start-Sleep -Milliseconds 300',
    '$stream.Dispose()',
  ].join('; ')], {
    env: { ...process.env, ME_THEM_TEST_CACHE_LOCK: path.join(cacheDir, 'held.tmp') },
    stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true,
  });
  let stdout = '';
  let stderr = '';
  holder.stderr.on('data', (chunk) => { stderr += chunk; });
  const exited = new Promise((resolve, reject) => {
    holder.once('error', reject);
    holder.once('exit', resolve);
  });
  const ready = new Promise((resolve, reject) => {
    holder.stdout.on('data', (chunk) => {
      stdout += chunk;
      if (stdout.includes('held')) resolve();
    });
    holder.once('error', reject);
    holder.once('exit', () => { if (!stdout.includes('held')) reject(new Error(stderr || 'Cache lock was not acquired')); });
  });
  try {
    await ready;
    const components = await loadComponents(['components/Dialog.svelte', 'components/ConfirmDialog.svelte']);
    assert.equal(typeof components.Dialog, 'function');
    assert.equal(typeof components.ConfirmDialog, 'function');
    assert.equal(await exited, 0, stderr);
  } finally {
    if (holder.exitCode === null) holder.kill();
    await exited;
    dom.window.close();
  }
});
