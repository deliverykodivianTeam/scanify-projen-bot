# Kodivian Progen Desktop Posting Bot

Standalone Windows desktop automation bot for **Scanify AI – Scenario 2 (Direct Invoice Posting)** into **Progen ERP** without Microsoft Power Automate.

## Setup (Windows)

```powershell
cd kodivian-progen-bot
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in your Progen executable path and credentials (you can encrypt secrets using `python tools/encrypt_credentials.py`).

## Phase 0: Inspect Progen Desktop UI

Open Progen Desktop on the Windows machine (e.g., on the Login screen and then on the Invoice Entry screen), then run:

```powershell
# List all visible window titles
python tools/inspect_progen.py --list-windows

# Dump UIA control tree, visible controls summary, and screenshot
python tools/inspect_progen.py --title "Medopharm" --backend uia
```

Inspection artifacts are written to `artifacts/inspection/`. Use the discovered `AutomationId`, `Name`, and `ClassName` values to fill in `config/progen_selectors.json` (starting from `config/progen_selectors.example.json`).

## Phase 1: Local Dry-Run & Live Test

```powershell
# Run dry-run simulation against samples/inbox (no Progen window needed)
python -m src.runner --provider local --mode dry_run --once

# Run live against Progen Desktop once selectors are configured
python -m src.runner --provider local --mode live --once
```

## Tests

```powershell
python -m unittest discover -s tests -v
```
