# Dofus Tools

```
dofus/
  main.py              home / hub
  start.bat
  install.bat
  requirements.txt
  chasse/              treasure hunt script
    app.py
    interface.py
    core.py
    assets/
  claim_all_zaaps/     visit a route of Zaap coordinates
    app.py
    routes.json
  auto_end_round/     LAN controller and standalone screen watcher
    controller.py
    agent.py
  skip_enutrosor/     LAN skip-click host and small guest
    controller.py
    guest.py
    start_guest.bat
```

The hub imports each tool as its own package. Chasse, Auto End Round, and Claim All Zaaps do not import or read one another's project files. `requirements.txt` is the shared installer list for external Python libraries only.

## Install
Windows, Python 3.11+, Npcap, Tesseract OCR.

1. Run `install.bat` once.
2. Run `start.bat` (Administrator).

## Sharing Windows builds

The private repository builds a standalone Windows app on a push to `main`.
Download the **Dofus-Tools** artifact from your workflow run and share the
`Dofus-Tools.zip` inside it. Recipients extract the app folder and open
`Dofus-Tools.exe`. They do not need access to the repository. Npcap and
Tesseract may still be required by the individual tools.

The build publishes a private Actions artifact. A download channel for
in-app updates without GitHub sign-in has yet to be configured.

## Chasse
Open Dofus, then choose Chasse.

1. Capture starts if one game window is open; otherwise F8 then Start capture.
2. Activate the hunt and wait for HUNT.
3. F9 left chat, F10 right chat, F12 VALIDER.
4. Press Go. Start X/Y can stay empty.

Stop with Ctrl+Alt+S or STOP.

Phorreur clues run automatically after Go. Chasse travels one square at a
time in the clue direction, checks the arrived map's coordinates with DofusDB
and matches the requested NPC in the map data. It uses the normal flag and
stage confirmation workflow. If no match is found in 11 maps, AUTO stops
without guessing. The X/Y panel is for unrecognized special clues only.
Final validation and combat remain manual.

## Claim All Zaaps

Open **Claim All Zaaps** in the left menu. It has its own map packet capture and game connection; it does not use Chasse files. Select the game window, start map capture, choose the character connection, and if no connection appears, reconnect or change maps while capture is on. Mark chat with F9/F10. Claim reads your current map ID from the game packets and looks up its X,Y position in DofusDB; Start visits the fixed route and confirms each destination from the map ID and its X,Y position. **Pause/Resume** pauses in place; **Stop** saves progress and Start resumes at the first unchecked map. Progress is stored in `claim_all_zaaps/progress.json`. Click a route row to check or uncheck it manually. **Reset** clears all checks. Ctrl+Alt+S stops the route too.

## Auto End Round (LAN)

Choose **Auto End Round** in Dofus Tools, then select **HOST** or **GUEST** inside that page. On the controlling PC, choose HOST to see the LAN IP and device token. On each PC to monitor, choose GUEST and connect using that IP and token. Allow Python through Windows Firewall on **Private networks** when asked.

Copy the project folder to each PC and run `install.bat` once. Open Dofus Tools, choose **Auto End Round**, then **GUEST**. Enter the controller IP and token shown on the Host (use **Paste** if needed), and give the device a name. Choose the screen that has the game, then click **Select button area** and drag around the whole END OF TURN / FIN DE TOUR button, including its text but excluding nearby icons. The Guest triggers only when the area is green, has a button-like shape, and its text is recognized. Select it again if the game window moves.

Connected PCs appear in the Host list. Select devices and use **Start selected** or **Stop selected**, or use the all-online buttons. Each Guest checks the selected area, clicks at a random point inside it once after the chosen color stays ready for three checks, and waits for the button color to change before it can click again. If the controller connection is lost, the Guest stops monitoring. **Local STOP** is also available on each device.

## Skip Enutrosor (LAN)

Choose **Skip Enutrosor**, then **HOST** or **GUEST**.

1. **HOST:** copy the token and LAN IP.
2. **GUEST** (each PC, or `skip_enutrosor\start_guest.bat`): paste IP + token, Pick the click steps on that screen, press **CONNECT**. That registers the PC. There is no SEND on Guest.
3. **HOST:** when guests show as connected, press **SEND**. Every guest plays its own saved chain once, together.

If the Host also has a chain, that template syncs to guests. Guest Pick points stay on that PC. Settings autosave; **Save** / **Load** store named copies. Allow Python through Windows Firewall (TCP 8766 and UDP 8767).
