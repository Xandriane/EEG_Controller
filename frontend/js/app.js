/* App bootstrap: hash routing, header status and wiring of the three screens. */
(function (BCI) {
  'use strict';

  const { $, $$ } = BCI.ui;
  const VIEWS = ['contact', 'dashboard', 'mapping', 'calibration', 'games'];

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
    if (name === 'mapping') BCI.mapping.onShow();
    BCI.games.setActive(name === 'games');
    window.scrollTo(0, 0);
  }

  function renderHeader(state) {
    const device = $('[data-top-device]');
    const deviceText = { disconnected: 'Headset disconnected', connecting: 'Connecting…', connected: 'Headset connected' }[state.device.status];
    const deviceTone = { disconnected: 'off', connecting: 'warn', connected: 'ok' }[state.device.status];
    device.className = `pill pill--${deviceTone}`;
    device.querySelector('span:last-child').textContent = deviceText;

    const controller = $('[data-top-controller]');
    const calibrating = state.calibration.status === 'running';
    const controllerText = state.controller.running ? 'Controller running' : calibrating ? 'Calibrating' : 'Controller stopped';
    const controllerTone = state.controller.running ? 'ok' : calibrating ? 'info' : 'off';
    controller.className = `pill pill--${controllerTone}`;
    controller.textContent = controllerText;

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
    const qualitySource = $('[data-quality-source]');
    if (qualitySource) {
      qualitySource.textContent = 'Live';
      qualitySource.className = 'pill pill--ok';
    }
    const qualityFine = $('[data-quality-fine]');
    if (qualityFine) qualityFine.textContent = 'Electrode contact reported by the headband.';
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

  function init() {
    BCI.dashboard.init();
    BCI.signalQuality.init();
    BCI.mapping.init();
    BCI.calibration.init();
    BCI.contact.init();
    BCI.games.init();
    BCI.mental.init();

    if (BCI.DEV_MODE) $('[data-dev-banner]').hidden = false;
    renderTheme();
    $('[data-action="toggle-theme"]').addEventListener('click', toggleTheme);

    BCI.store.subscribe(renderHeader);
    renderHeader(BCI.store.state);

    window.addEventListener('hashchange', showView);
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
