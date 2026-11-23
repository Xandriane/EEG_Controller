# I used AI to help write this, but the planning was my own.


class FrontendMessages:
    """This builds the JSON messages the frontend receives. Each one has a type so the frontend knows what it's looking at."""

    def build_session_state_message(self, state: str) -> dict:
        # e.g. "stopped" is what tells the frontend to show the Save button
        return {"type": "session_state", "payload": {"state": state}}

    def build_headset_status_message(self, status_summary: dict) -> dict:
        # whether the headset is connected, its channels, sample rate and quality
        return {"type": "headset_status", "payload": status_summary}

    def build_eeg_samples_message(self, samples: list[list[float]]) -> dict:
        # each sample is one value per channel, in microvolts
        return {"type": "eeg_samples", "payload": samples}

    def build_signal_quality_message(self, channel_quality: list[str], channel_rms_uv: list[float] | None) -> dict:
        # "good", "noisy" or "flat" for each channel, and the signal size in microvolts if the EEG app sent it
        return {"type": "signal_quality", "payload": {"quality": channel_quality, "rms": channel_rms_uv}}

    def build_mental_state_message(self, estimate: dict) -> dict:
        # attention and relaxation (Emotions library), the band shares, and the calibration progress
        return {"type": "mental_state", "payload": estimate}

    def build_game_levels_message(self, calibrated: bool, attention: float | None, relaxation: float | None,
                                  artifact: bool) -> dict:
        # attention and relaxation for the games, relative to the calibration and clamped to 0-100.
        # Both are None until the calibration is done. artifact is true while the Emotions library
        # is holding its last values, so the games should not act on them
        return {"type": "levels", "payload": {"calibrated": calibrated, "attention": attention,
                                              "relaxation": relaxation, "artifact": artifact}}

    def build_battery_message(self, percent: int) -> dict:
        # headband battery level in percent
        return {"type": "battery", "payload": {"percent": percent}}

    def build_resistance_message(self, resistance_ohm: dict[str, float | None]) -> dict:
        # electrode resistance in ohms per channel, None when there's no reading for that electrode
        return {"type": "resistance", "payload": resistance_ohm}

    def build_artifact_event_message(self, label: str, active: bool) -> dict:
        # a blink, movement or jaw artifact the EEG app detected. "artifact" is the catch-all label.
        # active is true when it starts and false when it's over
        return {"type": "artifact_event", "payload": {"label": label, "active": active}}

    def build_activity_log_message(self, text: str) -> dict:
        # shows up in the activity log on the dashboard
        return {"type": "activity_log", "payload": {"message": text}}

    def build_error_message(self, text: str) -> dict:
        # shows up as a red pop-up on the dashboard
        return {"type": "error", "payload": {"message": text}}
