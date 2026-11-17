<script>
  // Settings → Meet auto-record (MEET-001, MEET-003, MEET-005): the switch,
  // how new meetings and the end of a call are handled, the model, and the
  // remembered meetings. While the feature is off only the switch shows.
  import { onMount } from 'svelte';
  import { meetAuto, settings } from '../lib/store.js';
  import { locale, t } from '../lib/i18n.svelte.js';
  import {
    loadMeetAuto, saveMeetSettings, saveMeetRule, forgetMeetRule, formatLastSeen,
  } from '../lib/meet-auto.js';
  import { profileList, profileLabel } from '../lib/interview-profiles.js';

  const PREF_ROWS = [
    {
      field: 'new_meeting',
      labelKey: 'meet.newMeetings',
      choices: [
        { key: 'ask', labelKey: 'meet.newAsk' },
        { key: 'record', labelKey: 'meet.newRecord' },
      ],
    },
    {
      field: 'stop',
      labelKey: 'meet.stopLabel',
      choices: [
        { key: 'leave', labelKey: 'meet.stopLeave' },
        { key: 'manual', labelKey: 'meet.stopManual' },
      ],
    },
    {
      field: 'engine',
      labelKey: 'meet.engineLabel',
      choices: [
        { key: 'nemotron', labelKey: 'meet.engineNemotron' },
        { key: 'sidebar', labelKey: 'meet.engineSidebar' },
      ],
    },
  ];

  let busy = false;

  onMount(() => {
    loadMeetAuto().catch(() => {});
  });

  $: data = $meetAuto;
  $: prefs = data?.settings || { enabled: false, new_meeting: 'ask', stop: 'leave', engine: 'nemotron' };
  $: rules = Array.isArray(data?.rules) ? data.rules : [];
  $: profiles = profileList($settings.interview_profiles);

  async function run(task) {
    if (busy) return;
    busy = true;
    try {
      await task();
    } catch {
      /* the bridge already reported the error */
    } finally {
      busy = false;
    }
  }

  function lastSeen(rule) {
    const date = formatLastSeen(rule.last_seen, $locale);
    return date ? $t('meet.lastSeen', { date }) : '';
  }
</script>

