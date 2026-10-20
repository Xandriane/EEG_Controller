from fastapi import WebSocket

from controllers.frontend_controller import FrontendController
from models.session import Session
from views.frontend_messages import FrontendMessages


class EEGAppController:
    """This is where we talk to the EEG app. Its data comes in here and our commands go back out."""

    def __init__(self, session: Session, frontend: FrontendController, messages: FrontendMessages):
        self.session = session
        self.frontend = frontend
        self.messages = messages
        self.connection: WebSocket | None = None   # nothing here until the EEG app connects

    async def connect(self, websocket: WebSocket):
        # when the EEG app connects I accept it and hold on to the connection
        pass

    async def listen(self):
        # then I keep listening for whatever it sends until it drops off
        pass
