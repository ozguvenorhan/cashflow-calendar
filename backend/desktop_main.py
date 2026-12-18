"""Entry point of the packaged backend: serves the API and the Angular app on 127.0.0.1.

The Electron shell starts this with PLANNER_PORT, DATA_DIR (the user's data folder) and
FRONTEND_DIR (the built Angular app) set.
"""

import os
import threading
import time

import uvicorn

from app.main import app

def _exit_with_parent() -> None:
    """If the Electron app dies without closing us, don't keep running in the background."""
    parent = os.getppid()
    while True:
        time.sleep(2)
        if os.getppid() != parent:
            os._exit(0)


if __name__ == "__main__":
    threading.Thread(target=_exit_with_parent, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PLANNER_PORT", "8765")), log_level="warning")
