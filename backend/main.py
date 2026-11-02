# I used AI to help write this, but the planning was my own.

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from controllers.eeg_app_controller import EEGAppController
from controllers.frontend_controller import FrontendController
from models.headset import Headset
from models.session import Session, SessionState
from views.frontend_messages import FrontendMessages

app = FastAPI(title="EEG Controller Backend")

# only pages running on the same computer as the backend (localhost, any port) can call it from a browser
LOCAL_ADDRESS_PATTERN: str = r"^http://(localhost|127\.0\.0\.1)(:\d+)?$"

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=LOCAL_ADDRESS_PATTERN,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

# each class gets created once here, and the controllers get handed what they need
session: Session = Session()
headset: Headset = Headset()
frontend_messages: FrontendMessages = FrontendMessages()
frontend_controller: FrontendController = FrontendController()
eeg_app_controller: EEGAppController = EEGAppController(session, frontend_controller, frontend_messages)


@app.get("/health")
def health():
    return {"status": "ok", "session": session.state}


@app.get("/status")
def status():
    # the frontend asks for this when the page loads to see if the headset is there
    is_recording: bool = session.state == SessionState.RUNNING
    return headset.build_status_summary(is_recording)


@app.websocket("/ws/stream")
async def stream_to_browsers(websocket: WebSocket):
    # browsers connect here to get the live data
    await frontend_controller.accept_browser(websocket)
    await frontend_controller.wait_for_browser_to_leave(websocket)


@app.websocket("/ws/app")
async def receive_from_eeg_app(websocket: WebSocket):
    # the EEG app connects here to send its data
    await eeg_app_controller.accept_connection(websocket)
    await eeg_app_controller.listen_for_data()
