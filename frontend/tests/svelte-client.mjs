// Node resolves the bare `svelte` specifier to the server entry (the exports
// map only routes the `browser` condition to index-client.js, which Node never
// sets), so mount()/unmount() are unavailable. The client entry is still
// importable by absolute file URL — that bypasses the exports map.
export { mount, unmount, tick } from '../node_modules/svelte/src/index-client.js';
