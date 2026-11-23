/* Application state shared by every screen.
 *
 * The dashboard, mapping and calibration views only read from this store and
 * call engine actions; they never own device or controller state themselves.
 * Saved settings (mappings + confidence threshold) persist in localStorage.
 */
(function (BCI) {
  'use strict';

  const { CONFIG, CLASSES, COMMANDS, DEFAULT_MAPPINGS } = BCI;
  const STORAGE_KEY = 'eeg-controller.settings.v1';
  const MAX_LOG_ENTRIES = 60;

  const listeners = new Set();
  let logSeq = 0;

  function defaultSettings() {
    return {
      mappings: JSON.parse(JSON.stringify(DEFAULT_MAPPINGS)),
      threshold: CONFIG.defaultThreshold,
    };
  }

  // Accepts untrusted/old stored data and returns a valid settings object.
  // Unknown classes or commands are ignored, so renaming a class never breaks the app.
  function sanitize(raw) {
    const settings = defaultSettings();
    if (!raw || typeof raw !== 'object') return settings;

    const commandIds = COMMANDS.map((c) => c.id);
    CLASSES.forEach((cls) => {
      const saved = raw.mappings && raw.mappings[cls.id];
      if (saved && commandIds.includes(saved.command)) {
        settings.mappings[cls.id] = { command: saved.command, enabled: saved.enabled !== false };
      }
    });

    if (typeof raw.threshold === 'number' && isFinite(raw.threshold)) {
      const clamped = Math.min(CONFIG.thresholdMax, Math.max(CONFIG.thresholdMin, raw.threshold));
      settings.threshold = Number(clamped.toFixed(2));
    }
    return settings;
  }

  function loadSettings() {
    try {
      return sanitize(JSON.parse(localStorage.getItem(STORAGE_KEY)));
    } catch (err) {
      return defaultSettings();
    }
  }

  function persist(settings) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
    } catch (err) {
      // Storage can be blocked (private mode, file policies). Settings stay in memory.
    }
  }

  const state = {
    settings: loadSettings(),
    device: {
      status: 'disconnected',                        // disconnected | connecting | connected
      qualityLabels: CONFIG.channels.map(() => null), // per channel from the bridge: "good", "noisy" or "flat"; null = no reading
      resistance: null,                              // ohms per channel, e.g. { O1: 210000, O2: null, ... }; null = no reading
      mode: 'contact',                               // contact (electrode check, no signal) | signal (streaming)
      battery: null,                                 // headband battery in percent, null until reported
    },
    controller: { running: false, startedAt: null, awaitingDiscard: false },   // awaitingDiscard: backend has a stopped session
    prediction: null,                                // latest prediction, see engine.js
    // attention and relaxation from the Emotions library. seq changes on each new estimate; at is when it arrived
    mental: { seq: 0, at: null, attention: null, relaxation: null, attentionRel: null, relaxationRel: null,
              calibrated: false, calibrationPercent: 0, artifact: false, bands: null, calibrationRequested: false },
    flow: { continued: false },                      // true once "Continue to dashboard" has been pressed (or the signal was already streaming)
    artifact: { label: null, active: false, at: null, seq: 0 },   // artifact the headset detected (blink, movement, jaw): active while it's on; at = when it last started
    calibration: {
      status: 'idle',                                // idle | running | complete
      stepIndex: 0,
      stepProgress: 0,                               // 0-1 within the current class
      results: null,
    },
    log: [],
  };

  function emit() {
    listeners.forEach((fn) => fn(state));
  }

  BCI.store = {
    state,

    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },

    // Shallow-merge values into a top-level section such as 'device' or 'controller'.
    set(section, values) {
      Object.assign(state[section], values);
      emit();
    },

    setPrediction(prediction) {
      state.prediction = prediction;
      emit();
    },

    // Saves mappings and threshold, which the engine reads on every prediction.
    saveSettings(settings) {
      state.settings = sanitize(settings);
      persist(state.settings);
      emit();
    },

    resetSettings() {
      state.settings = defaultSettings();
      persist(state.settings);
      emit();
    },

    log(type, message) {
      state.log.unshift({ id: ++logSeq, at: Date.now(), type, message });
      if (state.log.length > MAX_LOG_ENTRIES) state.log.length = MAX_LOG_ENTRIES;
      emit();
    },

    clearLog() {
      state.log = [];
      emit();
    },
  };
})(window.BCI = window.BCI || {});
