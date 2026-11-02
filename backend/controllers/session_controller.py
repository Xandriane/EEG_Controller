# I used AI to help write this, but the planning was my own.

from controllers.eeg_app_controller import EEGAppController
from controllers.frontend_controller import FrontendController
from models.session import Session
from views.frontend_messages import FrontendMessages


class SessionRuleError(Exception):
    """Raised when a button is pressed at the wrong time, like Save before Stop."""


class SessionController:
    """Handles the Start, Stop and Discard buttons. Save comes later, once we have the database."""

    def __init__(self, session: Session, eeg_app_controller: EEGAppController,
                 frontend_controller: FrontendController, frontend_messages: FrontendMessages):
        self.session: Session = session
        self.eeg_app_controller: EEGAppController = eeg_app_controller
        self.frontend_controller: FrontendController = frontend_controller
        self.frontend_messages: FrontendMessages = frontend_messages

    async def start_session(self, participant_id: str | None) -> dict:
        if self.session.is_recording():
            raise SessionRuleError("A session is already running.")
        if self.session.has_unsaved_samples():
            raise SessionRuleError("The last session hasn't been discarded yet.")
        if not self.eeg_app_controller.is_connected():
            raise SessionRuleError("The EEG app isn't connected, so there's nothing to record.")

        self.session.start_session(participant_id)
        await self.eeg_app_controller.send_command_to_eeg_app("start")
        await self.tell_browsers("Session started.")
        return {"ok": True, "state": self.session.state.value}

    async def stop_session(self) -> dict:
        if not self.session.is_recording():
            raise SessionRuleError("There's no session running to stop.")

        self.session.stop_session()
        if self.eeg_app_controller.is_connected():
            await self.eeg_app_controller.send_command_to_eeg_app("stop")
        await self.tell_browsers(f"Session stopped with {len(self.session.recorded_samples):,} samples.")
        return {"ok": True, "state": self.session.state.value, "samples": len(self.session.recorded_samples)}

    async def discard_session(self) -> dict:
        if not self.session.has_unsaved_samples():
            raise SessionRuleError("Stop the session before discarding it.")

        self.session.discard_session()
        await self.tell_browsers("Session discarded, nothing was saved.")
        return {"ok": True, "state": self.session.state.value}

    async def tell_browsers(self, log_text: str):
        # every button press updates the session state on the page and adds a line to the activity log
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_session_state_message(self.session.state.value))
        await self.frontend_controller.send_to_all_browsers(
            self.frontend_messages.build_activity_log_message(log_text))
