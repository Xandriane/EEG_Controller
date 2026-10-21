# I used AI to help write this, but the planning was my own.

from fastapi import FastAPI, WebSocket

from controllers.eeg_app_controller import EEGAppController
from controllers.frontend_controller import FrontendController
from models.session import Session
from views.frontend_messages import FrontendMessages

app = FastAPI(title="EEG Controller Backend")

# each class gets created once here, and the controllers get handed what they need
session = Session()
messages = FrontendMessages()
frontend = FrontendController()
eeg_app = EEGAppController(session, frontend, messages)


@app.get("/health")
def health():
    return {"status": "ok", "session": session.state}


@app.websocket("/ws/stream")
async def stream_to_browsers(websocket: WebSocket):
    # browsers connect here to get the live data
    await frontend.accept_browser(websocket)
    await frontend.wait_for_browser_to_leave(websocket)


@app.websocket("/ws/app")
async def receive_from_eeg_app(websocket: WebSocket):
    # the EEG app connects here to send its data
    await eeg_app.accept_connection(websocket)
    await eeg_app.listen_for_data()
