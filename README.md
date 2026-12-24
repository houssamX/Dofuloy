# Dofus Tools

Windows tools for treasure hunts, Zaap routes, and LAN controls.

## Run from source

Install Python 3.11 or newer. Chasse requires Npcap and Tesseract OCR. Claim All Zaaps requires Npcap, and Auto End Round requires Tesseract OCR.

1. Run `install.bat`.
2. Run `start.bat` as Administrator.

For the compiled version, download **Dofus-Tools** from the successful GitHub Actions build, extract `Dofus-Tools.zip`, and open `Dofus-Tools.exe` in the extracted folder.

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
