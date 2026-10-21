/* Signal quality indicator (dashboard card).
 *
 * Self-contained and read-only: it subscribes to the shared store and renders
 * an overall Good / Fair / Poor status, a five-segment strength meter, a
 * warning while the signal is poor, and a tooltip explaining what signal
 * quality means for classification. It never writes to the store and owns no
 * timers, so it cannot affect the engine, chart or any other card.
 *
 * The score is the mean of the per-electrode contact scores in
 * `state.device.quality`, which the engine simulates once per second (see
 * engine.js). The card is labelled "Simulated" for that reason; app.js swaps
 * the label when the EEG bridge supplies real headband quality instead.
 */
(function (BCI) {
  'use strict';

  const { $, $$ } = BCI.ui;
  const store = BCI.store;

  const SEGMENTS = 5;

  // Cut-offs shared with the per-channel rows in the device card.
  const GOOD_MIN = 80;
  const FAIR_MIN = 60;

  const LEVELS = {
    good: {
      label: 'Good',
      note: 'Strong electrode contact. Classifications are as reliable as the model allows.',
    },
    fair: {
      label: 'Fair',
      note: 'Usable, but noise is creeping in. Expect lower confidence and occasional misreads.',
    },
    poor: {
      label: 'Poor',
      note: 'Electrode contact is weak. Predictions should not be trusted until it improves.',
    },
  };

  const refs = {};
  let lastLevel;
  let lastScore;

  /** 'good' | 'fair' | 'poor' for a 0-100 contact score. */
  function levelFor(score) {
    if (typeof score !== 'number' || !isFinite(score)) return null;
    if (score >= GOOD_MIN) return 'good';
    if (score >= FAIR_MIN) return 'fair';
    return 'poor';
  }

  /** Overall 0-100 score for the headset, or null when there is no signal. */
  function scoreFor(state) {
    const { status, quality } = state.device;
    if (status !== 'connected' || !quality.length) return null;
    return quality.reduce((a, b) => a + b, 0) / quality.length;
  }

  function renderStrength(score, level) {
    // 0 bars with no signal, otherwise at least one so the meter reads as live.
    const filled = score === null ? 0 : Math.min(SEGMENTS, Math.max(1, Math.ceil(score / (100 / SEGMENTS))));
    refs.bars.forEach((bar, i) => {
      const on = i < filled;
      bar.className = `sq-bar${on ? ` is-on tone-${level}` : ''}`;
    });
    refs.strength.setAttribute(
      'aria-label',
      score === null
        ? 'Signal strength: no signal'
        : `Signal strength: ${filled} of ${SEGMENTS} bars, ${LEVELS[level].label.toLowerCase()}`
    );
  }

  function render(state) {
    const score = scoreFor(state);
    const level = levelFor(score);
    const rounded = score === null ? null : Math.round(score);

    // Only touch the live region when the reading actually changes, so the
    // per-second quality ticks do not spam assistive technology.
    if (level !== lastLevel) {
      refs.level.textContent = level ? LEVELS[level].label : 'No signal';
      refs.note.textContent = level
        ? LEVELS[level].note
        : 'Connect the headset to measure electrode contact.';
      refs.dot.className = `sq-dot${level ? ` tone-${level}` : ''}`;
      refs.card.classList.toggle('is-poor', level === 'poor');
      refs.warning.hidden = level !== 'poor';
      lastLevel = level;
    }

    if (rounded !== lastScore) {
      refs.score.textContent = rounded === null ? '—' : `${rounded}%`;
      lastScore = rounded;
    }

    renderStrength(score, level);
  }

  // Hover and keyboard focus are handled in CSS; this adds click/tap toggling
  // and dismissal, which CSS alone cannot do.
  function initTooltip(root) {
    const tip = $('[data-sq-tooltip]', root);
    if (!tip) return;
    const button = $('.tooltip__btn', tip);

    button.addEventListener('click', (event) => {
      event.stopPropagation();
      tip.classList.toggle('is-open');
      button.setAttribute('aria-expanded', String(tip.classList.contains('is-open')));
    });

    document.addEventListener('click', (event) => {
      if (!tip.contains(event.target)) close();
    });

    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') close();
    });

    function close() {
      if (!tip.classList.contains('is-open')) return;
      tip.classList.remove('is-open');
      button.setAttribute('aria-expanded', 'false');
    }
  }

  function init() {
    const card = $('[data-signal-quality]');
    if (!card) return;

    refs.card = card;
    refs.dot = $('[data-sq-dot]', card);
    refs.level = $('[data-sq-level]', card);
    refs.note = $('[data-sq-note]', card);
    refs.score = $('[data-sq-score]', card);
    refs.strength = $('[data-sq-strength]', card);

    refs.strength.innerHTML = Array.from(
      { length: SEGMENTS },
      (_, i) => `<span class="sq-bar" style="height:${40 + i * 15}%"></span>`
    ).join('');
    refs.bars = $$('.sq-bar', refs.strength);

    refs.warning = $('[data-sq-warning]', card);

    initTooltip(card);

    store.subscribe(render);
    render(store.state);
  }

  BCI.signalQuality = { init, levelFor, scoreFor, LEVELS };
})(window.BCI = window.BCI || {});
