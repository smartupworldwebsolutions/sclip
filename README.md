# SClip - Fast, Open-Source Windows 10/11 Clipboard Manager

**SClip** is a lightweight, privacy-first clipboard history manager for Windows 10 and Windows 11 built by [SmartUpWorld](https://smartupworld.com/sclip/).

## Key Features
- **Zero-Polling Win32 Clipboard Listener:** Uses native AddClipboardFormatListener (WM_CLIPBOARDUPDATE) for instant capture with near-zero idle CPU usage.
- **Multi-Format History:** Captures plain text, rich HTML, URLs, copied files/folders (CF_HDROP), and screenshots/images with live thumbnail previews.
- **Global Hotkey & Instant Auto-Paste:** Press Ctrl+Shift+V (or Alt+V) anywhere to summon SClip near your cursor, filter with real-time search, and press Enter to paste directly into your active window (Shift+Enter for plain text).
- **Pinned Snippets & Privacy Controls:** Pin permanent templates/snippets, automatically ignore password managers (1Password, Bitwarden, KeePass), and store everything locally in ~/.sclip/.

## Installation
Download SClip-v1.0.0-Setup.exe from https://github.com/smartupworldwebsolutions/sclip/releases or run:

    winget install SmartUpWorld.SClip

## Build from Source

    pip install PyQt6 pyinstaller
    python sclip.py
    python -m PyInstaller --noconfirm --onedir --windowed --name SClip --icon=sclip.ico --hidden-import=PyQt6.sip sclip.py

## License
MIT License - Copyright (c) 2026 SmartUpWorld (https://smartupworld.com)
