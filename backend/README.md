# Backend

This is the FastAPI backend. It connects to the headband (in `brainbit/`, run by `controllers/headset_service.py`), passes the data to the frontend and the games, and saves a session when the user clicks Save. I went with MVC after looking at a few options because it is the simplest and most common one for an API like this.

Run it from this folder with `uvicorn main:app --host 127.0.0.1 --port 8001`. Set `EEG_HEADSET=off` to run without a headband. The headset packages are in the root `requirements.txt`.
