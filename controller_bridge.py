"""QR-paired phone controllers for games running on the RetroTap PC.

The pairing/QR flow follows Holiday Character Studio's LAN phone remote.
Input is deliberately separate: each paired phone controls a virtual XInput pad
through the optional vgamepad/ViGEmBus driver, never arbitrary shell commands.
"""
from __future__ import annotations

import ipaddress
import secrets
import socket
import threading
import time
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, render_template, request

controller_bp = Blueprint("phone_controller", __name__)
_sessions = {}
_failures = {}
_lock = threading.RLock()
MAX_PLAYERS = 4
SESSION_LIFETIME = 8 * 60 * 60
INPUT_TIMEOUT = 0.75
DISCONNECT_TIMEOUT = 10 * 60
ALLOWED_BUTTONS = {
    "up": "XUSB_GAMEPAD_DPAD_UP",
    "down": "XUSB_GAMEPAD_DPAD_DOWN",
    "left": "XUSB_GAMEPAD_DPAD_LEFT",
    "right": "XUSB_GAMEPAD_DPAD_RIGHT",
    "a": "XUSB_GAMEPAD_A",
    "b": "XUSB_GAMEPAD_B",
    "x": "XUSB_GAMEPAD_X",
    "y": "XUSB_GAMEPAD_Y",
    "lb": "XUSB_GAMEPAD_LEFT_SHOULDER",
    "rb": "XUSB_GAMEPAD_RIGHT_SHOULDER",
    "back": "XUSB_GAMEPAD_BACK",
    "start": "XUSB_GAMEPAD_START",
}


def _lan_host():
    """Generate phone-reachable addresses, not 127.0.0.1 QR URLs."""
    host = request.host.split(":")[0].strip("[]")
    try:
        address = ipaddress.ip_address(host)
        if not address.is_loopback and (address.is_private or address.is_link_local):
            return host
    except ValueError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))  # no packets are transmitted
            host = sock.getsockname()[0]
        if ipaddress.ip_address(host).is_private and not ipaddress.ip_address(host).is_loopback:
            return host
    except OSError:
        pass
    return socket.gethostbyname(socket.gethostname())


def _same_origin():
    if request.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}:
        return False
    origin = request.headers.get("Origin")
    if origin:
        parsed = urlsplit(origin)
        return (parsed.scheme, parsed.netloc) == (request.scheme, request.host)
    return True


def _json_post():
    if not _same_origin():
        return None, (jsonify(error="Open this page from RetroTap, not another website."), 403)
    if not request.is_json:
        return None, (jsonify(error="JSON request required"), 415)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, (jsonify(error="Invalid JSON body"), 400)
    return data, None


def _neutral(player):
    try:
        player["pad"].reset()
        player["pad"].update()
    except Exception:
        pass
    player["buttons"] = frozenset()


def _close_session(session):
    for player in session["players"].values():
        _neutral(player)
    session["players"].clear()


def _expire(now):
    for sid, session in list(_sessions.items()):
        if now - session["created"] > SESSION_LIFETIME:
            _close_session(session)
            del _sessions[sid]
            continue
        for slot, player in list(session["players"].items()):
            idle = now - player["last_seen"]
            if idle > INPUT_TIMEOUT and player["buttons"]:
                _neutral(player)
            if idle > DISCONNECT_TIMEOUT:
                _neutral(player)
                del session["players"][slot]
    for address, (_count, last_attempt, _locked_until) in list(_failures.items()):
        if now - last_attempt > 120:
            del _failures[address]


def _reaper():
    while True:
        time.sleep(0.15)
        with _lock:
            _expire(time.monotonic())


threading.Thread(target=_reaper, name="retrotap-controller-watchdog", daemon=True).start()


def _get_session(sid):
    session = _sessions.get(sid)
    if session and time.monotonic() - session["created"] < SESSION_LIFETIME:
        return session
    return None


def _new_gamepad():
    try:
        import vgamepad as vg
        return vg.VX360Gamepad(), vg
    except Exception as exc:
        raise RuntimeError(
            "Virtual Xbox controller unavailable. On the PC, install the "
            "optional 'vgamepad' Python package and ViGEmBus driver; then restart RetroTap. "
            f"Details: {type(exc).__name__}: {exc}"
        ) from exc


def _apply(player, buttons):
    vg = player["module"]
    pad = player["pad"]
    pad.reset()
    for button in buttons:
        pad.press_button(button=getattr(vg.XUSB_BUTTON, ALLOWED_BUTTONS[button]))
    pad.update()
    player["buttons"] = frozenset(buttons)


@controller_bp.get("/controllers")
def controller_host():
    return render_template("controller_host.html")


@controller_bp.get("/controller/<sid>")
def controller_phone(sid):
    with _lock:
        if not _get_session(sid):
            return render_template("error.html", title="Controller session expired",
                                   message="Ask the host to generate another QR code.", detail=""), 404
    return render_template("controller_phone.html", session_id=sid)