<div class="meet-settings">
  <div class="settings-group">
    <span class="eyebrow strong pref-group-label">{$t('settings.meetTab')}</span>
    <p class="hint">{$t('meet.settingsIntro')}</p>
    <div class="settings-card panel horizontal">
      <div class="card-copy">
        <strong>{$t('meet.enable')}</strong>
        <span class="hint" id="meet-privacy">{$t('meet.privacy')}</span>
      </div>
      <label class="check-row checkbox compact">
        <input
          type="checkbox"
          aria-label={$t('meet.enable')}
          aria-describedby="meet-privacy"
          checked={prefs.enabled}
          disabled={busy}
          on:change={(event) => run(() => saveMeetSettings({ enabled: event.currentTarget.checked }))}
        />
        <span class="check-state">{prefs.enabled ? $t('common.yes') : $t('common.no')}</span>
      </label>
    </div>
    {#if prefs.enabled && data?.available === false}
      <div class="notice warn" role="alert">{$t('meet.unavailable')}</div>
    {/if}
  </div>

  {#if prefs.enabled}
    <div class="settings-group">
      <div class="settings-card panel horizontal">
        <div class="card-copy">
          <strong>{$t('meet.notify')}</strong>
          <span class="hint" id="meet-notify-hint">{$t('meet.notifyHint')}</span>
        </div>
        <label class="check-row checkbox compact">
          <input
            type="checkbox"
            aria-label={$t('meet.notify')}
            aria-describedby="meet-notify-hint"
            checked={prefs.notify !== false}
            disabled={busy}
            on:change={(event) => run(() => saveMeetSettings({ notify: event.currentTarget.checked }))}
          />
          <span class="check-state">{prefs.notify !== false ? $t('common.yes') : $t('common.no')}</span>
        </label>
      </div>
      {#each PREF_ROWS as row (row.field)}
        <div class="settings-card panel">
          <strong>{$t(row.labelKey)}</strong>
          <div class="seg-control" role="group" aria-label={$t(row.labelKey)}>
            {#each row.choices as choice (choice.key)}
              <button
                type="button"
                class:active={prefs[row.field] === choice.key}
                aria-pressed={prefs[row.field] === choice.key}
                disabled={busy}
                on:click={() => run(() => saveMeetSettings({ [row.field]: choice.key }))}
              >{$t(choice.labelKey)}</button>
            {/each}
          </div>
        </div>
      {/each}
    </div>

    <div class="settings-group">
      <span class="eyebrow strong pref-group-label">{$t('meet.remembered')}</span>
      {#if rules.length === 0}
        <p class="hint">{$t('meet.rememberedEmpty')}</p>
      {:else}
        <ul class="meet-rules">
          {#each rules as rule (rule.code)}
            <li class="settings-card panel meet-rule">
              <div class="rule-head">
                <div class="rule-name">
                  <strong class="rule-title">{rule.title || $t('meet.untitled')}</strong>
                  <span class="hint rule-meta">{rule.code}{lastSeen(rule) ? ` · ${lastSeen(rule)}` : ''}</span>
                </div>
                <button
                  type="button"
                  class="forget"
                  disabled={busy}
                  on:click={() => run(() => forgetMeetRule(rule.code))}
                >{$t('meet.forget')}</button>
              </div>
              <div class="rule-controls">
                <label class="rule-field">
                  <span class="hint">{$t('meet.ruleChoice')}</span>
                  <select
                    class="input"
                    value={rule.record}
                    disabled={busy}
                    on:change={(event) => run(() => saveMeetRule(rule.code, { record: event.currentTarget.value }))}
                  >
                    <option value="always">{$t('meet.ruleAlways')}</option>
                    <option value="never">{$t('meet.ruleNever')}</option>
                  </select>
                </label>
                {#if rule.record === 'always'}
                  <label class="rule-field">
                    <span class="hint">{$t('meet.ruleMode')}</span>
                    <select
                      class="input"
                      value={rule.mode}
                      disabled={busy}
                      on:change={(event) => run(() => saveMeetRule(rule.code, { mode: event.currentTarget.value }))}
                    >
                      <option value="call">{$t('mode.call')}</option>
                      <option value="interview">{$t('mode.interview')}</option>
                    </select>
                  </label>
                  {#if rule.mode === 'interview'}
                    <label class="rule-field">
                      <span class="hint">{$t('interview.profiles.label')}</span>
                      <select
                        class="input"
                        value={rule.interview_profile || ''}
                        disabled={busy}
                        on:change={(event) => run(() => saveMeetRule(rule.code, { interview_profile: event.currentTarget.value }))}
                      >
                        <option value="">{$t('meet.profileDefault')}</option>
                        {#each profiles as profile (profile.id)}
                          <option value={profile.id}>{profileLabel(profile, $t)}</option>
                        {/each}
                      </select>
                    </label>
                  {/if}
                  <label class="check-row checkbox compact rule-summary">
                    <input
                      type="checkbox"
                      checked={rule.summary}
                      disabled={busy}
                      on:change={(event) => run(() => saveMeetRule(rule.code, { summary: event.currentTarget.checked }))}
                    />
                    <span>{$t('meet.summary')}</span>
                  </label>
                {/if}
              </div>
            </li>
          {/each}
        </ul>
      {/if}
    </div>
  {/if}
</div>

<style>
  .meet-settings {
    display: flex;
    flex-direction: column;
    gap: 8px;
    max-width: 720px;
  }
  .settings-group {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .settings-group + .settings-group { margin-top: 8px; }
  .settings-card {
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .settings-card.horizontal {
    flex-direction: row;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
  }
  .settings-card.horizontal > .check-row { flex: 0 0 auto; }
  .card-copy {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .card-copy strong,
  .settings-card > strong { font-size: var(--font-size-body); }
  .seg-control { align-self: flex-start; flex-wrap: wrap; }
  .meet-rules {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .rule-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    min-width: 0;
  }
  .rule-name {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .rule-title { overflow-wrap: anywhere; }
  .rule-meta { font-family: var(--font-mono); }
  .rule-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: 10px 14px;
  }
  .rule-field {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 150px;
  }
  .rule-summary { align-self: center; }
  .forget {
    flex: 0 0 auto;
    margin: -4px -6px 0 0;
    padding: 6px 10px;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text-dim);
    font-size: var(--font-size-control);
  }
  .forget:hover:not(:disabled) { color: var(--danger-text); background: var(--hover-quiet); }
</style>
