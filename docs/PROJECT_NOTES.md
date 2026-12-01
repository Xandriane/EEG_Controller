# EEG Controller: project notes

Working notes for the BrainBit 2 controller. This is a draft written mid-development (last updated 2026-11-24). The numbers in it come from limited testing, and the decisions can change.

## 1. What the system does

A BrainBit 2 headband streams four channels (O1, O2, T3, T4) to a laptop. From that stream the system provides:

- an electrode contact check (resistance per electrode),
- a live EEG chart and a per-channel signal check (good, noisy or flat),
- an artifact flag (blinks, movement, jaw) that drives the games,
- attention and relaxation estimates, with a per-band breakdown, from the Emotions library,
- headband battery level,
- games controlled by blinks and by attention or relaxation.

## 2. Architecture

```
BrainBit 2 headband
   |  (neurosdk SDK, Bluetooth)
   v
backend/  (FastAPI, uvicorn, port 8001)
   |-- brainbit/             reads the headband, filters, runs the artifact check and the Emotions library
   |-- controllers/headset_service.py   the headset service: sends the headband's data on, takes its commands
   |-- /ws/stream  -> browsers (dashboard)
   |-- /ws/games   -> pygame games
   |-- REST: /status, /session/*, /headset/*, /mental/calibrate(/cancel), /games
   v
frontend/  (static files, served on port 8000)   dashboard, contact check, games page
games/     (pygame programs, started by the backend with --eeg)
```

The headset service (`backend/controllers/headset_service.py`) runs as a background task in the backend. It sends the headband's data to the handlers in the same class, which check each value, update the headset model, and pass it on to browsers and games. The message types are `headset_status`, `headset_mode`, `signal_quality`, `eeg_samples`, `resistance`, `mental_state`, `artifact_event`, `battery`, `activity_log` and `error`. The games receive `artifact_event` and `levels`.

Before the merge, the headset ran in a separate bridge process (`data-collection/eeg_app_bridge.py`) that talked to the backend over a websocket. It was merged into the backend, and the fake test tools that fed that websocket were removed.

### Files

| Area | Files |
|---|---|
| Headset | `backend/brainbit/*.py` (driver, signal processing, Emotions library, raw recording), `backend/controllers/headset_service.py` |
| Backend | `backend/main.py`, `backend/controllers/*.py`, `backend/models/*.py`, `backend/views/frontend_messages.py` |
| Dashboard | `frontend/index.html`, `frontend/js/*.js` (`hardware.js` receives messages, `store.js` holds state, `mental.js` is the focus card), `frontend/css/*.css` |
| Games | `games/controls.py` (button input, the EEG client, window scaling), `games/*.py` (one file per game) |
| Reference | `ML-pipeline/` (analysis scripts, tracked; its `data/` folder holds earlier recordings and is git-ignored; see section 9) |

## 3. Running it

Dependencies: install `requirements.txt` at the repo root. It pins fastapi, uvicorn, websockets, numpy and pygame, and the headset packages: `pyneurosdk2` (BrainBit SDK, 1.0.15) and `pyem_st_artifacts` (Emotions library, 1.0.8).

Start in this order:

1. Backend: `cd backend && uvicorn main:app --host 127.0.0.1 --port 8001`. The headset connects from inside the backend. Options, set as environment variables: `EEG_HEADSET=off` runs without a headband, and `EEG_RECORD_RAW=1` saves the raw input to `data-collection/raw_recordings/` for offline replay (this replaces the old `--record-raw` flag of the bridge).
2. Frontend: `cd frontend && python3 -m http.server 8000`, then open `http://127.0.0.1:8000`.
3. Electrode Contact Quality page: wait for all four electrodes to show good or fair, then press Continue to dashboard. That starts the signal.
4. Dashboard: press Calibrate for the focus card. Sit still with eyes open for about 35 seconds.

The backend only accepts browser and game connections from this computer.

**Dev mode.** Add `?dev` to the frontend address (for example `http://127.0.0.1:8000/?dev`) to open every screen without the electrode check or a headset. The backend still has to be running. Games are started from the Games page and played with the keyboard, as usual. Live EEG, electrode readings and calibration still need the headset, because the backend refuses calibration until the signal is streaming. An orange banner shows while dev mode is on. Remove `?dev` from the address to leave it. The flag is read in `frontend/js/config.js` (`BCI.DEV_MODE`), and the gate is skipped in `frontend/js/app.js`.

