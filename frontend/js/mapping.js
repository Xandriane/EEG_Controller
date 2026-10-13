/* Screen 2: Command Mapping Configuration.
 *
 * Edits happen on a draft copy of the saved settings. Nothing reaches the
 * dashboard until Save, which writes to the shared store (the engine reads it
 * on every prediction). Reset restores defaults after a confirmation.
 */
(function (BCI) {
  'use strict';

  const { CONFIG, CLASSES, COMMANDS } = BCI;
  const { $, esc, pct, toast, confirm } = BCI.ui;
  const store = BCI.store;

  const refs = {};
  let draft = null;

  const clone = (value) => JSON.parse(JSON.stringify(value));
  const isDirty = () => JSON.stringify(draft) !== JSON.stringify(store.state.settings);

  // Groups enabled classes by command. A command shared by more than one class
  // is returned as { command, classIds }. "No Action" is never a conflict.
  function sharedCommands() {
    const groups = {};
    CLASSES.forEach((cls) => {
      const m = draft.mappings[cls.id];
      if (!m.enabled || m.command === 'none') return;
      if (!groups[m.command]) groups[m.command] = [];
      groups[m.command].push(cls.id);
    });
    return Object.keys(groups)
      .filter((command) => groups[command].length > 1)
      .map((command) => ({ command, classIds: groups[command] }));
  }

  function buildCards() {
    const options = COMMANDS
      .map((cmd) => `<option value="${cmd.id}">${esc(cmd.label)}</option>`)
      .join('');

    refs.list.innerHTML = CLASSES.map((cls) => `
      <article class="map-card" data-map-card="${cls.id}">
        <header class="map-card__head">
          <span class="class-icon class-icon--sm" aria-hidden="true">${cls.icon}</span>
          <div class="map-card__title">
            <h3>${esc(cls.label)}</h3>
            <p class="muted small">${esc(cls.hint)}</p>
          </div>
          <label class="switch">
            <input type="checkbox" data-enable="${cls.id}" aria-label="Enable ${esc(cls.label)} mapping">
            <span class="switch__track" aria-hidden="true"></span>
            <span class="switch__label">Enabled</span>
          </label>
        </header>
        <div class="map-flow">
          <div class="map-flow__node">
            <span class="map-flow__label">EEG classification</span>
            <strong>${esc(cls.label)}</strong>
          </div>
          <span class="map-flow__arrow" aria-hidden="true">→</span>
          <div class="map-flow__node map-flow__node--command">
            <label class="map-flow__label" for="cmd-${cls.id}">Digital command</label>
            <div class="select-wrap">
              <span class="cmd-icon" data-cmd-icon="${cls.id}" aria-hidden="true"></span>
              <select id="cmd-${cls.id}" data-command="${cls.id}">${options}</select>
            </div>
          </div>
        </div>
        <p class="map-card__note" data-map-note="${cls.id}" hidden></p>
      </article>`).join('');
  }

  function refreshCards() {
    const shared = sharedCommands();

    CLASSES.forEach((cls) => {
      const m = draft.mappings[cls.id];
      const card = refs.list.querySelector(`[data-map-card="${cls.id}"]`);
      const toggle = card.querySelector(`[data-enable="${cls.id}"]`);
      const select = card.querySelector(`[data-command="${cls.id}"]`);
      const note = card.querySelector(`[data-map-note="${cls.id}"]`);
      const command = BCI.commandById(m.command);
      const group = shared.find((g) => g.classIds.includes(cls.id));

      toggle.checked = m.enabled;
      select.value = m.command;
      select.disabled = !m.enabled;
      card.querySelector(`[data-cmd-icon="${cls.id}"]`).textContent = command.icon;
      card.classList.toggle('is-disabled', !m.enabled);
      card.classList.toggle('is-conflict', !!group);

      let message = '';
      if (!m.enabled) message = 'Disabled. This class will not trigger a command.';
      else if (group) {
        const others = group.classIds.filter((id) => id !== cls.id).map((id) => BCI.classById(id).label);
        message = `Shares ${command.label} with ${others.join(', ')}.`;
      } else if (m.command === 'none') message = 'No action. This class is recognised but does nothing.';
      note.textContent = message;
      note.hidden = !message;
      note.classList.toggle('is-warning', !!group);
    });

    refs.banner.hidden = shared.length === 0;
    refs.bannerText.textContent = shared
      .map((g) => {
        const names = g.classIds.map((id) => BCI.classById(id).label).join(' and ');
        return `${BCI.commandById(g.command).label} is assigned to ${names}.`;
      })
      .join(' ');
  }

  function refreshThreshold() {
    const value = draft.threshold;
    refs.thresholdInput.value = Math.round(value * 100);
    refs.thresholdOut.textContent = pct(value);
    refs.thresholdLow.style.width = `${Math.round(value * 100)}%`;
    refs.thresholdNote.textContent =
      `Predictions below ${pct(value)} are shown on the dashboard but never trigger a command. ` +
      'Higher values mean fewer, more certain commands.';
  }

  function refreshActions() {
    const dirty = isDirty();
    refs.dirty.textContent = dirty ? 'Unsaved changes' : 'All changes saved';
    refs.dirty.className = `dirty ${dirty ? 'is-dirty' : ''}`;
    refs.saveBtn.disabled = !dirty;
    refs.discardBtn.disabled = !dirty;
  }

  function refreshAll() {
    refreshCards();
    refreshThreshold();
    refreshActions();
  }

  function loadDraft() {
    draft = clone(store.state.settings);
    refreshAll();
  }

  function onChange(event) {
    const target = event.target;
    if (target.matches('[data-enable]')) {
      draft.mappings[target.dataset.enable].enabled = target.checked;
    } else if (target.matches('[data-command]')) {
      draft.mappings[target.dataset.command].command = target.value;
    } else {
      return;
    }
    refreshAll();
  }

  function onThresholdInput(event) {
    draft.threshold = Number(event.target.value) / 100;
    refreshThreshold();
    refreshActions();
  }

  async function onClick(event) {
    const button = event.target.closest('[data-action]');
    if (!button || button.disabled) return;

    switch (button.dataset.action) {
      case 'save': {
        const hasConflicts = sharedCommands().length > 0;
        store.saveSettings(draft);
        loadDraft();
        if (hasConflicts) toast('Mappings saved with shared commands. Check the warnings.', 'warn');
        else toast('Mappings saved. The dashboard is updated.', 'success');
        break;
      }
      case 'discard':
        loadDraft();
        toast('Unsaved changes discarded.', 'info');
        break;
      case 'reset': {
        const ok = await confirm({
          title: 'Reset all mappings?',
          message: `This restores the default mappings and a ${pct(CONFIG.defaultThreshold)} threshold, and saves them immediately.`,
          confirmLabel: 'Reset to defaults',
          tone: 'danger',
        });
        if (!ok) break;
        store.resetSettings();
        loadDraft();
        toast('Defaults restored.', 'success');
        break;
      }
      default:
        break;
    }
  }

  function init() {
    const root = $('#view-mapping');
    if (!root) return;

    refs.list = $('[data-mapping-list]', root);
    refs.banner = $('[data-conflict-banner]', root);
    refs.bannerText = $('[data-conflict-text]', root);
    refs.thresholdInput = $('[data-threshold]', root);
    refs.thresholdOut = $('[data-threshold-out]', root);
    refs.thresholdLow = $('[data-threshold-low]', root);
    refs.thresholdNote = $('[data-threshold-note]', root);
    refs.dirty = $('[data-dirty]', root);
    refs.saveBtn = $('[data-action="save"]', root);
    refs.discardBtn = $('[data-action="discard"]', root);

    refs.thresholdInput.min = Math.round(CONFIG.thresholdMin * 100);
    refs.thresholdInput.max = Math.round(CONFIG.thresholdMax * 100);
    refs.thresholdInput.step = Math.round(CONFIG.thresholdStep * 100);

    buildCards();
    root.addEventListener('change', onChange);
    root.addEventListener('input', onThresholdInput);
    root.addEventListener('click', onClick);
    loadDraft();
  }

  BCI.mapping = {
    init,
    // Called each time the screen is shown, so unsaved edits from a previous visit are not kept.
    onShow: loadDraft,
  };
})(window.BCI = window.BCI || {});
