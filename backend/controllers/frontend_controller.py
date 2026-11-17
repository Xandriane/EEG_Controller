from fastapi import WebSocket, WebSocketDisconnect


class FrontendController:

    def __init__(self):
        self.browsers: list[WebSocket] = []   # every browser that's connected right now
        self.games: list[WebSocket] = []      # every game that's connected right now

    # --- browsers (the dashboard) ---
    async def accept_browser(self, websocket: WebSocket):
        # when a browser connects I accept it and add it to the list
        await websocket.accept()
        self.browsers.append(websocket)

    async def wait_for_browser_to_leave(self, websocket: WebSocket):
        # the browser doesn't send us anything yet, so I just wait here until it closes the page
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            if websocket in self.browsers:
                self.browsers.remove(websocket)

    async def send_to_browser(self, websocket: WebSocket, message: dict):
        # just one browser, like a new one that needs to catch up
        await websocket.send_json(message)

    async def send_to_all_browsers(self, message: dict):
        # one message out to every open browser, and if one has gone away I take it off the list
        for browser in list(self.browsers):
            try:
                await browser.send_json(message)
            except Exception:
                if browser in self.browsers:
                    self.browsers.remove(browser)

    # --- games (pygame clients) ---
    async def accept_game(self, websocket: WebSocket):
        # when a game connects I accept it and add it to its own list, separate from the browsers
        await websocket.accept()
        self.games.append(websocket)

    async def wait_for_game_to_leave(self, websocket: WebSocket):
        # games only listen, so I just wait here until the game closes
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            if websocket in self.games:
                self.games.remove(websocket)

    async def send_to_all_games(self, message: dict):
        # one message out to every running game, and if one has gone away I take it off the list
        for game in list(self.games):
            try:
                await game.send_json(message)
            except Exception:
                if game in self.games:
                    self.games.remove(game)
