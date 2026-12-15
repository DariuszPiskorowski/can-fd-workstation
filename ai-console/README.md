# CAN AI Console

**Okno natywne (Qt, bez przeglądarki):** `./run-native.sh` albo skrót „CAN AI Console” z menu/pulpitu
(`./install-desktop.sh` go dodaje). Zamknięcie okna nie zatrzymuje kontenera ani magistrali CAN.
Wymaga systemowego PyQt5 (`sudo apt install python3-pyqt5`) i venv z dostępem do pakietów systemowych:
`python3 -m venv --system-site-packages .venv && .venv/bin/pip install flask 'python-socketio[client]' openpyxl simple-websocket`.
Logika (`core.py`) jest wspólna z opcjonalną wersją webową.

**Wersja webowa:** `./run.sh` -> http://localhost:8080 (tylko z tego komputera). Wymaga działającego kontenera `can-fd-workstation`
i zalogowanego Claude Code. Dane CAN idą wyłącznie przez Socket.IO kontenera (port 5000), bez SocketCAN.

- `workspace/*` - pliki zawsze czytane przez AI; `workspace/<folder>/*` - tylko dla wskazanego projektu.
- Bajty w przeliczeniach liczone od 0. Wartości i OK/NOK liczy `decode.py`, nie AI.
- AI (`agent.py`) nie ma narzędzi; samo wysyła tylko na ID i magistralę modułu (max 20 ramek na wiadomość). Treść plików i ruch CAN trafiają do Anthropic.
- Ograniczenia: brak składania ramek wielokrotnych ISO-TP; terminal nie widzi ramek wysłanych
  z innych aplikacji (kontener ich nie rozgłasza); .xls i .pdf nieobsługiwane.
- Zmienne: `CAN_BRIDGE_URL`, `CAN_AI_PORT`, `CAN_AI_MODEL`.
- Testy: `.venv/bin/python -m unittest discover -s tests`; `tests/fake_bridge.py` udaje kontener na porcie 5055.
