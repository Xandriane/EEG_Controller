from fastapi import WebSocket, WebSocketDisconnect

from controllers.frontend_controller import FrontendController
from models.session import Session
from views.frontend_messages import FrontendMessages


class EEGAppController:
    """This is where we talk to the EEG app. Its data comes in here and our commands go back out."""

    def __init__(self, session: Session, frontend_controller: FrontendController, frontend_messages: FrontendMessages):
        self.session: Session = session
        self.frontend_controller: FrontendController = frontend_controller
        self.frontend_messages: FrontendMessages = frontend_messages
        self.eeg_app_connection: WebSocket | None = None   # nothing here until the EEG app connects

    async def accept_connection(self, websocket: WebSocket):
        # when the EEG app connects I accept it and hold on to the connection
        await websocket.accept()
        self.eeg_app_connection = websocket

    async def listen_for_data(self):
        # then I keep listening for whatever it sends until it drops off
        try:
            while True:
                data: dict = await self.eeg_app_connection.receive_json()
                await self.pass_data_to_frontend(data)
        except WebSocketDisconnect:
            self.eeg_app_connection = None

    async def pass_data_to_frontend(self, data: dict):
        # each message goes straight on to the browsers, we don't change the data
        message: dict = self.frontend_messages.build_eeg_message(data)
        await self.frontend_controller.send_to_all_browsers(message)

    async def send_command_to_eeg_app(self, command: str):
        # this goes the other way, "start", "stop" or "calibrate" from the frontend to the EEG app
        if self.eeg_app_connection is None:
            raise RuntimeError("The EEG app isn't connected")
        await self.eeg_app_connection.send_json({"command": command})
