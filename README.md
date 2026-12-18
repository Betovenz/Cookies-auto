# Bluelink Profile Manager

Windows desktop and web utility for discovering, managing, and syncing local Google Chrome profiles via `Local State` metadata, with DPAPI-encrypted session storage.

## Features

- **Chrome Profile Discovery:** Reads local Chrome `Local State` metadata to list and launch user profiles cleanly.
- **Secure Credential Storage:** Uses Windows DPAPI encryption (`%LOCALAPPDATA%\ChromeProfileManager`) for local token persistence.
- **Web & Desktop UI:** Python backend (`app.py`, `web_app.py`) with profile sync and session management modules.

## Getting Started

```bash
pip install -r requirements.txt
python main.py
```
