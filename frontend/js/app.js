/* App bootstrap: hash routing, header status and wiring of the three screens. */
(function (BCI) {
  'use strict';

  const { $, $$ } = BCI.ui;
  const VIEWS = ['contact', 'dashboard', 'mapping', 'calibration'];

  function currentView() {
    const name = location.hash.replace(/^#\/?/, '');
    return VIEWS.includes(name) ? name : 'contact';
  }

  function showView() {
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

    renderTheme();
    $('[data-action="toggle-theme"]').addEventListener('click', toggleTheme);

    BCI.store.subscribe(renderHeader);
    renderHeader(BCI.store.state);

    window.addEventListener('hashchange', showView);
    if (!location.hash) history.replaceState(null, '', '#/contact');
    showView();

    BCI.hardware.detect().then(renderDataSource);
  }

  document.addEventListener('DOMContentLoaded', init);
})(window.BCI = window.BCI || {});
