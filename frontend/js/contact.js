/* Electrode contact quality page: the landing page. One light per electrode (O1, O2, T3, T4).
 *
 * The headband starts in contact mode: it measures electrode resistance in ohms,
 * and no signal is streamed. A light is green when its resistance is at or below
 * CONFIG.contact.goodMaxOhm, amber up to fairMaxOhm, and red above that. Grey means no reading.
 *
 * "Continue to dashboard" is enabled when every electrode is at least fair (green or amber).
 * It asks the backend to start the signal, then opens the dashboard. "Re-check electrodes"
 * goes the other way, stopping the signal and measuring resistance again.
 *
 * The page reads the store and calls hardware.js for the two buttons. It owns no timers.
 */
(function (BCI) {
  'use strict';

  const { $, $$ } = BCI.ui;
  const store = BCI.store;
  const { CONFIG } = BCI;

  const LEVELS = {
    good: { label: 'Good contact', light: 'is-good' },
    fair: { label: 'Fair contact', light: 'is-fair' },
    poor: { label: 'Poor contact', light: 'is-poor' },
    none: { label: 'No reading', light: 'is-none' },
  };

  // Good and fair both let the user continue. Poor and no reading do not.
  const CAN_CONTINUE = ['good', 'fair'];

  let cards = {};   // electrode name -> { light, value, label }
  let refs = {};
  let busy = false; // a button request is in flight

  function levelFor(ohm) {
    // 0 or less is not a real electrode reading (e.g. a short or no measurement), so it counts as no reading
    if (ohm === null || ohm === undefined || ohm <= 0) return 'none';
    if (ohm <= CONFIG.contact.goodMaxOhm) return 'good';
    if (ohm <= CONFIG.contact.fairMaxOhm) return 'fair';
    return 'poor';
  }

  function formatOhm(ohm) {
    if (ohm === null || ohm === undefined || ohm <= 0) return '—';
    if (ohm >= 1e6) return `${(ohm / 1e6).toFixed(2)} MΩ`;
    return `${Math.round(ohm / 1000)} kΩ`;
  }

  function setLight(name, level, valueText, labelText) {
    const ref = cards[name];
    if (!ref) return;
    ref.light.className = `contact-light ${LEVELS[level].light}`;
    ref.value.textContent = valueText;
    ref.label.textContent = labelText;
  }

  function setPill(text, tone) {
    refs.status.textContent = text;
    refs.status.className = `pill pill--${tone}`;
  }

  function render(state) {
    const { status, resistance, mode } = state.device;
    const connected = status === 'connected';
    const streaming = connected && mode === 'signal';
    const checking = connected && !streaming;

    // ---- Signal is streaming: contact isn't measured, so the lights show that
    if (streaming) {
      CONFIG.channels.forEach((name) => setLight(name, 'none', '—', 'Signal streaming'));
      setPill('Signal on', 'ok');
      refs.summary.textContent = 'The signal is streaming to the dashboard, so electrode resistance is not being measured. Re-check electrodes to measure it again.';
      refs.continueBtn.textContent = 'Go to dashboard';
      refs.continueBtn.disabled = busy;
      refs.recheckBtn.hidden = false;
      refs.recheckBtn.disabled = busy;
      return;
    }

    // ---- Not connected
    if (!connected) {
      CONFIG.channels.forEach((name) => setLight(name, 'none', '—', 'Not connected'));
      setPill('Not connected', 'off');
      refs.summary.textContent = 'Connect the headset (start the backend and the EEG app) to check electrode contact.';
      refs.continueBtn.textContent = 'Continue to dashboard';
      refs.continueBtn.disabled = true;
      refs.recheckBtn.hidden = true;
      return;
    }

    // ---- Contact quality check (contact mode)
    refs.recheckBtn.hidden = true;
    refs.continueBtn.textContent = 'Continue to dashboard';
    const levels = CONFIG.channels.map((name) => (checking && resistance ? levelFor(resistance[name]) : 'none'));

    CONFIG.channels.forEach((name, i) => {
      const ohm = checking && resistance ? resistance[name] : null;
      setLight(name, levels[i], formatOhm(ohm), LEVELS[levels[i]].label);
    });

    const blocking = CONFIG.channels.filter((_, i) => !CAN_CONTINUE.includes(levels[i]));
    if (!resistance) {
      setPill('Waiting', 'warn');
      refs.summary.textContent = 'Connected, but no resistance readings have arrived yet. Wait a few seconds.';
    } else if (blocking.length === 0) {
      const allGood = levels.every((level) => level === 'good');
      setPill('Ready', 'ok');
      refs.summary.textContent = allGood
        ? 'All four electrodes have good contact. Continue to start the signal.'
        : 'All four electrodes have at least fair contact. Continue to start the signal.';
    } else {
      setPill('Adjust electrodes', levels.includes('poor') ? 'danger' : 'warn');
      const detail = CONFIG.channels
        .map((name, i) => (CAN_CONTINUE.includes(levels[i]) ? null : `${name} (${LEVELS[levels[i]].label.toLowerCase()})`))
        .filter(Boolean)
        .join(', ');
      refs.summary.textContent = `Not ready yet: ${detail}. Re-seat the headset, then check again.`;
    }
    refs.continueBtn.disabled = busy || blocking.length > 0 || !resistance;
  }

  function onContinue() {
    if (busy) return;
    // already streaming: just open the dashboard
    if (store.state.device.mode === 'signal') {
      location.hash = '#/dashboard';
      return;
    }
    busy = true;
    render(store.state);
    BCI.hardware.startSignalStream().then((ok) => {
      busy = false;
      if (ok) {
        // unlock the other screens before moving, or the router would send the user straight back here
        store.set('flow', { continued: true });
        location.hash = '#/dashboard';
      }
      else render(store.state);
    });
  }

  function onRecheck() {
    if (busy) return;
    busy = true;
    render(store.state);
    BCI.hardware.startContactCheck().then(() => {
      busy = false;
      render(store.state);
    });
  }

  function init() {
    const root = $('#view-contact');
    if (!root) return;

    refs.status = $('[data-contact-status]', root);
    refs.summary = $('[data-contact-summary]', root);
    refs.continueBtn = $('[data-contact-continue]', root);
    refs.recheckBtn = $('[data-contact-recheck]', root);

    $$('[data-contact-card]', root).forEach((card) => {
      cards[card.dataset.contactCard] = {
        light: $('[data-contact-light]', card),
        value: $('[data-contact-value]', card),
        label: $('[data-contact-label]', card),
      };
    });

    refs.continueBtn.addEventListener('click', onContinue);
    refs.recheckBtn.addEventListener('click', onRecheck);

    store.subscribe(render);
    render(store.state);
  }

  BCI.contact = { init, levelFor };
})(window.BCI = window.BCI || {});
