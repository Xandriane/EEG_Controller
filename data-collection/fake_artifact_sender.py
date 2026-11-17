# ===========================================================================
# Fake artifact sender: pretends to be the EEG app so the games can be tested
# without the headband.
#
# It connects to the backend at /ws/app (the same place the real bridge
# connects) and sends artifact_event messages. The backend passes each one on
# to every game connected to /ws/games.
#
# Usage (with the backend already running):
#   py fake_artifact_sender.py              press Enter to send one artifact, q + Enter to quit
#   py fake_artifact_sender.py --every 2    send one artifact every 2 seconds, Ctrl+C to stop
#
# Needs: websockets (pip install websockets)
#
# Note: only one EEG app can be connected at a time, so this replaces the real
# bridge while it runs. When it closes, the backend shows the headset as disconnected.
# ===========================================================================

import argparse
import json
import time

from websockets.sync.client import connect

BACKEND_URL = "ws://127.0.0.1:8001/ws/app"


def artifact_message(label):
    return json.dumps({"type": "artifact_event", "payload": {"label": label}})


def main():
    parser = argparse.ArgumentParser(description="Send fake artifact events to the backend.")
    parser.add_argument("--every", type=float, default=None,
                        help="send one artifact every this many seconds instead of on Enter")
    parser.add_argument("--label", default="artifact",
                        help='label to send (default "artifact", the catch-all)')
    args = parser.parse_args()

    with connect(BACKEND_URL) as ws:
        print(f"Connected to {BACKEND_URL}")

        if args.every:
            print(f"Sending '{args.label}' every {args.every:g} s. Ctrl+C to stop.")
            try:
                while True:
                    ws.send(artifact_message(args.label))
                    print(f"  sent {args.label}")
                    time.sleep(args.every)
            except KeyboardInterrupt:
                print("Stopped.")
            return

        print(f"Press Enter to send '{args.label}', or type q and Enter to quit.")
        while True:
            if input().strip().lower() == "q":
                break
            ws.send(artifact_message(args.label))
            print(f"  sent {args.label}")


if __name__ == "__main__":
    main()
