# I used AI to help write this, but the planning was my own.

import asyncio
import os
import re
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from controllers.frontend_controller import FrontendController
from controllers.games_controller import GAMES, GamesController
from controllers.headset_service import HeadsetService
from controllers.session_controller import SessionController, SessionRuleError
from models.headset import Headset
from models.session import Session
from views.frontend_messages import FrontendMessages

# Switches. The headset is on unless EEG_HEADSET=off (use that to run the backend without a headband).
# EEG_RECORD_RAW=1 writes every raw sample to data-collection/raw_recordings/ (the same as the old --record-raw).
HEADSET_ON: bool = os.environ.get("EEG_HEADSET", "on") != "off"
RECORD_RAW: bool = os.environ.get("EEG_RECORD_RAW") == "1"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # the headset runs in the background for as long as the backend does
    headset_task = asyncio.create_task(headset_service.run()) if HEADSET_ON else None
    yield
    if headset_task is not None:
        headset_task.cancel()


app = FastAPI(title="EEG Controller Backend", lifespan=lifespan)

# only pages running on the same computer as the backend (localhost, any port) can call it from a browser
LOCAL_ADDRESS_PATTERN: str = r"^http://(localhost|127\.0\.0\.1)(:\d+)?$"

# the code a WebSocket gets when it's turned away for not being allowed
POLICY_VIOLATION_CODE: int = 1008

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
headset_service: HeadsetService = HeadsetService(session, headset, frontend_controller, frontend_messages, RECORD_RAW)
session_controller: SessionController = SessionController(
    session, headset_service, frontend_controller, frontend_messages)


def is_local_page(origin: str | None) -> bool:
    return origin is not None and re.fullmatch(LOCAL_ADDRESS_PATTERN, origin) is not None


@app.exception_handler(SessionRuleError)
async def session_rule_broken(request: Request, error: SessionRuleError):
    # same shape the frontend already reads for errors
    return JSONResponse(status_code=409, content={"ok": False, "error": str(error)})


@app.get("/health")
def health():
    return {"status": "ok", "session": session.state}


@app.get("/status")
def status():
    # the frontend asks for this when the page loads to see if the headset is there
    return headset.build_status_summary(session.is_recording())


@app.post("/session/start")
async def start_session(participant_id: str | None = Body(default=None, embed=True)):
    return await session_controller.start_session(participant_id)


@app.post("/session/stop")
async def stop_session():
    return await session_controller.stop_session()


@app.post("/session/discard")
async def discard_session():
    return await session_controller.discard_session()


@app.post("/session/save")
async def save_session():
    return await session_controller.save_session()


async def request_headset_mode(mode: str, command: str) -> dict:
    # the headset service does the switch and reports back with a headset_mode message
    if not headset_service.is_connected():
        raise SessionRuleError("The headset isn't connected, so it can't switch modes.")
    await headset_service.command(command)
    return {"ok": True, "requested": mode}


@app.post("/headset/contact/start")
async def start_contact_check():
    # electrode check: measures resistance, no signal. Not allowed during a recording
    if session.is_recording():
        raise SessionRuleError("Stop the session before checking electrode contact.")
    return await request_headset_mode("contact", "start_contact_check")


@app.post("/headset/signal/start")
async def start_signal_stream():
    # leaves the electrode check and starts streaming the signal to the dashboard
    return await request_headset_mode("signal", "start_signal")


@app.post("/mental/calibrate")
async def calibrate_mental_state():
    # the dashboard's calibration button: the person sits still, eyes open, for a short time to set the baseline
    if not headset_service.is_connected():
        raise SessionRuleError("The headset isn't connected, so calibration can't start.")
    if headset.mode != "signal":
        raise SessionRuleError("Start the signal before calibrating.")
    await headset_service.command("start_calibration")
    return {"ok": True}


@app.post("/mental/calibrate/cancel")
async def cancel_mental_calibration():
    # stops a calibration in progress and drops any baseline, so the values stay hidden until the next calibration
    if not headset_service.is_connected():
        raise SessionRuleError("The headset isn't connected, so there's no calibration to cancel.")
    await headset_service.command("cancel_calibration")
    return {"ok": True}


games_controller: GamesController = GamesController()


@app.get("/games")
def list_games():
    # the Games page reads this to show each game and whether it's running
    return {"games": games_controller.status()}


@app.post("/games/{game_id}/play")
def play_game(game_id: str, request: Request):
    # starting a program is only allowed from a page on this computer, like the WebSocket endpoints
    if not is_local_page(request.headers.get("origin")):
        raise HTTPException(status_code=403, detail="Games can only be started from this computer.")
    if game_id not in GAMES:
        raise HTTPException(status_code=404, detail=f"There's no game called {game_id}.")
    if not GAMES[game_id]["ready"]:
        raise HTTPException(status_code=409, detail=f"{GAMES[game_id]['title']} isn't available yet.")
    try:
        return games_controller.play(game_id)
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error))


@app.websocket("/ws/stream")
async def stream_to_browsers(websocket: WebSocket):
    # browsers connect here to get the live data, but only pages running on this same computer
    if not is_local_page(websocket.headers.get("origin")):
        await websocket.close(code=POLICY_VIOLATION_CODE)
        return

    await frontend_controller.accept_browser(websocket)

    # a new browser gets caught up straight away instead of waiting for the next change
    status_summary: dict = headset.build_status_summary(session.is_recording())
    await frontend_controller.send_to_browser(websocket, frontend_messages.build_headset_status_message(status_summary))
    await frontend_controller.send_to_browser(websocket, frontend_messages.build_session_state_message(session.state.value))

    await frontend_controller.wait_for_browser_to_leave(websocket)


@app.websocket("/ws/games")
async def stream_to_games(websocket: WebSocket):
    # games connect here to get artifact events. A game is a Python script and sends no origin,
    # so a web page (which always has one) gets turned away
    if websocket.headers.get("origin") is not None:
        await websocket.close(code=POLICY_VIOLATION_CODE)
        return

    await frontend_controller.accept_game(websocket)
    await frontend_controller.wait_for_game_to_leave(websocket)
