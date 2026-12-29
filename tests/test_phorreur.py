"""Offline tests. No window, sniffer, API calls or real input."""

from dataclasses import replace
import time
import unittest

import requests
from unittest.mock import Mock, call

from chasse.app import App
from chasse.core import Invalid, hunt_current, map_has_phorreur, phorreur_clue


# Minimal hfn with a westward NPC clue and two steps, starting on map 1.
HUNT = hunt_current(bytes.fromhex("1a070a05080410f11410024801"))
MATCH = bytes.fromhex("1a091a070a0308f11412005003")
OTHER = bytes.fromhex("1a091a070a0308f21412005002")


class DecoderTests(unittest.TestCase):
    def test_variants_and_directions(self):
        for raw, expected in (
            ("0a0310f114", (2673, 0)),
            ("0a05080210f214", (2674, 2)),
            ("0a05080410f314", (2675, 4)),
            ("0a05080610f414", (2676, 6)),
        ):
            self.assertEqual(phorreur_clue(bytes.fromhex(raw)), expected)

    def test_unknown_special_clues_stay_manual(self):
        for raw in ("0a0310f514", "0a05080110f114", "0a0310", "0a0310f1141001"):
            self.assertIsNone(phorreur_clue(bytes.fromhex(raw)))

    def test_only_exact_actor_field_matches(self):
        self.assertTrue(map_has_phorreur(MATCH, 2673))
        self.assertFalse(map_has_phorreur(OTHER, 2673))
        self.assertFalse(map_has_phorreur(OTHER + bytes.fromhex("08f114"), 2673))
        with self.assertRaises(Invalid):
            map_has_phorreur(b"", 2673)


class LookupTests(unittest.TestCase):
    def setUp(self):
        self.app = App.__new__(App)
        self.app.db = Mock()
        self.app.map_positions = {}
        self.app.check = Mock()
        self.app.log = Mock()
        self.app.stop = Mock()
        self.app.stop.wait.return_value = False

    def test_map_timeout_then_cache(self):
        response = Mock()
        response.json.return_value = {"data": [{"id": 155666, "posX": -48, "posY": 18}]}
        self.app.db.get.side_effect = [requests.ConnectTimeout(), response]
        for _ in range(2):
            self.assertEqual(self.app.map_position(155666), (-48, 18))
        self.assertEqual(self.app.db.get.call_count, 2)

    def test_retry_only_failed_page(self):
        first, second = Mock(), Mock()
        first.json.return_value = {"total": 2, "data": [{"id": 1}]}
        second.json.return_value = {"total": 2, "data": [
            {"id": 2, "posX": -23, "posY": -16, "pois": [{"id": 12}]}]}
        self.app.db.get.side_effect = [first, requests.ConnectTimeout(), second]
        self.assertEqual(self.app.api(-22, -16, 4, 12), (2, -23, -16))
        self.assertEqual([c.kwargs["params"]["$skip"] for c in self.app.db.get.call_args_list],
                         [0, 1, 1])

    def test_stop_interrupts_backoff(self):
        self.app.db.get.side_effect = requests.ReadTimeout()
        self.app.stop.wait.return_value = True
        with self.assertRaises(InterruptedError):
            self.app.map_position(5)
        self.app.db.get.assert_called_once()

    def test_bounded_retries(self):
        self.app.db.get.side_effect = requests.ConnectTimeout()
        with self.assertRaisesRegex(Invalid, "4 attempts"):
            self.app.map_position(3)
        self.assertEqual(self.app.stop.wait.call_args_list, [call(1), call(2), call(4)])
        self.assertFalse(self.app.map_positions)

    def test_missing_clue_is_not_retried(self):
        self.app.db.get.return_value.raise_for_status.side_effect = requests.HTTPError(
            response=Mock(status_code=404))
        with self.assertRaises(requests.HTTPError):
            self.app.api(1, 2, 4, 3)
        self.app.db.get.assert_called_once()


