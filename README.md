# Dofuloy

Windows tools for treasure hunts, Zaap routes, and LAN controls.

![Dofuloy V1.0.1 dashboard with six tool shortcuts](assets/dofuloy-dashboard.png)

## Run from source

- [Python 3.11 or newer](https://www.python.org/downloads/) to run from source.
- [Npcap](https://npcap.com/#download) for Chasse and Claim All Zaaps.
- [Tesseract OCR](https://github.com/tesseract-ocr/tesseract/releases/tag/5.5.6) for Chasse and Auto End Round.

1. Run `install.bat`.
2. Run `start.bat` as Administrator.

## Windows releases

Download `Dofuloy-V1.0.8.exe` or a newer executable directly from
[GitHub Releases](https://github.com/houssamX/Dofuloy/releases) and open it.
Npcap and Tesseract are still needed by the features listed above.

The single-file app offers an **Update** button when a newer executable is
published. It replaces the existing EXE and restarts. Window settings,
calibration, and route progress are kept in `%LOCALAPPDATA%\Dofuloy`.
If you use an older ZIP build, download a single-file release once. Running
it from the old app folder imports those settings on its first launch.

For each new release, increment `VERSION` and push to `main`. GitHub Actions
compiles the standalone executable and publishes it in Releases. Downloads
and in-app updates use the public repository without GitHub sign-in.

## Chasse

1. Start capture with the game open. If several game windows are open, select yours with **F8**.
2. Activate a hunt and wait for **HUNT** in the activity log. If the hunt was already active, reconnect with capture on.
3. Mark the chat input with **F9** and **F10**, then mark **VALIDER** with **F12**.
4. Press **Go**. Phorreur clues are searched automatically. Final validation and combat are manual.

## Claim All Zaaps

Select the game window, start map capture, and choose the character connection. If the list is empty, change maps with capture on. Use **F9** and **F10** to mark the ends of the chat input, then press **Start**.

**Stop** saves route progress. The next run starts at the first unchecked location. Click a route row to toggle it, or use **Reset** to clear progress.

## LAN tools

- **Auto End Round** — Choose the game screen and press **Start** in **LOCAL**, or connect each **GUEST** to **HOST** and start it from there. Keep Dofus in focus and bind **F1** to end the turn. The watcher presses it once when the visible **END OF TURN** or **FIN DE TOUR** button turns green. If the button stays green for 1.5 seconds, the watcher verifies it again, clicks once and restores the cursor. Uncheck **Click once if still green after F1** for keyboard-only mode. If several Dofus windows share a screen, use **Select button area** to choose one.
- **Skip Enutrosor** — Open **HOST** on the controlling PC. On each **GUEST**, enter the Host IP and token, connect, choose **Arm game window**, then switch to Dofus within five seconds. You can switch windows after arming. Leave Dofus open and restore it if background capture stops. When the Guest is ready, start the cycle from Host. The Guest handles the result, exit, and re-entry using its bundled templates. Press **F12** on the Guest to stop.

Allow the app through Windows Firewall on private networks when prompted. For Chasse or Claim All Zaaps, **Ctrl+Alt+S** stops the route.
