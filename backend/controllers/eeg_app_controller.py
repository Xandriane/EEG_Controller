import json

from fastapi import WebSocket, WebSocketDisconnect

from controllers.frontend_controller import FrontendController
from models.headset import ChannelQuality, ConnectionStatus, Headset
from models.session import Session
from views.frontend_messages import FrontendMessages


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


class EEGAppController:
    """This is where we talk to the EEG app. Its data comes in here and our commands go back out."""

    def __init__(self, session: Session, headset: Headset, frontend_controller: FrontendController, frontend_messages: FrontendMessages):
        self.session: Session = session
        self.headset: Headset = headset
        self.frontend_controller: FrontendController = frontend_controller
        self.frontend_messages: FrontendMessages = frontend_messages
        self.eeg_app_connection: WebSocket | None = None   # nothing here until the EEG app connects

    def is_connected(self) -> bool:
        return self.eeg_app_connection is not None

    async def accept_connection(self, websocket: WebSocket):
        # when the EEG app connects I accept it and hold on to the connection.
        # there's only one EEG app, so if an old connection is still around the new one replaces it
        await websocket.accept()
        old_connection: WebSocket | None = self.eeg_app_connection
        self.eeg_app_connection = websocket
        if old_connection is not None:
            await old_connection.close()
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_activity_log_message("EEG app connected."))

    async def listen_for_data(self, websocket: WebSocket):
        # then I keep listening for whatever it sends until it drops off
        try:
            while True:
                text: str = await websocket.receive_text()
                try:
                    message: dict = json.loads(text)
                    await self.handle_eeg_app_message(message)
                except (KeyError, TypeError, ValueError, AttributeError) as error:
                    # a bad message shouldn't drop the whole connection
                    print(f"Ignored a message from the EEG app that wasn't in the right format: {error}", flush=True)
        except (WebSocketDisconnect, RuntimeError):
            # only reset the headset if this was still the current EEG app, not one that got replaced
            if self.eeg_app_connection is websocket:
                await self.handle_eeg_app_leaving()

    async def handle_eeg_app_message(self, message: dict):
        # every message from the EEG app has a type and a payload, the type decides what we do with it
        message_type: str = message["type"]
        payload = message["payload"]

        if message_type == "headset_status":
            await self.handle_headset_status(payload)
        elif message_type == "signal_quality":
            await self.handle_signal_quality(payload)
        elif message_type == "eeg_samples":
            await self.handle_eeg_samples(payload)
        elif message_type == "resistance":
            await self.handle_resistance(payload)
        elif message_type == "headset_mode":
            await self.handle_headset_mode(payload)
        elif message_type == "mental_state":
            await self.handle_mental_state(payload)
        elif message_type == "battery":
            await self.handle_battery(payload)
        elif message_type == "artifact_event":
            await self.handle_artifact_event(payload)
        elif message_type == "activity_log":
            await self.frontend_controller.send_to_all_browsers(
                self.frontend_messages.build_activity_log_message(self.read_text(payload)))
        elif message_type == "error":
            await self.frontend_controller.send_to_all_browsers(
                self.frontend_messages.build_error_message(self.read_text(payload)))
        else:
            print(f"Ignored a message from the EEG app with an unknown type: {message_type}", flush=True)

    def read_text(self, payload: dict) -> str:
        # e.g. {"message": "Headband not found"}
        text = payload["message"]
        if not isinstance(text, str):
            raise ValueError(f"message needs to be text, got {text}")
        return text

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
        # one label per channel, the same ones Alex's script uses. rms is optional
        channel_quality = payload["quality"]
        channel_rms_uv = payload.get("rms")
        channel_count: int = len(self.headset.channel_names)
        if not is_list_of_quality_labels(channel_quality, channel_count):
            raise ValueError(f"signal_quality needs {channel_count} labels (good, noisy or flat), got {channel_quality}")
        if channel_rms_uv is not None and not is_list_of_rms_values(channel_rms_uv, channel_count):
            raise ValueError(f"signal_quality rms needs {channel_count} numbers of 0 or more, got {channel_rms_uv}")

        self.headset.update_channel_quality(channel_quality, channel_rms_uv)
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_signal_quality_message(channel_quality, channel_rms_uv))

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
        # A message without "active" (e.g. fake_artifact_sender.py) counts as a start.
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
        # e.g. {"percent": 82}, sent by the EEG app when the headband's battery level changes
        percent = payload["percent"]
        if isinstance(percent, bool) or not isinstance(percent, int) or not 0 <= percent <= 100:
            raise ValueError(f"battery needs a whole percent from 0 to 100, got {percent}")
        self.headset.update_battery(percent)
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_battery_message(percent))

    async def handle_headset_mode(self, payload: dict):
        # e.g. {"mode": "signal"}, sent by the EEG app after it switches. It's the source of truth for the mode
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

    async def handle_eeg_app_leaving(self):
        self.eeg_app_connection = None
        self.headset.reset_to_disconnected()
        await self.send_headset_status_to_browsers()
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_activity_log_message("EEG app disconnected."))

    async def send_headset_status_to_browsers(self):
        status_summary: dict = self.headset.build_status_summary(self.session.is_recording())
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_headset_status_message(status_summary))

    async def send_command_to_eeg_app(self, command: str):
        # this goes the other way, "start", "stop" or "calibrate" from the frontend to the EEG app
        if self.eeg_app_connection is None:
            raise RuntimeError("The EEG app isn't connected")
        await self.eeg_app_connection.send_json({"command": command})
