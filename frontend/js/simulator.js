/* Synthetic data generators used in place of a real headset and model.
 *
 * These produce plausible-looking signals for the UI only. They do not reflect
 * any real brain activity, and the classifier output is random.
 */
(function (BCI) {
  'use strict';

  const { CLASSES } = BCI;
  const TAU = Math.PI * 2;
  const BLINK_DURATION_SEC = 0.4;

  // EEG source: band-limited rhythms (delta, theta, alpha, beta) plus low-passed
  // noise and occasional eye-blink artifacts on the frontal channels (first two).
  // Returns a sampler: sample(tSeconds, noiseLevel) -> array of µV values per channel.
  // noiseLevel 1 is a clean contact; higher values mean poorer electrode contact.
  BCI.createEEGSource = function (channelCount) {
    const bands = [
      { hz: 2.3,  amp: 12, modulated: false }, // delta
      { hz: 6.1,  amp: 8,  modulated: false }, // theta
      { hz: 10.2, amp: 16, modulated: true },  // alpha, waxes and wanes
      { hz: 22.5, amp: 4,  modulated: false }, // beta
    ];

    const channels = Array.from({ length: channelCount }, () => ({
      phases: bands.map(() => Math.random() * TAU),
      noise: 0,
      gain: 0.85 + Math.random() * 0.3,
    }));

    let blinkStart = -1;
    let nextBlinkAt = 3 + Math.random() * 4;

    return function sample(t, noiseLevel) {
      if (t >= nextBlinkAt) {
        blinkStart = t;
        nextBlinkAt = t + 4 + Math.random() * 8;
      }
      const blinkT = t - blinkStart;
      const blinking = blinkStart >= 0 && blinkT < BLINK_DURATION_SEC;
      const envelope = 0.55 + 0.45 * Math.sin(TAU * 0.07 * t);

      return channels.map((ch, i) => {
        let v = 0;
        bands.forEach((band, k) => {
          const scale = band.modulated ? envelope : 1;
          v += band.amp * scale * Math.sin(TAU * band.hz * t + ch.phases[k]);
        });
        ch.noise = 0.9 * ch.noise + (Math.random() - 0.5) * 3.2;
        v = v * ch.gain + ch.noise * noiseLevel;
        if (blinking && i < 2) v += 90 * Math.sin((Math.PI * blinkT) / BLINK_DURATION_SEC);
        return v;
      });
    };
  };

  // Simulated classifier. Outputs one prediction per call with a probability for
  // every class. Two behaviours make the stream feel realistic:
  //  - sticky: the previous class is slightly more likely to repeat
  //  - quality: poorer signal quality flattens the distribution, so confidence drops
  // The reported confidence is the probability of the chosen class. It is NOT a
  // measure of real model accuracy.
  BCI.createClassifier = function () {
    let previous = CLASSES[0].id;

    return function predict(signalQuality) {
      const quality = Math.min(1, Math.max(0.3, signalQuality / 100));
      const weights = CLASSES.map((c) => (c.id === previous ? 2.2 : 1));
      const totalWeight = weights.reduce((a, b) => a + b, 0);

      let roll = Math.random() * totalWeight;
      let target = CLASSES[0].id;
      for (let i = 0; i < CLASSES.length; i++) {
        roll -= weights[i];
        if (roll <= 0) {
          target = CLASSES[i].id;
          break;
        }
      }

      const boost = (0.5 + 2.0 * quality) * (0.6 + Math.random() * 0.8);
      const raw = CLASSES.map((c) => (c.id === target ? boost : Math.random() * 0.6));
      const sum = raw.reduce((a, b) => a + b, 0);
      const probabilities = {};
      let topIndex = 0;
      CLASSES.forEach((c, i) => {
        probabilities[c.id] = raw[i] / sum;
        if (raw[i] > raw[topIndex]) topIndex = i;
      });

      const classId = CLASSES[topIndex].id;
      previous = classId;
      return { classId, confidence: probabilities[classId], probabilities };
    };
  };
})(window.BCI = window.BCI || {});