@controller_bp.post("/api/controllers/sessions")
def create_controller_session():
    data, error = _json_post()
    if error:
        return error
    with _lock:
        _expire(time.monotonic())
        if len(_sessions) >= 12:
            return jsonify(error="Too many sessions; end an unused session first."), 429
        sid = secrets.token_urlsafe(12)
        session = {
            "created": time.monotonic(),
            "host_token": secrets.token_urlsafe(32),
            "pin": f"{secrets.randbelow(1_000_000):06d}",
            "players": {},
        }
        _sessions[sid] = session
    scheme = request.scheme
    host = _lan_host()
    port = request.environ.get("SERVER_PORT") or request.host.rpartition(":")[2] or "5000"
    controller_url = f"{scheme}://{host}:{port}/controller/{sid}"
    return jsonify(id=sid, pin=session["pin"], host_token=session["host_token"],
                   url=controller_url, max_players=MAX_PLAYERS)


@controller_bp.post("/api/controllers/<sid>/status")
def controller_status(sid):
    data, error = _json_post()
    if error:
        return error
    with _lock:
        session = _get_session(sid)
        if not session or not secrets.compare_digest(str(data.get("host_token", "")), session["host_token"]):
            return jsonify(error="Session unavailable"), 404
        now = time.monotonic()
        players = [{"number": n, "connected": now - p["last_seen"] < 3}
                   for n, p in sorted(session["players"].items())]
    return jsonify(players=players, max_players=MAX_PLAYERS)


@controller_bp.post("/api/controllers/<sid>/join")
def controller_join(sid):
    data, error = _json_post()
    if error:
        return error
    ip = request.remote_addr or "unknown"
    now = time.monotonic()
    with _lock:
        session = _get_session(sid)
        if not session:
            return jsonify(error="Session unavailable or expired"), 404
        count, last_attempt, locked_until = _failures.get((sid, ip), (0, 0, 0))
        if now < locked_until:
            return jsonify(error="Too many PIN attempts. Try again later."), 429
        if now - last_attempt > 60:
            count = 0
        if not isinstance(data.get("pin"), str) or not secrets.compare_digest(data["pin"], session["pin"]):
            count += 1
            _failures[(sid, ip)] = (count, now, now + 60 if count >= 6 else 0)
            return jsonify(error="Incorrect six-digit PIN"), 403
        _failures.pop((sid, ip), None)
        slot = next((n for n in range(1, MAX_PLAYERS + 1) if n not in session["players"]), None)
        if slot is None:
            return jsonify(error="All four player slots are occupied"), 409
        try:
            pad, module = _new_gamepad()
        except RuntimeError as exc:
            return jsonify(error=str(exc)), 503
        token = secrets.token_urlsafe(32)
        session["players"][slot] = {"token": token, "pad": pad, "module": module,
                                    "buttons": frozenset(), "last_seen": now, "last_seq": -1}
    return jsonify(player=slot, token=token)


def _authorized_player(sid, data):
    session = _get_session(sid)
    if not session:
        return None
    token = data.get("token")
    if not isinstance(token, str) or len(token) > 128:
        return None
    for player in session["players"].values():
        if secrets.compare_digest(player["token"], token):
            return player
    return None


@controller_bp.post("/api/controllers/<sid>/input")
def controller_input(sid):
    data, error = _json_post()
    if error:
        return error
    buttons = data.get("buttons")
    if not isinstance(buttons, list) or len(buttons) > len(ALLOWED_BUTTONS) or any(
        not isinstance(b, str) or b not in ALLOWED_BUTTONS for b in buttons
    ):
        return jsonify(error="Invalid button state"), 400
    # Conflicting D-pad directions cannot both be pressed.
    held = set(buttons)
    for a, b in (("up", "down"), ("left", "right")):
        if a in held and b in held:
            held.discard(a)
            held.discard(b)
    seq = data.get("seq")
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 0 or seq > 2**53 - 1:
        return jsonify(error="Invalid input sequence"), 400
    with _lock:
        player = _authorized_player(sid, data)
        if not player:
            return jsonify(error="Pairing expired; reconnect with the host PIN"), 403
        if seq <= player["last_seq"]:
            return jsonify(ok=True, stale=True)
        try:
            if frozenset(held) != player["buttons"]:
                _apply(player, held)
        except Exception as exc:
            _neutral(player)
            return jsonify(error=f"Virtual controller disconnected: {type(exc).__name__}"), 503
        player["last_seq"] = seq
        player["last_seen"] = time.monotonic()
    return jsonify(ok=True)


@controller_bp.post("/api/controllers/<sid>/leave")
def controller_leave(sid):
    data, error = _json_post()
    if error:
        return error
    with _lock:
        session = _get_session(sid)
        player = _authorized_player(sid, data)
        if not session or not player:
            return jsonify(ok=True)
        for slot, candidate in list(session["players"].items()):
            if candidate is player:
                _neutral(candidate)
                del session["players"][slot]
                break
    return jsonify(ok=True)


@controller_bp.post("/api/controllers/<sid>/end")
def controller_end(sid):
    data, error = _json_post()
    if error:
        return error
    with _lock:
        session = _get_session(sid)
        if not session or not secrets.compare_digest(str(data.get("host_token", "")), session["host_token"]):
            return jsonify(error="Session unavailable"), 404
        _close_session(session)
        del _sessions[sid]
    return jsonify(ok=True)
