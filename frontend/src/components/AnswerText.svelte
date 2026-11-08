<script>
  import { answerBlocks } from '../lib/answer-markup.js';

  // One AI interview answer field with its light Markdown (bold key phrases,
  // bullet lines) rendered as text nodes only. The parent owns the font, the
  // wrapping and user-select; the template has no whitespace between nodes,
  // so a one-paragraph answer's textContent equals its text.
  export let text = '';

  $: blocks = answerBlocks(text);
</script>

{#snippet spans(list)}{#each list as span}{#if span.code}<code>{span.text}</code>{:else if span.strong}<strong>{span.text}</strong>{:else}{span.text}{/if}{/each}{/snippet}

{#each blocks as block}{#if block.type === 'list'}{#if block.ordered}<ol class="block" start={block.start}>{#each block.items as item}<li>{@render spans(item)}</li>{/each}</ol>{:else}<ul class="block">{#each block.items as item}<li>{@render spans(item)}</li>{/each}</ul>{/if}{:else}<p class="block">{#each block.lines as line, index}{#if index}<br />{/if}{@render spans(line)}{/each}</p>{/if}{/each}

<style>
  .block { margin: 0; }
  .block + .block { margin-top: 0.45em; }
  ul.block,
  ol.block { padding-left: 1.3em; }
  li + li { margin-top: 0.2em; }
  strong { font-weight: var(--font-weight-semibold); }
  code {
    padding: 0 3px;
    border-radius: var(--radius-sm);
    background: var(--surface-subtle);
    font-family: var(--font-mono);
    font-size: 0.92em;
  }
</style>