class SearchTests(unittest.TestCase):
    def setUp(self):
        app = self.app = App.__new__(App)
        self.state = dict(hunt=HUNT, map=1, entered=1, revision=1)
        app.snapshot = lambda flow: self.state.copy()
        app.stop = Mock()
        app.stop.wait.return_value = False
        app.check = Mock()
        app.log = Mock()
        app.action_delay = Mock()
        app.wait = lambda condition, seconds, label: self.assertTrue(condition(), label)
        app.map_position = Mock(side_effect=lambda mid: (11 - mid, 5))
        app.travel = Mock(side_effect=self.move)
        app.await_manual_clue = Mock()
        app.auto_flag = Mock(return_value=(50, 70))
        app.click = Mock()

    def move(self, x, y, *, phorreur=False):
        mid = 11 - x
        sent = time.monotonic()
        self.state.update(map=mid, entered=mid, entered_at=sent + 1, map_at=sent + 2,
                          map_body=MATCH if mid == 3 else OTHER)
        return sent

    def search(self):
        return self.app.find_phorreur("flow", HUNT.signature(), 1, 10, 5, 2673, 4)

    def test_automatic_flag_then_regular_clue_and_stage(self):
        app = self.app
        app.api = Mock(return_value=(4, 7, 5))
        app.validate_point = Mock(return_value=(90, 100))

        def click(point, label, before_click=None):
            if before_click:
                before_click()
            h = self.state["hunt"]
            if label == "flag":
                h = replace(h, flags=h.flags + (self.state["map"],),
                            clues=HUNT.clues + ((900, 4),))
            else:
                h = replace(h, stage=1, flags=(), clues=(), steps=0, combat=True)
            self.state.update(hunt=h, revision=self.state["revision"] + 1)

        app.click.side_effect = click
        app.run("flow", 10, 5, 4, HUNT)
        app.await_manual_clue.assert_not_called()
        self.assertEqual(app.travel.call_args_list, [
            call(9, 5, phorreur=True), call(8, 5, phorreur=True), call(7, 5),
        ])
        app.api.assert_called_once_with(8, 5, 4, 900)
        self.assertEqual([c.args[1] for c in app.click.call_args_list],
                         ["flag", "flag", "validate"])
        self.assertTrue(self.state["hunt"].combat)
        self.assertNotIn("AUTO STOP:", str(app.log.call_args_list))

    def test_wrong_map_or_stale_arrival_is_ignored(self):
        def wait(condition, seconds, label):
            saved = self.state.copy()
            self.state.update(map=99, entered=99, map_body=MATCH)
            self.assertFalse(condition())
            self.state.update(saved, entered_at=0)
            self.assertFalse(condition())
            self.state.update(saved)
            self.assertTrue(condition())

        self.app.wait = wait
        self.assertEqual(self.search(), (3, 8, 5))

    def test_no_guess_after_limit(self):
        def no_match(x, y, *, phorreur):
            sent = self.move(x, y)
            self.state.update(map_body=OTHER)
            return sent

        self.app.travel.side_effect = no_match
        with self.assertRaisesRegex(Invalid, "11 maps"):
            self.search()
        self.assertEqual(self.app.travel.call_count, 11)
        self.app.click.assert_not_called()

    def test_changed_hunt_during_lookup(self):
        def lookup(mid):
            self.state.update(hunt=replace(HUNT, stage=1))
            return 9, 5

        self.app.map_position.side_effect = lookup
        with self.assertRaisesRegex(Invalid, "Hunt changed"):
            self.search()
        self.app.travel.assert_called_once()

    def test_stop_during_travel_prevents_flag_and_next_move(self):
        def travel(x, y, *, phorreur):
            self.app.check.side_effect = InterruptedError("Stopped")
            return self.move(x, y)

        self.app.travel.side_effect = travel
        self.app.run("flow", 10, 5, 4, HUNT)
        self.app.travel.assert_called_once()
        self.app.click.assert_not_called()
        self.app.log.assert_any_call("AUTO stopped")

    def test_unconfirmed_flag_blocks_next_clue(self):
        def reject(point, label, before_click):
            before_click()
            self.state.update(revision=2)

        self.app.click.side_effect = reject
        self.app.api = Mock()
        self.app.run("flow", 10, 5, 4, HUNT)
        self.app.click.assert_called_once()
        self.app.api.assert_not_called()
        self.assertIn("Flag not confirmed", str(self.app.log.call_args_list))

    def test_disappearing_npc_cancels_flag(self):
        def detect(h):
            self.state.update(map_body=OTHER)
            return 50, 70

        self.app.auto_flag.side_effect = detect
        self.app.run("flow", 10, 5, 4, HUNT)
        self.app.click.assert_not_called()
        self.assertIn("Phorreur no longer confirmed", str(self.app.log.call_args_list))
