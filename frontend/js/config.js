/* Central configuration for the EEG controller prototype.
 *
 * Classes, commands and default mappings live here so they can be changed in
 * one place without touching the dashboard, mapping or calibration screens.
 * Everything is exposed on the shared `window.BCI` namespace so the app works
 * when index.html is opened directly from disk (no bundler or server needed).
 */
(function (BCI) {
  'use strict';

  BCI.CONFIG = Object.freeze({
    sampleRate: 250,             // Hz (BrainBit 2 sample rate)
    displayWindowSec: 4,         // seconds of EEG shown on the chart
    displayRangeUv: 80,          // chart y-axis spans +/- this many microvolts
    channels: ['O1', 'O2', 'T3', 'T4'],
    predictionIntervalMs: 1800,  // how often the classifier emits a prediction
    calibrationStepSec: 4,       // duration of each class during calibration
    highConfidence: 0.85,        // at or above this a prediction is "high"
    thresholdMin: 0.5,
    thresholdMax: 0.95,
    thresholdStep: 0.05,
    defaultThreshold: 0.7,
    // Electrode contact (resistance in ohms). PLACEHOLDER values, to be checked on a real headset.
    // At or below goodMaxOhm is green, up to fairMaxOhm is amber, above that is red.
    contact: { goodMaxOhm: 500000, fairMaxOhm: 1000000 },
  });

  // Dev mode: add ?dev to the address to open every screen without the electrode check or a headset.
  // The backend still runs, so the games can be started and played with the keyboard.
  BCI.DEV_MODE = /[?&]dev(=|&|$)/.test(location.search);

  // EEG classes the model can output. Add or rename entries here to change
  // what the classifier, dashboard, mapping screen and calibration use.
  BCI.CLASSES = Object.freeze([
    { id: 'neutral',  label: 'Neutral',  icon: '◯', hint: 'Relaxed, no intended movement', prompt: 'Relax and stay still. Let your mind wander.' },
    { id: 'left',     label: 'Left',     icon: '←', hint: 'Imagined left movement',        prompt: 'Imagine moving your left hand.' },
    { id: 'right',    label: 'Right',    icon: '→', hint: 'Imagined right movement',       prompt: 'Imagine moving your right hand.' },
    { id: 'forward',  label: 'Forward',  icon: '↑', hint: 'Imagined forward movement',     prompt: 'Imagine pushing forward with both hands.' },
    { id: 'backward', label: 'Backward', icon: '↓', hint: 'Imagined backward movement',    prompt: 'Imagine pulling backward with both hands.' },
  ]);

  // Digital commands a classification can be mapped to.
  BCI.COMMANDS = Object.freeze([
    { id: 'none',       label: 'No Action',   icon: '∅' },
    { id: 'ArrowLeft',  label: 'Left Arrow',  icon: '←' },
    { id: 'ArrowRight', label: 'Right Arrow', icon: '→' },
    { id: 'ArrowUp',    label: 'Up Arrow',    icon: '↑' },
    { id: 'ArrowDown',  label: 'Down Arrow',  icon: '↓' },
    { id: 'Space',      label: 'Space',       icon: '␣' },
    { id: 'Enter',      label: 'Enter',       icon: '↵' },
  ]);

  BCI.DEFAULT_MAPPINGS = Object.freeze({
    neutral:  { command: 'none',       enabled: true },
    left:     { command: 'ArrowLeft',  enabled: true },
    right:    { command: 'ArrowRight', enabled: true },
    forward:  { command: 'ArrowUp',    enabled: true },
    backward: { command: 'ArrowDown',  enabled: true },
  });

  BCI.classById = (id) => BCI.CLASSES.find((c) => c.id === id);
  BCI.commandById = (id) => BCI.COMMANDS.find((c) => c.id === id);

  // 'low' means the prediction is below the threshold and cannot trigger a command.
  BCI.confidenceLevel = function (confidence, threshold) {
    if (confidence < threshold) return 'low';
    if (confidence >= BCI.CONFIG.highConfidence) return 'high';
    return 'medium';
  };
})(window.BCI = window.BCI || {});
