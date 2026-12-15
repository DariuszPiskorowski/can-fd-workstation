#!/bin/sh
# Adds "CAN AI Console" to the application menu and the desktop of the current user.
set -e
here="$(cd "$(dirname "$0")" && pwd)"
entry="[Desktop Entry]
Type=Application
Name=CAN AI Console
Comment=Okno do kontenera CAN FD z asystentem AI
Exec=$here/run-native.sh
Icon=$here/assets/can-ai-console.svg
Terminal=false
Categories=Development;Electronics;
StartupWMClass=can-ai-console"
mkdir -p "$HOME/.local/share/applications"
printf '%s\n' "$entry" > "$HOME/.local/share/applications/can-ai-console.desktop"
if [ -d "$HOME/Desktop" ]; then
  printf '%s\n' "$entry" > "$HOME/Desktop/CAN AI Console.desktop"
  chmod +x "$HOME/Desktop/CAN AI Console.desktop"
fi
echo "Zainstalowano skróty dla $here"
