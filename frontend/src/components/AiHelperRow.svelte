<script>
  import { Sparkles } from 'lucide-svelte';
  import { settings, settingsOpen, desiredSettingsSection } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import SidebarSummary from './SidebarSummary.svelte';

  // The AI helper — the provider and model behind summaries, questions and
  // interview answers — as one collapsible summary row in the sidebar. It is
  // the one sidebar choice that stays live during a recording: every job
  // reads the provider at admission, so the next live question or interview
  // answer simply uses the new pick. Models, keys and profiles keep their
  // home in Settings → AI models.
  export let disabled = false;

  const BUILT_IN = [
    { key: 'openrouter', label: 'Open Router', token: 'OPENROUTER_API_KEY', model: 'openrouter_model' },
    { key: 'groq', label: 'Groq', token: 'GROQ_API_KEY', model: 'groq_analysis_model' },
    { key: 'cerebras', label: 'Cerebras', token: 'CEREBRAS_API_KEY', model: 'cerebras_model' },
  ];

  let open = false;
  // Key presence only — the token values never leave the credentials call.
  let keyReady = { openrouter: true, groq: true, cerebras: true };
  let switching = false;

  $: profiles = ($settings.custom_api_profiles || [])
    .filter((profile) => profile && profile.base_url && profile.model);
  $: activeProfile = ($settings.custom_api_profiles || []).find((profile) => profile.active) || null;
  $: provider = $settings.analysis_provider || 'openrouter';
  $: current = provider === 'custom'
    ? { label: activeProfile?.name || 'Custom API', model: $settings.custom_api_model || '' }
    : (() => {
        const entry = BUILT_IN.find((item) => item.key === provider) || BUILT_IN[0];
        return { label: entry.label, model: $settings[entry.model] || '' };
      })();
  $: options = [
    ...BUILT_IN.map((entry) => ({
      id: entry.key,
      label: entry.label,
      model: $settings[entry.model] || '',
      ready: keyReady[entry.key] !== false,
      active: provider === entry.key,
    })),
    ...profiles.map((profile) => ({
      id: `custom:${profile.id}`,
      label: profile.name || profile.id,
      model: profile.model,
      ready: true,
      active: provider === 'custom' && profile.active,
    })),
  ];

  async function refreshKeys() {
    try {
      const tokens = await call('get_credentials');
      keyReady = Object.fromEntries(BUILT_IN.map((entry) => [entry.key, Boolean(tokens?.[entry.token])]));
    } catch { /* bridge not ready */ }
  }

  $: if (open) refreshKeys();

  async function choose(option) {
    if (disabled || switching || option.active) return;
    switching = true;
    try {
      if (option.id.startsWith('custom:')) {
        const id = option.id.slice('custom:'.length);
        const selected = await call('select_custom_profile', id);
        if (!selected?.ok) {
          showToast($msg(selected?.error), 'error');
          return;
        }
        settings.update((s) => ({
          ...s,
          custom_api_profiles: selected.profiles || s.custom_api_profiles,
          custom_api_base_url: selected.active?.base_url ?? s.custom_api_base_url,
          custom_api_model: selected.active?.model ?? s.custom_api_model,
        }));
      }
      const target = option.id.startsWith('custom:') ? 'custom' : option.id;
      const result = await call('set_analysis_provider', target);
      if (!result?.ok) {
        showToast($msg(result?.error), 'error');
        return;
      }
      settings.update((s) => ({ ...s, analysis_provider: target }));
      showToast($t('settings.providerSelected', { provider: option.label }), 'ok');
    } finally {
      switching = false;
    }
  }

  function openAiSettings() {
    desiredSettingsSection.set('ai');
    settingsOpen.set(true);
  }
</script>

<SidebarSummary
  id="sidebar-ai-body"
  bind:open
  title={current.label}
  openTitle={$t('sidebar.aiHelper')}
  sub={`${current.model ? `${current.model} · ` : ''}${$t('sidebar.aiHelperUse')}`}
>
  <Sparkles slot="icon" size={13} aria-hidden="true" />
  <div class="provider-list" role="radiogroup" aria-label={$t('sidebar.aiHelper')}>
    {#each options as option (option.id)}
      <button
        class="provider"
        class:active={option.active}
        type="button"
        role="radio"
        aria-checked={option.active}
        disabled={disabled || switching || !option.ready}
        title={option.ready ? option.model : $t('sidebar.aiNoKey')}
        on:click={() => choose(option)}
      >
        <span class="provider-name">{option.label}</span>
        <span class="provider-model">{option.ready ? option.model : $t('sidebar.aiNoKey')}</span>
      </button>
    {/each}
  </div>
  <button class="btn-link more" type="button" on:click={openAiSettings}>{$t('sidebar.aiHelperMore')}</button>
</SidebarSummary>

<style>
  .more { align-self: flex-start; }
  .provider-list { display: flex; flex-direction: column; gap: 2px; }
  .provider {
    display: flex; align-items: baseline; gap: 8px; min-width: 0; padding: 6px 8px;
    border: 1px solid transparent; border-radius: var(--radius-sm);
    background: transparent; color: var(--text); text-align: left; font-size: var(--font-size-control);
  }
  .provider:hover:not(:disabled) { background: var(--hover-quiet); }
  .provider.active { border-color: var(--accent-border-soft); background: rgba(var(--accent-rgb), 0.1); color: var(--accent-ink); }
  .provider:disabled { opacity: 0.5; }
  .provider-name { flex: 0 0 auto; font-weight: var(--font-weight-medium); }
  .provider-model { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: right; color: var(--text-dim); font-size: var(--font-size-caption); }
</style>