Games: start from the Games page, or run `python games/<game>.py --eeg` from the `games/` folder. Without `--eeg`, the spacebar (and the arrow keys for the simulated levels) stands in for the headset. Escape quits any game. Games run fullscreen unless `--windowed` is given.

## 4. Decisions and the reasons for them

**Contact check.** Resistance is measured first, and the signal only starts after the person presses Continue. The electrode labels follow the SDK's order, `SDK_CHANNEL_ORDER = ["O2", "T3", "T4", "O1"]`, found by touch testing. Resistance under about 500 kΩ shows good, under 1 MΩ fair, and above that poor.

**Channel signal labels.** The headset service still labels each channel good, noisy or flat, but the dashboard no longer shows them. Noisy follows the artifact threshold, so the label turned amber whenever the artifact detector fired. That made it a poor signal-quality indicator. Electrode contact is the resistance measured on the Electrode Contact Quality page, which is only measured in contact mode. The battery is shown in the header.

**Artifact Detector.** The artifact light is in the header, next to an "Artifact Detector" pill. It lights amber while the headset reports an artifact. The artifact pill is the leftmost item on the header's right side. The Active Command card has been removed.

**Dashboard layout.** The dashboard has the live EEG chart with the channel signal strip, the focus card, and the Activity log at the bottom. These were removed: the headset card (its battery is in the header), the Controller card, the header's Controller pill, the Setup Progress checklist, the Classification and Prediction confidence cards, the Command Mapping and Calibration pages and the dashboard's Calibrate button. The classifier pieces could not work without a classifier, and the focus calibration on the Focus card covers calibration. The backend connects the headset on its own, so there is no Connect button.

**Recording.** The header has a Start recording button to the left of Light mode. It needs a connected headset. Stop recording ends the session and opens a dialog: Keep saves it, and Discard throws it away. Closing the dialog leaves the recording pending, and the button then reads Review recording. A saved recording is a CSV file in `data-collection/raw_recordings/` named `session_<time>.csv`, with columns `time_s,O1,O2,T3,T4`. The values are the filtered microvolts the chart shows, at 250 Hz, with time taken from the sample count. It does not include artifact flags, focus values or raw unfiltered samples. This is a different layout from the `--record-raw` files, which hold volts before filtering.

**Disconnect.** The headset service watches for the headband going silent. In signal mode, 3 s without samples counts as lost (for example, a battery removed or the headband out of range). The headset service then marks the headset as disconnected, which the dashboard shows, and scans for the headband again. The dashboard shows a dialog asking the user to reconnect, and its button goes to the Electrode Contact Quality page. The header's headset pill is red while the headset is disconnected. In contact mode, 1.5 s without a resistance reading counts as lost (`CONTACT_SILENT_SEC`). The SDK doesn't document how often it sends resistance readings, so this threshold is a guess, and a short one risks false losses if readings arrive less often than that. If the contact page flips to disconnected while the headset is still on, the threshold or the test needs changing. The author has tested disconnect handling on a BrainBit 2, and with a few volunteers. If the backend itself stops or restarts, the page checks `/status` every 2 s (`RETRY_MS` in `frontend/js/hardware.js`) and reconnects without a reload.

**Artifact detector (for dashboard and games).** One detector, used by both. It looks at peak-to-peak amplitude over 0.25 s on the band-passed (1–40 Hz) signal. A window above 300 µV counts as an artifact. A new artifact is sent once, with a 0.3 s refractory period, and the artifact is held as active for 0.5 s after the signal clears. The 300 µV threshold was chosen by the user from testing. Earlier, a separate press detector was rejected in favour of this one.

**Battery.** Read from the SDK's battery callback and `batt_power`. The value is taken to be a percentage, and this has not been checked against a headset reading.

**Emotions library settings.**
- Calibration length: 30 s of clean signal (the library counts only clean windows, so it takes longer in wall-clock time when there are artifacts).
- `skip_wins_after_artifact = 10`. Tests with 3 made no meaningful difference.
- `spect_art_by_totalp = True`. This made the live recording calibrate; see section 5.
- Input gain of 3 (`LIBRARY_INPUT_GAIN`), applied only to the library's input. The chart and the games receive the unscaled signal.
- Output every 0.5 s.

