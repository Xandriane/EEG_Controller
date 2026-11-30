/* App bootstrap: hash routing, header status and wiring of the three screens. */
(function (BCI) {
  'use strict';

  const { $, $$ } = BCI.ui;
  const VIEWS = ['contact', 'dashboard', 'games'];

  function currentView() {
    const name = location.hash.replace(/^#\/?/, '');
    return VIEWS.includes(name) ? name : 'contact';
  }

  function showView() {
    // Until "Continue to dashboard" has been pressed, every other screen sends the user back to the contact check
    // Dev mode skips this gate, so every screen can be opened without the electrode check or a headset
    if (currentView() !== 'contact' && !BCI.store.state.flow.continued && !BCI.DEV_MODE) {
      location.hash = '#/contact';
      return;
    }
    const name = currentView();
    VIEWS.forEach((view) => {
      $(`#view-${view}`).hidden = view !== name;
    });
    $$('[data-nav]').forEach((link) => {
      const active = link.dataset.nav === name;
      link.classList.toggle('is-active', active);
      if (active) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });

    // The chart animates only while its screen is visible.
    BCI.dashboard.setActive(name === 'dashboard');
    BCI.games.setActive(name === 'games');
    window.scrollTo(0, 0);
  }

  function renderHeader(state) {
    const device = $('[data-top-device]');
    const deviceText = { disconnected: 'Headset disconnected', connecting: 'Connecting…', connected: 'Headset connected' }[state.device.status];
    const deviceTone = { disconnected: 'danger', connecting: 'warn', connected: 'ok' }[state.device.status];
    device.className = `pill pill--${deviceTone}`;
    device.querySelector('span:last-child').textContent = deviceText;

    // artifact light and text: the text says the state too, so it isn't colour alone
    const artifactOn = !!state.artifact.active;
    $('[data-artifact-light]').classList.toggle('is-on', artifactOn);
    const artifactPill = $('[data-top-artifact]');
    artifactPill.className = `pill pill--${artifactOn ? 'warn' : 'off'}`;
    artifactPill.querySelector('[data-artifact-text]').textContent = artifactOn ? 'Artifact detected' : 'No artifact';

    // Record button: start a recording, stop it, then keep or discard it
    const record = $('[data-record-btn]');
    const { controller } = state;
    if (controller.awaitingDiscard) {
      record.textContent = 'Review recording';
      record.className = 'btn btn--ghost';
      record.disabled = false;
    } else if (controller.running) {
      record.textContent = 'Stop recording';
      record.className = 'btn btn--ghost-danger';
      record.disabled = false;
    } else {
      record.textContent = 'Start recording';
      record.className = 'btn btn--ghost';
      record.disabled = state.device.status !== 'connected';
    }

    // battery: shown only while the headset is connected and has reported a level
    const battery = state.device.battery;
    const known = state.device.status === 'connected' && typeof battery === 'number';
    const indicator = $('[data-top-battery]');
    const tone = !known ? 'off' : battery <= 20 ? 'danger' : battery <= 40 ? 'warn' : 'ok';
    indicator.dataset.tone = tone;
    indicator.title = known ? `Headset battery ${battery}%` : 'Headset battery not reported';
    $('[data-battery-level]').style.width = known ? `${battery}%` : '0%';
    $('[data-battery-text]').textContent = known ? `Battery ${battery}%` : 'Battery —';
  }

  // Labels describe the headband only when the backend is running and supplying its data.
  function renderDataSource() {
    if (!BCI.hardware.isAvailable()) return;
    const label = $('[data-data-source]');
    if (label) label.textContent = 'Live headset · no classifier';
    const signal = $('[data-signal-source]');
    if (signal) signal.textContent = 'Live 4-channel recording · 250 Hz · microvolts (µV)';
    const canvas = $('[data-eeg-canvas]');
    if (canvas) canvas.setAttribute('aria-label', 'Live EEG waveform for four channels');
  }

  // Dark is the default. The choice is remembered in this browser only.
  const THEME_KEY = 'eeg-controller.theme';

  function currentTheme() {
    return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
  }

  function renderTheme() {
    const button = $('[data-action="toggle-theme"]');
    if (button) button.textContent = currentTheme() === 'light' ? 'Dark mode' : 'Light mode';
  }

  function toggleTheme() {
    const next = currentTheme() === 'light' ? 'dark' : 'light';
    if (next === 'light') document.documentElement.dataset.theme = 'light';
    else delete document.documentElement.dataset.theme;
    try {
      localStorage.setItem(THEME_KEY, next);
    } catch (err) {
      // Storage can be blocked. The theme still changes for this visit.
    }
    renderTheme();
    window.dispatchEvent(new Event('themechange'));
  }

  // A stopped recording asks once whether to keep it. Closing that dialog leaves the recording for the Review button.
  let askedAboutRecording = false;

  function watchRecording(state) {
    const awaiting = state.controller.awaitingDiscard;
    if (awaiting && !askedAboutRecording) askKeepOrDiscard();
    askedAboutRecording = awaiting;
  }

  function askKeepOrDiscard() {
    askedAboutRecording = true;
    return BCI.ui.choose({
      title: 'Keep this recording?',
      message: 'The recording has stopped. Keep it to save the signal to a CSV file, or discard it.',
      actions: [
        { label: 'Discard', value: 'discard', tone: 'danger' },
        { label: 'Keep', value: 'keep' },
      ],
    }).then((choice) => {
      if (choice === 'keep') return BCI.hardware.saveSession();
      if (choice === 'discard') return BCI.hardware.discardSession();
      return null;
    });
  }

  function onRecordClick() {
    const { controller } = BCI.store.state;
    if (controller.awaitingDiscard) askKeepOrDiscard();
    else if (controller.running) BCI.engine.stop();
    else BCI.engine.start();
  }

  function init() {
    BCI.dashboard.init();
    BCI.contact.init();
    BCI.games.init();
    BCI.mental.init();

    if (BCI.DEV_MODE) $('[data-dev-banner]').hidden = false;
    $('[data-record-btn]').addEventListener('click', onRecordClick);
    renderTheme();
    $('[data-action="toggle-theme"]').addEventListener('click', toggleTheme);

    BCI.store.subscribe(renderHeader);
    BCI.store.subscribe(watchRecording);
    renderHeader(BCI.store.state);

    window.addEventListener('hashchange', showView);

    // The skip link moves focus to the page content. It must not change the hash,
    // because #main is not a view and would send the user to the contact screen.
    const skip = $('.skip-link');
    if (skip) {
      skip.addEventListener('click', (event) => {
        event.preventDefault();
        const main = $('#main');
        main.focus();
        main.scrollIntoView({ block: 'start' });
      });
    }
    if (!location.hash) history.replaceState(null, '', '#/contact');
    // Wait for the first status check before routing, so a reload while the signal is streaming
    // isn't sent back to the contact check
    BCI.hardware.detect().then(() => {
      renderDataSource();
      showView();
    });
  }

  document.addEventListener('DOMContentLoaded', init);
})(window.BCI = window.BCI || {});
