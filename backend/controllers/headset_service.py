# I used AI to help write this, but the planning was my own.

"""The headset service: connects the BrainBit 2, sends what it measures to the frontend and the games, and sends
the frontend's mode and calibration commands to the headband.

The hardware and signal code is in brainbit/. This class decides what happens with the results: it checks each
value, updates the headset model, and passes it to the browsers, the games and the session.
It runs as a background task on the backend's event loop, started from main.py.
"""
import asyncio
import time

from brainbit.dsp import (ARTIFACT_HOLD_SEC, ARTIFACT_REFRACTORY_SEC, ARTIFACT_UV, ARTIFACT_WINDOW_SEC, CHANNELS,
                          bandpass, channel_quality)
from brainbit.driver import (CalibrationRefused, HeadbandDriver, MODE_CONTACT, MODE_SIGNAL, SDK_AVAILABLE, log)
from brainbit.emotions_model import feed_emotions, read_mental_state
from controllers.frontend_controller import FrontendController
from models.headset import ChannelQuality, ConnectionStatus, Headset
from models.session import Session
from views.frontend_messages import FrontendMessages

SEND_EVERY_SEC = 0.1     # how often sample batches go to the frontend
QUALITY_EVERY_SEC = 1.0  # how often electrode quality is sent
RESIST_EVERY_SEC = 1.0   # how often electrode resistance (ohms) is sent in contact mode
MENTAL_EVERY_SEC = 0.5   # how often attention and relaxation are sent (signal mode)
RECONNECT_SEC = 3        # wait before scanning again after an error
HEADBAND_SILENT_SEC = 3  # in signal mode, this long without samples means the headband has gone (battery out, out of range)
CONTACT_SILENT_SEC = 1.5 # in contact mode, this long without a resistance reading means the headband has gone

# the commands the frontend sends for a mode change, and the mode each one leads to
COMMAND_TO_MODE = {"start_contact_check": MODE_CONTACT, "start_signal": MODE_SIGNAL}


# these only check the data, they never change it

def clamp_level(value) -> float | None:
    # a level from the Emotions library, kept to 0-100 (relative values can go past 100), or None if it isn't a number
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return max(0.0, min(100.0, float(value)))


# In practice, attention and relaxation rarely go much above this (in calibrated sessions, relative attention's 99th
# percentile was about 73 and relative relaxation's about 52). Games see 100 at this level, so they can reach the top.
GAME_LEVEL_PEAK = 70.0


def game_level(value) -> float | None:
    # a level for the games: the raw level scaled so GAME_LEVEL_PEAK is 100, and kept to 0-100
    level = clamp_level(value)
    if level is None:
        return None
    return min(100.0, level * 100.0 / GAME_LEVEL_PEAK)


