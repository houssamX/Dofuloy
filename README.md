# Dofus Tools

Windows tools for treasure hunts, Zaap routes, and LAN controls.

## Run from source

- [Python 3.11 or newer](https://www.python.org/downloads/) to run from source.
- [Npcap](https://npcap.com/#download) for Chasse and Claim All Zaaps.
- [Tesseract OCR](https://github.com/tesseract-ocr/tesseract/releases/tag/5.5.6) for Chasse and Auto End Round.

1. Run `install.bat`.
2. Run `start.bat` as Administrator.

## Windows releases

Download the latest ZIP from [GitHub Releases](https://github.com/houssamX/dofus/releases),
extract the whole folder, and open `Dofus-Tools.exe`. Keep the files alongside the
EXE in that folder.

When a newer release is available, the Windows app shows an **Update** button
with its version. Click it to download, install, and restart. The app keeps
your calibration, window settings, and route progress.

For a new release, bump the root `VERSION` file (for example, to `V1.0.1`) and
push to `main`. GitHub Actions builds the Windows ZIP and publishes that
version once. The update download uses the public repository and needs no
GitHub sign-in.

## Chasse

1. Start capture with the game open. If several game windows are open, select yours with **F8**.
2. Activate a hunt and wait for **HUNT** in the activity log. If the hunt was already active, reconnect with capture on.
3. Mark the chat input with **F9** and **F10**, then mark **VALIDER** with **F12**.
4. Press **Go**. Phorreur clues are searched automatically. Final validation and combat are manual.

## Claim All Zaaps

Select the game window, start map capture, and choose the character connection. If the list is empty, change maps with capture on. Use **F9** and **F10** to mark the ends of the chat input, then press **Start**.

**Stop** saves route progress. The next run starts at the first unchecked location. Click a route row to toggle it, or use **Reset** to clear progress.

## LAN tools

- **Auto End Round** — Open **HOST** on the controlling PC and **GUEST** on each monitored PC. Enter the host IP and token, select the screen, and mark the full **END OF TURN** button including its text.
- **Skip Enutrosor** — Open **HOST** on the controlling PC. On each guest, enter the host IP and token, record the clicks, and press **CONNECT**. Use **SEND** on the host to run the sequence.

Allow the app through Windows Firewall on private networks when prompted. For Chasse or Claim All Zaaps, **Ctrl+Alt+S** stops the route.