**Game sounds.** The sound files are in `games/audio/`, and `games/sounds.py` loads them with pygame's mixer. Background music uses pygame's music player, which streams one track alongside the sound effects. Sounds can overlap, since each play starts a new copy on a free channel (16 channels are set aside). If there is no audio device, or a file is missing, the game carries on silently.
- `start.wav` plays when Balloon Pop! starts, and on each restart. In Flappy Bird it plays only when a star is collected. The Relaxation Tree has no start sound.
- Wall Dodge has no start sound. Its background music is `synthwave.mp3`, looping from each start and restart. It stops on a crash, and `pop.wav` plays then. `synthwave.mp3` was acquired from pixabay.com as a royalty-free, copyright-free asset.
- `pop.wav` plays when the balloon bursts in Balloon Pop!, and when Wall Dodge is crashed.
- Audio credits: all `.wav` sound effects (`start.wav`, `pop.wav`, `jump.wav`, `flappy_crash.wav`, `synth.wav`) were made with jsfxr (sfxr.me), an 8-bit sound generator. All `.mp3` files (`forest.mp3`, `synthwave.mp3`, `balloon_inflate.mp3`, `balloon_deflate.mp3`, `circus.mp3`, `clown_start.mp3`, `clown_end.mp3`) are from pixabay.com, royalty-free and copyright-free, unless stated otherwise.
- In Balloon Pop!, `balloon_inflate.mp3` loops only while the balloon grows faster than 1 size unit per second (`inflate_sound_min_rate`). `balloon_deflate.mp3` loops while it shrinks, and stops at its smallest size. Silence is used when the balloon is still, not started, or popped.
- In Flappy Bird, `jump.wav` plays on every flap, including the first flap that starts the game. `flappy_crash.wav` plays when the bird loses.
- In Flappy Bird, a blink on the game-over screen restarts straight into play, with no start screen. After a crash, a blink is ignored for 2 s (`RESTART_GUARD_MS`), so one artifact burst right after a crash can't restart the game.
- Flappy Bird stars: half of the new pipes bring a star, placed halfway to the next pipe at a random height. Stars drift with the pipes, and flying through one collects it. The top-right counter shows the stars collected in this attempt, and it resets on restart. The game-over screen shows the stars and the pipes passed, each with its best for the session (`best_stars` and `best`).
- In the Relaxation Tree, `forest.mp3` loops from the blink start, and its volume rises from -30 dB below full at 0% relaxation to full at 100%. The scale is in decibels, so each step sounds about as big as the last. It stops when the session ends. `balloon_inflate.mp3` and `balloon_deflate.mp3` were acquired from pixabay.com as royalty-free, copyright-free assets.

**Games page order.** Wall Dodge, Balloon Pop!, Flappy Bird, Relaxation Tree, Simon, Juggling Around!, Calm Down!. The thumbnails are in `frontend/images/`.

**Calm Down!** (`games/calm_down.py`, id `calm_down`). A side-scrolling walk driven by relative relaxation, smoothed with an EMA (`SMOOTHING_ALPHA`). A blink starts it, then a 6 s baseline (`BASELINE_SECONDS`) sets a personal calm threshold 4 points below the player's average (`BASELINE_MARGIN`), clamped to 25–80. At or above the threshold the walk moves at full speed and scores 16 points per second. Below it the walk slows to 22% (`DISTRESSED_SPEED_MULT`) and scores 3 per second. It never stops or resets. Regaining calm after a dip earns 60 points (`RECOVERY_BONUS`). The walk has four stages by distance (Mild, Moderate, Chaotic, Absurd), and street events (dogs, horns, parades, a zoo animal, a UFO) come faster in each one. They are visual and audio only and don't change the reading. Staying below the threshold for 9 s down to 6 s, by stage (`MELTDOWN_AFTER`), starts a meltdown: a dive-bombing bird, a flock, or a UFO that drops the player 350 units back within the stage, with a points penalty and a flashing "CALM DOWN" (2 flashes per second, under the WCAG 2.3.1 limit). The walk ends at `WALK_DISTANCE`, and the summary shows score, average calm, longest calm streak, average recovery time and meltdowns. A blink (or R) walks again after a 2 s guard. Without `--eeg`, UP and DOWN set the simulated reading. `-` and `=` change the volume. The event sounds are synthesized in the game. The only sound file is `calm_down_voice.wav`, a recording played slowed down for the meltdown voice.

