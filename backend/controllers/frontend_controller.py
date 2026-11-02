from fastapi import WebSocket, WebSocketDisconnect


class FrontendController:

    def __init__(self):
        self.browsers: list[WebSocket] = []   # every browser that's connected right now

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
