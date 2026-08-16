// Worker script for compiled-lock.test.mjs: compiles and imports components
// exactly the way a real test file does. Run several of these concurrently
// to exercise the .compiled cache lock.
import { loadComponents, setupJsdom } from './svelte-components.mjs';

setupJsdom();
const components = await loadComponents([
  'components/Dialog.svelte',
  'components/ConfirmDialog.svelte',
]);
if (typeof components.Dialog !== 'function' || typeof components.ConfirmDialog !== 'function') {
  throw new Error('compiled components did not load');
}