def is_number(value) -> bool:
    # True and False count as numbers in Python, so they're ruled out on purpose
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_whole_number(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_list_of_text(values) -> bool:
    return isinstance(values, list) and len(values) > 0 and all(isinstance(value, str) for value in values)


def is_list_of_quality_labels(labels, channel_count: int) -> bool:
    allowed_labels: list[str] = [quality.value for quality in ChannelQuality]
    return (isinstance(labels, list) and len(labels) == channel_count
            and all(label in allowed_labels for label in labels))


def is_list_of_rms_values(rms_values, channel_count: int) -> bool:
    # no top limit, a noisy channel can be any size
    return (isinstance(rms_values, list) and len(rms_values) == channel_count
            and all(is_number(value) and value >= 0 for value in rms_values))


def is_list_of_samples(samples, channel_count: int) -> bool:
    return (isinstance(samples, list)
            and all(isinstance(sample, list) and len(sample) == channel_count
                    and all(is_number(value) for value in sample)
                    for sample in samples))


class HeadbandLost(Exception):
    """Raised when the headband stops sending data. The service then scans for it again."""


class HeadsetService:
    def __init__(self, session: Session, headset: Headset, frontend_controller: FrontendController,
                 frontend_messages: FrontendMessages, record_raw: bool = False):
        self.session: Session = session
        self.headset: Headset = headset
        self.frontend_controller: FrontendController = frontend_controller
        self.frontend_messages: FrontendMessages = frontend_messages
        self.driver = HeadbandDriver(record_raw)
        self.connected: bool = False            # True while the headband is connected and streaming to us
        self.mode_lock = asyncio.Lock()         # mode switches happen one at a time, in the order asked
        self.battery_sent: int | None = None    # the last battery level sent, so it's only sent when it changes

    def is_connected(self) -> bool:
        return self.connected

    # ---- Connection loop ----

    async def run(self):
        """Keeps the headband connected for as long as the backend runs."""
        if not SDK_AVAILABLE:
            log("The neurosdk (pyneurosdk2) is not installed, so the headset is off. Install it to use the headset.")
            return
        while True:
            try:
                await asyncio.to_thread(self.driver.connect)
            except Exception as error:
                log(f"Could not connect to the headband ({error}). Trying again in {RECONNECT_SEC} s.")
                await asyncio.sleep(RECONNECT_SEC)
                continue

            self.connected = True
            await self.frontend_controller.send_to_all_browsers(
                self.frontend_messages.build_activity_log_message("Headset connected."))
            try:
                await self.stream()
            except HeadbandLost as error:
                log(f"Headband lost ({error}). Turn it on and keep it nearby. Scanning again.")
            except Exception as error:
                # an unexpected error must not end the service for good: say so, and scan again
                log(f"Headset error ({error}). Scanning again in {RECONNECT_SEC} s.")
                await asyncio.sleep(RECONNECT_SEC)
            finally:
                self.connected = False
                self.driver.detach()
                self.battery_sent = None
                self.headset.reset_to_disconnected()
                await self.send_headset_status_to_browsers()
                await self.frontend_controller.send_to_all_browsers(
                    self.frontend_messages.build_activity_log_message("Headset disconnected."))

    async def stream(self):
        """Sends the headband's data every SEND_EVERY_SEC until the headband goes silent."""
        d = self.driver
        await self.handle_headset_status({"status": "connected", "channels": CHANNELS, "sampleRate": d.fs})
        await self.handle_headset_mode({"mode": d.mode})

        last_quality = 0.0
        last_resist = 0.0
        last_mental = 0.0
        artifact_active = False   # an artifact is on (active true sent, active false not yet)
        artifact_looking = False  # the signal looked like an artifact on the last check
        artifact_started = -99.0  # when the last artifact started
        artifact_last_seen = 0.0  # last time the signal looked like an artifact

        while True:
            await asyncio.sleep(SEND_EVERY_SEC)

            # in signal mode the samples arrive continuously, so a long silence means the headband has gone
            if d.mode == MODE_SIGNAL and time.monotonic() - d.last_sample_at > HEADBAND_SILENT_SEC:
                raise HeadbandLost(f"no samples for {HEADBAND_SILENT_SEC} s")
            if d.mode == MODE_CONTACT and time.monotonic() - d.last_resist_at > CONTACT_SILENT_SEC:
                raise HeadbandLost(f"no resistance readings for {CONTACT_SILENT_SEC} s")

            # the battery is sent in both modes, but only when the level changes
            if d.battery_percent is not None and d.battery_percent != self.battery_sent:
                self.battery_sent = d.battery_percent
                await self.handle_battery({"percent": d.battery_percent})

            if d.mode == MODE_CONTACT:
                now = time.monotonic()
                if now - last_resist >= RESIST_EVERY_SEC:
                    last_resist = now
                    resist, any_reading = d.resistance_snapshot()
                    if any_reading:
                        await self.handle_resistance(resist)
                continue

            new, window = d.take_samples()
            if window is None:
                continue  # still warming up, so the new samples are dropped rather than sent unfiltered

            filtered = bandpass(window, d.fs)
            if new:
                count = min(len(new), len(filtered))
                await self.handle_eeg_samples(filtered[-count:].tolist())

            # attention and relaxation (Emotions library), fed the bipolar pairs collected since the last pass
            pairs = d.take_pairs()
            library = d.emotions
            if library is not None:
                try:
                    if pairs:
                        feed_emotions(library, pairs)
                    now_mental = time.monotonic()
                    if now_mental - last_mental >= MENTAL_EVERY_SEC:
                        last_mental = now_mental
                        estimate = read_mental_state(library)
                        if estimate is not None:
                            await self.handle_mental_state(estimate)
                except Exception as error:
                    log(f"Emotions library error: {error}")

            # One artifact detector for the dashboard and the games (blink, movement or jaw): peak-to-peak over the
            # last ARTIFACT_WINDOW_SEC above ARTIFACT_UV on any channel. Each artifact start is sent once as
            # active true, which is also the games' press. active false is sent once the signal has been clear
            # for ARTIFACT_HOLD_SEC, which is when the dashboard's "artifact" state ends.
            recent = filtered[-int(ARTIFACT_WINDOW_SEC * d.fs):]
            looks_like_artifact = bool((recent.max(axis=0) - recent.min(axis=0)).max() > ARTIFACT_UV)
            now = time.monotonic()
            if looks_like_artifact and not artifact_looking and now - artifact_started >= ARTIFACT_REFRACTORY_SEC:
                artifact_started = now
                artifact_active = True
                await self.handle_artifact_event({"label": "artifact", "active": True})
            artifact_looking = looks_like_artifact

            if looks_like_artifact:
                artifact_last_seen = now
            elif artifact_active and now - artifact_last_seen >= ARTIFACT_HOLD_SEC:
                # the signal has been clear long enough: the artifact is over
                artifact_active = False
                await self.handle_artifact_event({"label": "artifact", "active": False})

            now = time.monotonic()
            if now - last_quality >= QUALITY_EVERY_SEC:
                last_quality = now
                labels, rms = channel_quality(filtered[-d.fs:])
                await self.handle_signal_quality({"quality": labels, "rms": rms})

    # ---- Commands from the frontend ----

    async def command(self, command: str):
        """Something the frontend asks of the headband: a mode, or a calibration. Errors go to the dashboard."""
        if not self.connected:
            raise RuntimeError("The headset isn't connected")

        if command == "start_calibration":
            try:
                self.driver.start_calibration()
            except CalibrationRefused as error:
                await self.show_error(str(error))
            return
        if command == "cancel_calibration":
            self.driver.cancel_calibration()
            return

        target = COMMAND_TO_MODE.get(command)
        if target is None:
            return  # not a headset command

        async with self.mode_lock:
            log(f"Backend asked for {target} mode.")
            try:
                if target == MODE_SIGNAL:
                    await asyncio.to_thread(self.driver.switch_to_signal)
                else:
                    await asyncio.to_thread(self.driver.switch_to_contact)
            except Exception as error:
                log(f"Could not switch to {target} mode: {error}")
                await self.show_error(f"Could not switch the headset to {target} mode: {error}")
                return
        await self.handle_headset_mode({"mode": self.driver.mode})

    # ---- Handlers: check each value, then update the model and send it on ----

    async def handle_headset_status(self, payload: dict):
        # e.g. {"status": "connected", "channels": ["O1", "O2", "T3", "T4"], "sampleRate": 250}
        connection_status: ConnectionStatus = ConnectionStatus(payload["status"])   # an unknown status is rejected here
        if "channels" in payload and "sampleRate" in payload:
            channel_names = payload["channels"]
            sample_rate_hz = payload["sampleRate"]
            if not is_list_of_text(channel_names) or not is_whole_number(sample_rate_hz) or sample_rate_hz <= 0:
                raise ValueError(f"headset_status had bad channels or sample rate: {channel_names}, {sample_rate_hz}")
            self.headset.update_channels(channel_names, sample_rate_hz)
        self.headset.update_connection_status(connection_status)
        await self.send_headset_status_to_browsers()

    async def handle_signal_quality(self, payload: dict):
        # e.g. {"quality": ["good", "noisy", "good", "flat"], "rms": [12.3, 61.0, 9.8, 0.2]}
        # one label per channel. rms is optional
        channel_quality_labels = payload["quality"]
        channel_rms_uv = payload.get("rms")
        channel_count: int = len(self.headset.channel_names)
        if not is_list_of_quality_labels(channel_quality_labels, channel_count):
            raise ValueError(f"signal_quality needs {channel_count} labels (good, noisy or flat), got {channel_quality_labels}")
        if channel_rms_uv is not None and not is_list_of_rms_values(channel_rms_uv, channel_count):
            raise ValueError(f"signal_quality rms needs {channel_count} numbers of 0 or more, got {channel_rms_uv}")

        self.headset.update_channel_quality(channel_quality_labels, channel_rms_uv)
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_signal_quality_message(channel_quality_labels, channel_rms_uv))

    async def handle_eeg_samples(self, samples: list[list[float]]):
        # e.g. [[12.1, -3.4, 5.0, 8.8], ...], one number per channel in each sample.
        # checked before anything keeps or sends them, so a broken sample never gets stored
        channel_count: int = len(self.headset.channel_names)
        if not is_list_of_samples(samples, channel_count):
            raise ValueError(f"eeg_samples needs a list of samples with {channel_count} numbers each")

        # samples only get kept while a session is running, but the browsers always see them
        if self.session.is_recording():
            self.session.add_samples(samples)
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_eeg_samples_message(samples))

    async def handle_artifact_event(self, payload: dict):
        # e.g. {"label": "artifact", "active": true}: an artifact has started (or ended, active false).
        # The dashboard shows both. Games count only the start, so one artifact is one press.
        label = payload["label"]
        active = payload.get("active", True)
        if not isinstance(label, str) or not label:
            raise ValueError(f"artifact_event label needs to be text, got {label}")
        if not isinstance(active, bool):
            raise ValueError(f"artifact_event active needs to be true or false, got {active}")
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_artifact_event_message(label, active))
        if active:
            await self.frontend_controller.send_to_all_games(
                self.frontend_messages.build_artifact_event_message(label, active))

    async def handle_mental_state(self, payload: dict):
        # e.g. {"attention": 55.0, "relaxation": 40.0, "calibrated": false, "calibrationPercent": 0,
        #       "bands": {"delta": 10.0, "theta": 12.0, "alpha": 30.0, "beta": 35.0, "gamma": 13.0}}
        # Attention and relaxation estimates from the Emotions library. Shown on the dashboard only, not kept
        if not isinstance(payload, dict):
            raise ValueError(f"mental_state needs an object, got {payload}")
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_mental_state_message(payload))
        # the games get the relative levels, clamped to 0-100, and only once the calibration is done
        calibrated = payload.get("calibrated") is True
        attention = game_level(payload.get("attentionRel")) if calibrated else None
        relaxation = game_level(payload.get("relaxationRel")) if calibrated else None
        artifact = payload.get("artifact") is True
        await self.frontend_controller.send_to_all_games(
            self.frontend_messages.build_game_levels_message(calibrated, attention, relaxation, artifact))

    async def handle_battery(self, payload: dict):
        # e.g. {"percent": 82}, sent when the headband's battery level changes
        percent = payload["percent"]
        if isinstance(percent, bool) or not isinstance(percent, int) or not 0 <= percent <= 100:
            raise ValueError(f"battery needs a whole percent from 0 to 100, got {percent}")
        self.headset.update_battery(percent)
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_battery_message(percent))

    async def handle_headset_mode(self, payload: dict):
        # e.g. {"mode": "signal"}. The headset service is the source of truth for the mode
        mode = payload["mode"]
        if mode not in ("contact", "signal"):
            raise ValueError(f"headset mode needs to be contact or signal, got {mode}")
        self.headset.update_mode(mode)
        await self.send_headset_status_to_browsers()

    async def handle_resistance(self, payload: dict):
        # e.g. {"O1": 210000.0, "O2": null, "T3": 480000.0, "T4": 95000.0}, electrode resistance in ohms.
        # null means the electrode gave no reading (for example, not touching the skin)
        resistance: dict[str, float | None] = {}
        for name in self.headset.channel_names:
            value = payload.get(name)
            if value is not None and (not is_number(value) or value < 0):
                raise ValueError(f"resistance for {name} needs a number of 0 or more, or null, got {value}")
            resistance[name] = None if value is None else float(value)

        self.headset.update_resistance(resistance)
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_resistance_message(resistance))

    async def show_error(self, text: str):
        await self.frontend_controller.send_to_all_browsers(self.frontend_messages.build_error_message(text))

    async def send_headset_status_to_browsers(self):
        status_summary: dict = self.headset.build_status_summary(self.session.is_recording())
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_headset_status_message(status_summary))
