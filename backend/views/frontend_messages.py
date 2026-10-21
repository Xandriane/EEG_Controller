# I used AI to help write this, but the planning was my own.


class FrontendMessages:
    """This builds the JSON messages the frontend receives. Each one has a type so the frontend knows what it's looking at."""

    def build_eeg_message(self, data: dict) -> dict:
        return {"type": "eeg", "payload": data}

    def build_session_message(self, state: str) -> dict:
        # e.g. "stopped" is what tells the frontend to show the Save button
        return {"type": "session", "state": state}