**Juggling Around!** (`games/juggling_around.py`). A clown juggles one more ball each time attention stays in the range for the next ball for 4 s in a row: each ball needs attention at or above its threshold, and the seven thresholds are spread evenly from 0 to 75% with no upper limit (1 ball 0%, 2 balls 12.5%, ... 7 balls 75%). Leaving the range restarts the 4 s. The balls only go up; nothing drops them. A blink starts the game, and after 7 balls a blink (or R) starts again, after a 2 s guard. The start panel says to keep attention in the green range (the shaded part of the bar) for 4 seconds. The clown has blue makeup triangles above and below each eye. The background is a circus tent: a lit centre stage behind the clown, with red curtains pulled back and a gold valance and fringe. On start, `clown_start.mp3` plays, then `circus.mp3` plays once. After that, 0.5 s of quiet, then `clown_interlude.mp3`, then `circus.mp3` again, and so on. At 7 balls, `clown_end.mp3` plays. The clown's arms bend at the elbow, and they catch and release each ball, with a slightly deeper bend during the catch. The juggling runs on a beat schedule (`Schedule` in `games/juggling_around.py`). Each beat has exactly one catch, in alternating hands. Every throw is an odd number of beats, so it crosses hands. An odd ball count throws the same height every time. An even count alternates between count + 1 and count - 1 beats, so even counts cross hands too, with tall and low throws. A throw's arc height grows with its length (`PEAK_PER_BEAT`). When the level goes up, the new ball enters from the side of the screen into the first free catch slot. The schedule was checked: one catch per beat, hands alternate, every throw crosses, and the ball count matches. The arms stay down until the first ball lands. The first ball arcs in from the side of the screen in half a beat (`ENTRY_BEATS`). On the seventh ball the circus keeps playing as it is, the clown juggles for 4 s, throws all seven balls onto the stage at once (`THROW_AT_MS`), each falling in 550 ms (`TOSS_MS`), raises both hands (`RAISE_AT_MS`), and then `clown_end.mp3` plays. Restarting waits until the clip has finished. The torso sits on the stage line. Each ball speeds the juggling up by 15% (`SPEED_UP_PER_BALL`). Its thumbnail is `frontend/images/circus.png`.

