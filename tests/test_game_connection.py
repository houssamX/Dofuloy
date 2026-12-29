"""Exercise Chasse connection discovery without a live capture or game window."""

import threading
import time
import unittest
from unittest.mock import Mock, call

from chasse.app import App, IP, Raw, TCP
from chasse.core import Invalid, V3849, hunt_current, map_has_phorreur, phorreur_clue


def frame(alias, body=b""):
    # Short, synthetic length-prefixed envelopes (all lengths below 128).
    name = b"type.ankama.com/" + alias
    data = b"\x0a" + bytes([len(name)]) + name + b"\x12" + bytes([len(body)]) + body
    return bytes([len(data)]) + data


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        app = self.app = App.__new__(App)
        app.lock = threading.RLock()
        app.stop = threading.Event()
        app.worker = app.fatal = None
        app.refresh_ports = Mock()
        app.ports = {51942}
        app.streams = {}
        app.states = {}
        app.seen_aliases = set()
        app.log = Mock()
        self.flow = "192.0.2.10 / local:51942"

    def receive(self, data, seq=1, port=51942, flags="PA"):
        packet = IP(src="192.0.2.10", dst="192.0.2.11") / TCP(
            sport=5555, dport=port, seq=seq, flags=flags
        )
        self.app.packet(packet / Raw(load=data))
        self.assertIsNone(self.app.fatal)

    def test_new_message_name_registers_connection_only_after_full_frame(self):
        data = frame(b"csak")
        self.receive(data[:5])
        self.assertFalse(self.app.states)
        self.receive(data[5:], seq=6)
        state = self.app.snapshot(self.flow)
        self.assertIsNone(state["hunt"])
        self.assertIsNone(state["map"])
        self.assertEqual(state["revision"], 0)
        self.receive(b"", flags="FA")
        self.assertFalse(self.app.states)

    def test_unrelated_traffic_is_ignored(self):
        self.receive(frame(b"csak"), port=51943)
        self.receive(b"unrecognized payload")
        self.assertFalse(self.app.states)

    def test_known_messages_still_update_same_connection(self):
        self.receive(
            frame(b"csak")
            + frame(b"jow", b"\x08\x01")
            + frame(b"jnj", b"\x50\x01")
            + frame(b"hfn", bytes.fromhex("1a070a05080410f11410024801"))
            + frame(b"crzr")
        )
        state = self.app.snapshot(self.flow)
        self.assertEqual((state["entered"], state["map"]), (1, 1))
        self.assertEqual(state["hunt"].start, 1)
        self.assertEqual(state["revision"], 1)

    def test_3849_search_and_confirmation_from_split_frames(self):
        """Synthetic wire data independent of the decoder's field constants."""
        app = self.app
        app.active_flow = self.flow
        seq = 1

        def deliver(*frames):
            nonlocal seq
            data = b"".join(frames)
            self.receive(data[:9], seq)
            self.receive(data[9:], seq + 9)
            seq += len(data)

        # Two steps. First clue is NPC 2673 west, starting at map 1.
        first = bytes.fromhex("0802 1004 2004 2a07 0a05 0804 18f114 5001")
        # First flag on map 3, next clue is POI 900 north.
        second = first + bytes.fromhex("2a07 2a05 0806 108407 3a04 0803 1001")
        deliver(frame(b"chbq", first), frame(b"csaf", b"\x08\x01"),
                frame(b"crzr", b"\x58\x01"))
        state = app.snapshot(self.flow)
        self.assertEqual(state["protocol"], V3849)
        self.assertEqual((state["map"], state["entered"]), (1, 1))
        initial = state["hunt"]
        self.assertEqual((initial.stage, initial.steps, initial.total), (0, 2, 4))

        def travel(x, y, *, phorreur=False):
            # Maps 2 and 3 have different NPCs. Map 4 is the ordinary clue.
            mid = {9: 2, 8: 3, 7: 4}[x]
            actor = {2: "7207 1a05 1a03 08f214", 3: "7207 1a05 1a03 08f114", 4: ""}[mid]
            sent = time.monotonic() - 0.01
            deliver(frame(b"csaf", bytes([8, mid])),
                    frame(b"crzr", bytes([88, mid]) + bytes.fromhex(actor)))
            return sent

        def click(point, label, before_click=None):
            if before_click:
                before_click()
            if label == "validate":
                deliver(frame(b"chbq", bytes.fromhex("2004 2a02 1200 3001 5004")))
            elif app.snapshot(self.flow)["map"] == 3:
                deliver(frame(b"chbq", second))
            else:
                deliver(frame(b"chbq", second + bytes.fromhex("3a02 0804")))

        app.stop.wait = Mock(return_value=False)
        app.wait = lambda predicate, seconds, label: self.assertTrue(predicate(), label)
        app.check = Mock()
        app.action_delay = Mock()
        app.travel = Mock(side_effect=travel)
        app.map_position = Mock(side_effect=lambda mid: (11 - mid, 5))
        app.auto_flag = Mock(return_value=(1, 2))
        app.validate_point = Mock(return_value=(3, 4))
        app.click = Mock(side_effect=click)
        app.await_manual_clue = Mock()
        app.api = Mock(return_value=(4, 7, 5))
        app.run(self.flow, 10, 5, 4, initial)
        app.await_manual_clue.assert_not_called()
        self.assertEqual(app.travel.call_args_list, [
            call(9, 5, phorreur=True), call(8, 5, phorreur=True), call(7, 5),
        ])
        app.api.assert_called_once_with(8, 5, 6, 900)
        self.assertEqual([c.args[1] for c in app.click.call_args_list],
                         ["flag", "flag", "validate"])
        final = app.snapshot(self.flow)
        self.assertTrue(final["hunt"].combat)
        self.assertEqual((final["revision"], final["hunt"].stage), (4, 1))
        self.assertNotIn("AUTO STOP:", str(app.log.call_args_list))

    def test_3849_rejects_legacy_body_and_recovers_on_valid_snapshot(self):
        wrong = frame(b"chbq", bytes.fromhex("1a070a05080410f11410024801"))
        self.receive(wrong)
        with self.assertRaises(Invalid):
            self.app.snapshot(self.flow)
        self.receive(frame(b"chbq", bytes.fromhex("0801 2a05 2a03 108407 5002")),
                     seq=1 + len(wrong))
        state = self.app.snapshot(self.flow)
        self.assertEqual(state["hunt"].clues, ((900, 0),))
        self.assertEqual(state["revision"], 1)

    def test_3849_only_matches_treasure_npc_in_role_play_actor(self):
        # Entity look, ordinary NPC, then the dedicated treasure NPC field.
        look = bytes.fromhex("7209 1a07 0a03 08f114 1a00")
        npc = bytes.fromhex("7209 1a07 1a05 4a03 28f114")
        treasure = bytes.fromhex("7207 1a05 1a03 08f114")
        self.assertFalse(map_has_phorreur(npc, 2673, V3849))
        self.assertTrue(map_has_phorreur(npc + treasure, 2673, V3849))
        with self.assertRaises(Invalid):
            map_has_phorreur(look, 2673, V3849)

    def test_3849_npc_directions_and_wrong_flag(self):
        for raw, expected in (
            ("0a0318f114", (2673, 0)),
            ("0a05080218f214", (2674, 2)),
            ("0a05080418f314", (2675, 4)),
            ("0a05080618f414", (2676, 6)),
        ):
            self.assertEqual(phorreur_clue(bytes.fromhex(raw), V3849), expected)
            self.assertIsNone(phorreur_clue(bytes.fromhex(raw)))
        self.assertIsNone(phorreur_clue(bytes.fromhex("0a0310f114"), V3849))
        with self.assertRaisesRegex(Invalid, "flag state"):
            hunt_current(bytes.fromhex("0801 2a05 2a03 108407 3a04 0804 1002 5001"), V3849)
