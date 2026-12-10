# Run the props tracker on your PC (Windows)

1. Install Python 3.12+ from https://www.python.org/downloads/ (tick "Add python.exe to PATH" in the installer).
2. Unzip `nfl-props-tracker.zip` into a folder, e.g. `Documents\nfl-model`.
3. Open PowerShell in that folder (Shift + right-click the folder → "Open in Terminal") and run:
   ```
   pip install -r requirements.txt
   setx ODDS_API_KEY "your-odds-api-key"
   ```
   Close and reopen PowerShell so the key is picked up.
4. Start it:
   ```
   python dashboard.py
   ```
   Your browser opens http://localhost:8050. The first start downloads about 400 MB of NFL data and fits the models, which takes a few minutes. After that it scans FanDuel every 15 minutes, logs +EV plays, and grades finished games every hour. Leave the window open; Ctrl+C stops it.

Options: `python dashboard.py --every 30` (scan every 30 min), `--view-only` (just view the log, no scans, no credits).
Each scan costs about 10 Odds API credits per game in the next 30 hours.
Your play history is in `tracking\plays.csv`.