**Simon's Music School** (`games/simon.py`, id `simon`). A rhythm game. Each round opens with a count of four beats. Simon plays a bar of notes on a staff while a playhead sweeps across it once, and each note shows as it sounds (`ding.mp3`). Then another count of four, and your turn: the same staff and sweep, with Simon's notes still showing. You blink where the notes were. A blink counts if it's within 150 ms of its note (`TOLERANCE_MS`). Points depend on how close it was (`POINT_TIERS`): within 25 ms scores 50 (perfect), within 75 ms 40 (good), within 100 ms 30 (okay), within 150 ms 20 (bad). A bad blink also counts as half a miss (`BAD_MISS_WEIGHT`), so five bad blinks end the game. Nothing repeats, and a miss doesn't end the game. At the end of a pass, each red miss (a blink that didn't count) cancels the unmatched note closest to it. Each red miss counts toward the total as soon as it happens, and the notes left over count at the end. The next round is a new pattern, from 3 notes up to 12. Notes are at least 500 ms apart (`MIN_NOTE_GAP_MS`), so each one can be blinked on its own. The bar grows to fit the notes: one bar holds up to four. A quiet metronome (`metronome.mp3`) runs through the rounds. A blink up to 75 ms before the measure begins still counts (`PRE_BLINK_MS`), so a slightly early first note registers. Each note gets a timing label above it that fades within 0.6 s (`POPUP_MS`): perfect, good, okay, bad, or miss. A miss is red and shakes. A blink that doesn't count gets a miss label right where it landed, straight away. The bottom text is gone. Simon's notes ring with `ding.mp3`. A counted blink rings the ding if it's within 100 ms, up to okay (`DING_WINDOW_MS`), and a blink that doesn't count is silent.

**Game instructions.** Each game opens with a panel that says how to play it, in `games/controls.py` (`StartScreen`). The text is in each game's file as `INSTRUCTIONS`. A blink (or SPACE) is ignored for 4 s (`INTRO_BUFFER_MS`) while the panel is up, so the player can read it and look at the game first. A bar fills during that time, and then the start prompt appears. The panel appears only on the first start. Restarts after a game over keep their own 2 s cooldown. The panel's text is Arial (`PANEL_FONT_NAMES`), with pygame's default as a fallback. In Relaxation Tree it is drawn in front of the tall background trees and behind the nearer ones.

**Wall Dodge** (`games/wall_dodge.py`). Walls come down a tunnel. A blink dodges the next wall, and timing matters: a blink while the wall is still too far away is a misfire. A misfire locks the button for `MISFIRE_LOCK` (1.0 s), plus `MISFIRE_STEP` (0.4 s) for each misfire before it. The start panel says so. After a crash, a blink is ignored for `RESTART_DELAY` (2 s).

**Game calibration popup.** Games that use attention or relaxation (Balloon Pop!, Relaxation Tree, Juggling Around!, Calm Down!) show a box in the middle of the screen until the dashboard calibration is done, using `draw_calibration_popup` in `games/controls.py`.

**Game levels.** The games receive relative attention and relative relaxation only after calibration. Each is clamped to 0–100 and scaled so that 70 raw maps to 100 (`GAME_LEVEL_PEAK`). The scale comes from one calibrated session, where the 99th percentile of relative attention was about 73 and of relative relaxation about 52. The artifact flag is sent with the levels. The games do not pause during an artifact. The library holds its last value while the flag is on, and the games keep running from that value. Only a missing or stale reading stops them. The dashboard shows raw values, not scaled ones.

**Dashboard focus card.** Attention, relaxation and the band shares are hidden until calibration finishes. Recalibrating resets the progress to zero, and Cancel drops the baseline. The trend chart holds only values from a finished calibration.

**Relaxation Tree.** Twelve background trees, placed once with a fixed seed, fill the space either side of the main tree. Eight taller trees, up to 255 px (50% taller than the tallest of the twelve), stand further back and are drawn first. Below 30% relaxation, white noise plays (`NOISE_LOUDEST`), fading out by 30% (`NOISE_GONE_AT`) as the forest sound grows. The tree grows at a rate set by relative relaxation (0% stands still, 100% grows at the maximum rate, about 33 s to full height). It never shrinks. It starts on a blink. After a session ends, a blink (or R) starts a new one, once a 2 s guard has passed. R restarts at any time, mid-session as well, and goes back to the blink prompt. It keeps growing from the last known relaxation during an artifact. A session lasts 60 s of active time or ends when the tree is fully grown.

**Balloon Pop!** (`games/balloon_pop.py`). Attention blows the balloon up, and low attention lets it leak out slowly. Above 15% attention the balloon inflates, with the rate rising linearly from 0 at 15% to 25 size units per second at the cap. At 15% or below it deflates, and the rate rises linearly from 0 at 15% to 4 units per second at 0%. Max deflation is therefore about six times slower than max inflation. Inflation is capped at the peak of focus: attention above it inflates no faster than at the peak. The game levels already put a raw focus of 70 at 100 (`GAME_LEVEL_PEAK`), so the cap is `attention_cap = 100` on the game's scale. The raw focus of 70 is the peak, so the cap matches the peak of focus. It pops at size 100, and the game counts pops. During an artifact it keeps the last known attention. A blink starts the game and restarts it after a pop, with blinks ignored for 2 s after the pop (`restart_guard_ms`). The UP and DOWN arrow keys set attention at any time, for testing without the headset. While one is held, it overrides the headset reading.

**Raw recording.** `EEG_RECORD_RAW=1` (the old `--record-raw` flag) writes the headset's input (volts, before filtering) to a CSV in the same layout as the older recordings in `ML-pipeline/data/`, so a session can be replayed through the library exactly. The session recording in the app is not suitable for this: it stores the filtered microvolts shown on the chart, which the library never sees.

## 5. Calibration investigation (summary)

**Symptom.** Calibration often stalled between 0% and 25%. In some earlier runs, relative attention read 150%.

**What we found.**
- The library's progress only counts windows its own artifact check calls clean. Artifact stretches therefore pause the calibration, and the 30 s target is clean time, not wall-clock time.
- The library's artifact flag was on for most of many recordings, while our 300 µV detector flagged far less. The two checks disagree.
- The SDK has no artifact-removal call. Its hardware filters handle drift and mains noise only, and the accelerometer can't detect blinks. The library's internal filters are already on by default.
- Things that made no real difference: lowering the skip count from 10 to 3, removing each channel's DC offset, and monopolar input.
- Input gain changes which windows get flagged, and the effect varies by recording. Gain 3 or 10 cleared the flags on some recordings and created them on others. Setting `spect_art_by_totalp=True` helped some recordings and hurt others. The total-power border values we tried were rejected by the library.

**What we did.** We used gain 3 with `spect_art_by_totalp=True`. On the live session recorded on 2026-11-19, calibration finished in about 34 s with no artifact flags. Across the older recordings, this setting calibrated about 8 of 15 (roughly the same as before), and the user does not trust those recordings. So this is the best option we have found, not a general fix.

**Calibration page.** The Calibration page and the dashboard's Calibrate button were removed. They only showed that a classifier was needed. The focus calibration on the Focus card is the only calibration in the app.

**Still open.**
- We don't know the library's artifact rule. Its documentation gives thresholds in microvolts, while the same library says it takes volts.
- A GitLab issue (`brainbit-sdk` #56) reports that newer library versions give different results and that calibration failed on one platform with this setting off. No resolution was posted.
- Relative relaxation is clamped at 0, and in one calibrated session it was 0 for about half the readings. Attention and relaxation move in opposite directions in the library's standard mode, so relaxation only rises above its baseline when attention drops. Eyes-closed relaxation did register.

**Next options if this needs fixing.** Build the baseline from our own detector and spectral features instead of the library's calibration. Or ask BrainBit for the artifact rule.

## 6. Known issues and limits

- The games have been played with a BrainBit 2 by the author and tested with a few volunteers. Values such as the thresholds and timings came from that testing and may still change.
- The channel signal labels are amplitude checks, not electrode contact (see section 4).
- No classifier is connected. `engine.js` (`applyPrediction`, `calibrate`, `connect`, `disconnect`) and the saved mappings in `store.js` are no longer used by any screen. Remove them, or wire them up when a classifier exists.
- Recordings contain only the filtered signal the chart shows. They have no artifact flags, focus values or raw samples, and the time column comes from the sample count.
- Headband loss is detected only in signal mode, from the 3 s silence rule. The author has tested disconnect handling on a BrainBit 2, and with a few volunteers. The SDK's `sensorStateChanged` callback is not used.
- The battery scaling is unverified.
- Simon is a rhythm game. Its timing was tested with a BrainBit 2 by the author and with a few volunteers.
- `ML-pipeline/data/` contains recordings from other people. Treat them as untrusted and don't commit them.
- The raw files from `EEG_RECORD_RAW=1` are about 1.5 MB per minute.

## 7. Constants to check when tuning

| Constant | Where | Current value |
|---|---|---|
| `ARTIFACT_UV` | `brainbit/dsp.py` | 300 µV |
| `CALIBRATION_SEC` | `brainbit/emotions_model.py` | 30 |
| `LIBRARY_INPUT_GAIN` | `brainbit/emotions_model.py` | 3.0 |
| `spect_art_by_totalp` | `brainbit/emotions_model.py` | True |
| `skip_wins_after_artifact` | `brainbit/emotions_model.py` | 10 |
| `GAME_LEVEL_PEAK` | `backend/controllers/headset_service.py` | 70 |
| `MAX_GROWTH_PER_SEC` | `relaxation_tree.py` | 3.0 |
| Recording folder | `backend/controllers/session_controller.py` (`RECORDINGS_DIR`) | `data-collection/raw_recordings/` |
| `flat` / `noisy` thresholds | `brainbit/dsp.py` `channel_quality` | flat below 0.5 µV RMS; noisy above 300 µV peak-to-peak or 50 µV RMS |
| `dead_zone` | `balloon_pop.py` | 0.15 (attention at or below this deflates) |
| `attention_cap` | `balloon_pop.py` | 100 on the game scale (raw focus 70); inflation doesn't increase above it |
| `inflate_rate` / `leak_rate` | `balloon_pop.py` | 25 / 4 (max size units per second, inflate / deflate) |
| `min_size` / `start_size` / `pop_size` | `balloon_pop.py` | 10 / 20 / 100 |

## 8. Open questions for the team

- Is the artifact rule documented anywhere, or can BrainBit confirm the units?
- Should we build our own baseline instead of relying on the library's calibration?
- What is the right scale for game levels across more sessions?

## 9. Data handling

Recordings in `ML-pipeline/data/` and `data-collection/raw_recordings/` contain EEG data from people. Keep them out of version control. `.gitignore` covers `data-collection/*.csv`, `backend/data/`, `ML-pipeline/data/` and `data-collection/raw_recordings/`. Still check `git status` before committing.
