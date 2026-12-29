"""Local unit tests: python -m unittest discover -s tests -v (no GitHub Actions)."""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask

import controller_bridge as cb


class FakePad:
    def __init__(self):
        self.buttons = set()
        self.updates = []
    def reset(self):
        self.buttons.clear()
    def press_button(self, *, button):
        self.buttons.add(button)
    def update(self):
        self.updates.append(frozenset(self.buttons))


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.pads = []
        buttons = SimpleNamespace(**{symbol: symbol for symbol in cb.ALLOWED_BUTTONS.values()})
        module = SimpleNamespace(XUSB_BUTTON=buttons)

        def make_gamepad():
            pad = FakePad()
            self.pads.append(pad)
            return pad, module

        self.patch = patch.object(cb, "_new_gamepad", make_gamepad)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.address_patch = patch.object(cb, '_lan_host', return_value='192.168.1.50')
        self.address_patch.start()
        self.addCleanup(self.address_patch.stop)
        self.app = Flask(__name__, template_folder="../templates")
        self.app.register_blueprint(cb.controller_bp)
        self.client = self.app.test_client()
        with cb._lock:
            for session in cb._sessions.values():
                cb._close_session(session)
            cb._sessions.clear()
            cb._failures.clear()

    def post(self, path, data, **kwargs):
        return self.client.post(path, json=data, **kwargs)

    def make_session(self):
        response = self.post("/api/controllers/sessions", {})
        self.assertEqual(response.status_code, 200)
        return response.json

    def join(self, session, pin=None):
        return self.post("/api/controllers/" + session["id"] + "/join",
                         {"pin": pin if pin is not None else session["pin"]})

    def send(self, session, token, buttons, seq):
        return self.post("/api/controllers/" + session["id"] + "/input",
                         {"token": token, "buttons": buttons, "seq": seq})

    def test_qr_contains_url_not_pin_or_control_token(self):
        session = self.make_session()
        self.assertIn("/controller/" + session["id"], session["url"])
        self.assertNotIn(session["pin"], session["url"])
        self.assertNotIn(session["host_token"], session["url"])

    def test_wrong_pin_and_throttle(self):
        session = self.make_session()
        wrong = "000000" if session["pin"] != "000000" else "111111"
        for i in range(6):
            response = self.join(session, wrong)
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.join(session, wrong).status_code, 429)

    def test_pair_press_release_and_reject_stale_packet(self):
        session = self.make_session()
        pair = self.join(session)
        self.assertEqual(pair.status_code, 200)
        self.assertEqual(pair.json["player"], 1)
        token = pair.json["token"]
        a = cb.ALLOWED_BUTTONS["a"]
        b = cb.ALLOWED_BUTTONS["b"]
        self.assertEqual(self.send(session, token, ["a"], 10).status_code, 200)
        self.assertEqual(self.pads[0].updates[-1], frozenset({a}))
        stale = self.send(session, token, ["b"], 9)
        self.assertEqual(stale.status_code, 200)
        self.assertTrue(stale.json.get("stale"))
        self.assertEqual(self.pads[0].updates[-1], frozenset({a}))
        self.assertEqual(self.send(session, token, ["b"], 11).status_code, 200)
        self.assertEqual(self.pads[0].updates[-1], frozenset({b}))
        self.assertEqual(self.send(session, token, [], 12).status_code, 200)
        self.assertEqual(self.pads[0].updates[-1], frozenset())

    def test_invalid_control_token_and_payload(self):
        session = self.make_session()
        self.join(session)
        self.assertEqual(self.send(session, "incorrect", ["a"], 1).status_code, 403)
        pair = self.join(session)
        token = pair.json["token"]
        self.assertEqual(self.send(session, token, ["dangerous_key"], 2).status_code, 400)
        self.assertEqual(self.send(session, token, ["a"], "not-an-integer").status_code, 400)

    def test_watchdog_releases_stuck_buttons(self):
        session = self.make_session()
        token = self.join(session).json["token"]
        self.send(session, token, ["right"], 1)
        with cb._lock:
            cb._sessions[session["id"]]["players"][1]["last_seen"] = time.monotonic() - 2
            cb._expire(time.monotonic())
        self.assertEqual(self.pads[0].updates[-1], frozenset())

    def test_four_players_and_explicit_disconnect(self):
        session = self.make_session()
        pairs = [self.join(session) for _ in range(4)]
        self.assertEqual([r.json["player"] for r in pairs], [1, 2, 3, 4])
        self.assertEqual(self.join(session).status_code, 409)
        token = pairs[0].json["token"]
        self.send(session, token, ["start"], 10)
        response = self.post("/api/controllers/" + session["id"] + "/leave", {"token": token})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.pads[0].updates[-1], frozenset())
        self.assertEqual(self.join(session).json["player"], 1)

    def test_session_end_releases_inputs(self):
        session = self.make_session()
        token = self.join(session).json["token"]
        self.send(session, token, ["a"], 1)
        self.assertEqual(self.post("/api/controllers/" + session["id"] + "/end",
                                   {"host_token": "wrong"}).status_code, 404)
        self.assertEqual(self.post("/api/controllers/" + session["id"] + "/end",
                                   {"host_token": session["host_token"]}).status_code, 200)
        self.assertEqual(self.pads[0].updates[-1], frozenset())
        self.assertEqual(self.send(session, token, ["a"], 2).status_code, 403)

    def test_blocks_cross_origin_posts(self):
        self.assertEqual(self.post("/api/controllers/sessions", {},
                         headers={"Origin": "https://unrelated.example"}).status_code, 403)

    def test_missing_virtual_driver_shows_actionable_error(self):
        session = self.make_session()
        with patch.object(cb, "_new_gamepad", side_effect=RuntimeError("Install vgamepad")):
            response = self.join(session)
        self.assertEqual(response.status_code, 503)
        self.assertIn("vgamepad", response.json["error"])


if __name__ == "__main__":
    unittest.main()
