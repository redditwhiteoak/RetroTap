# Pair a phone as a RetroTap game controller

This feature reuses the LAN QR-code workflow and offline QR generator from
[Holiday Character Studio](https://github.com/redditwhiteoak/holiday-character-studio).
It does **not** stream video or audio: the game continues running on the Windows
PC. The phone supplies controller buttons over the private network.

## PC setup (Windows)

1. Install RetroTap's regular requirements.
2. Install optional PC gamepad support into **the same Python installation**
   used to run RetroTap:

   ```powershell
   python -m pip install vgamepad
   ```

3. Confirm the ViGEmBus virtual gamepad driver is installed. The `vgamepad`
   installer may offer the driver; if the driver is missing, follow the
   [vgamepad setup](https://github.com/yannbouteiller/vgamepad#readme).
4. Restart the RetroTap server. Keep your PC and phones on a trusted private
   Wi-Fi network. No Android app, MacroDroid, or RetroArch installation is
   needed **on the controller phone**.

## Play

1. Open RetroTap on the PC or a TV browser, select a game, and choose
   **Pair Phone Controller (QR)**. Or open `http://PC-LAN-IP:5000/controllers`.
2. Press **Create controller session**.
3. Scan the QR code with another phone's camera. Enter the six-digit PIN
   shown on the host screen. The code includes the **URL only**, not the PIN.
4. The phone is assigned Player 1, 2, 3 or 4. A second phone repeats step 3
   for multiplayer.
5. Launch the game on the PC. The phone's D-pad, A/B/X/Y, shoulders, Start
   and Select/Back control a virtual Xbox 360 gamepad.
6. Select **Disconnect** on a phone to free its player slot, or **End session**
   on the host screen to disconnect all phones.

Phone gamepads appear as Xbox controllers, so emulators may require
**controller mapping**. In RetroArch, configure Xbox input for the desired
player port. A game that only accepts keyboard input will not automatically
understand a virtual Xbox controller.

## Design and security

- Uses **local HTTP on the trusted LAN**, and does not require an internet
  connection; never expose RetroTap's port to the public internet.
- Each session has a random URL identifier, a separate six-digit PIN and
  an unguessable per-phone control token. The PIN never appears in the QR URL.
- Pairing attempts are throttled. Input endpoints require the control token.
- PC command launching is **not available** to the controller API.
- Pressed buttons are cleared automatically if a phone stops sending updates
  for 750 ms. Inactive player slots are reclaimed after ten minutes.
- Sessions expire after eight hours or when manually ended. A server restart
  also drops sessions and virtual controllers.
- The host page stores its session details in tab-scoped session storage to
  survive refreshes, but not as a permanent account.
- The first version uses **digital buttons**, not analog sticks, triggers,
  motion, haptic vibration, or PC-to-device streaming.
- Four phone controllers maximum per session. Do not create multiple sessions
  for the same running game unless you intentionally want additional virtual
  gamepads.

## Troubleshooting

- **QR URL opens on the host instead of the phone:** use the phone camera;
  ensure the URL shows the PC's LAN IP, not `127.0.0.1`. Open RetroTap via
  `http://PC-LAN-IP:5000` if automatic IP detection fails.
- **Virtual Xbox controller unavailable:** install `vgamepad` and ViGEmBus,
  then restart RetroTap. The controller phone itself requires no driver.
- **Gamepad paired, but game ignores input:** select the virtual Xbox
  controller in the emulator settings and ensure the game window has focus.
- **Buttons stuck:** input watchdog releases them within about 750 ms of a
  network interruption; press **End session** to release immediately.
- **Cannot connect:** ensure the PC firewall permits RetroTap on Private
  networks and that the phone is on the same local network.
- **Manual functional testing required:** validate with the Windows
  gamepad tester (`joy.cpl`) and at least one emulator. The Linux development
  environment cannot exercise the Windows ViGEmBus driver.

## Streaming

The existing `Play on Phone` option uses MacroDroid and local Android
RetroArch, not PC screen streaming. This QR gamepad feature is a separate
control channel that can later be combined with Sunshine/Moonlight streaming.
