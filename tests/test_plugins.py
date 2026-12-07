"""Tests for the Card Lab, Test Resources and Energy Lab plugins, run against the sandbox."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from canvas.config import ConfigStore  # noqa: E402
from canvas.errors import ErrorLog  # noqa: E402
from canvas.plugin_manager import ENABLED, PluginManager, PluginRequestError  # noqa: E402
from canvas.game import catalog  # noqa: E402
from canvas.sandbox_store import get_store  # noqa: E402

CARDS = catalog.load_catalog()["cards"]
LEGEND = next(c["card_id"] for c in CARDS if c["rarity"] == "Legendary")
ADV = [c["card_id"] for c in CARDS if c["theme"] == "Adventure"]
SPELL, TANK = ADV[0], ADV[1]


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        plugins = self.tmp / "plugins"
        for pid in ("card_lab", "test_resources", "energy_lab"):
            shutil.copytree(ROOT / "plugins" / pid, plugins / pid)
        data = self.tmp / "data"
        self.config = ConfigStore(data / "config.json")
        self.config.set_connection({"player_id": "test-player-1"})
        self.m = PluginManager(plugins, data, self.config, ErrorLog(data / "logs"))
        self.m.start()
        for pid in ("card_lab", "test_resources", "energy_lab"):
            self.m.enable(pid)
            self.assertEqual(self.m.records[pid].state, ENABLED, pid)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def call(self, op, **params):
        return self.m.server_call(op, params)

    def store(self):
        return get_store(self.tmp / "data" / "sandbox" / "world.json")

    def test_card_lab(self):
        m = self.m
        self.assertTrue(m.panel("card_lab"))
        m.run_action("card_lab", "give", {"card_id": LEGEND, "copies": 2, "level": 0, "player_id": ""})
        owned = {c["card_id"]: c for c in self.call("player.cards.get", player_id="test-player-1")}
        self.assertEqual(owned[LEGEND]["copies"], 2)
        m.run_action("card_lab", "set_level", {"card_id": LEGEND, "level": 7, "player_id": ""})
        with self.assertRaises(PluginRequestError):
            m.run_action("card_lab", "set_level", {"card_id": LEGEND, "level": 8, "player_id": ""})
        with self.assertRaises(PluginRequestError):
            m.run_action("card_lab", "give", {"card_id": "no_such_card", "copies": 1, "level": 0, "player_id": ""})
        # A deck with an unowned card is refused while the rule is off...
        with self.assertRaises(PluginRequestError):
            m.run_action("card_lab", "save_deck", {"deck_id": "d1", "name": "D", "card_ids": SPELL, "player_id": ""})
        # ...and accepted after giving every card.
        m.run_action("card_lab", "give_all", {"max_level": True, "player_id": ""})
        owned = {c["card_id"]: c for c in self.call("player.cards.get", player_id="test-player-1")}
        self.assertEqual(len(owned), len([c for c in CARDS if c.get("collectible", True)]))
        self.assertTrue(all(c["level"] == 7 for c in owned.values()))
        deck = m.run_action("card_lab", "save_deck",
                            {"deck_id": "d1", "name": "D", "card_ids": f"{SPELL}, {TANK}", "player_id": ""})
        self.assertEqual(deck[0]["items"]["Cards"], f"{SPELL}, {TANK}")
        m.run_action("card_lab", "remove", {"card_id": SPELL, "player_id": ""})
        owned = {c["card_id"] for c in self.call("player.cards.get", player_id="test-player-1")}
        self.assertNotIn(SPELL, owned)

    def test_test_resources(self):
        m = self.m
        m.run_action("test_resources", "set", {"resource": "coins", "amount": 500, "player_id": ""})
        m.run_action("test_resources", "add", {"resource": "coins", "delta": -200, "player_id": ""})
        self.assertEqual(self.call("player.resources.get", player_id="test-player-1")["coins"], 300)
        with self.assertRaises(PluginRequestError):
            m.run_action("test_resources", "add", {"resource": "coins", "delta": -1000, "player_id": ""})
        m.run_action("test_resources", "preset", {"preset": "large", "player_id": ""})
        self.assertEqual(set(self.call("player.resources.get", player_id="test-player-1").values()), {1000000})
        m.update_settings("test_resources", {"max_amount": 10})
        with self.assertRaises(PluginRequestError):
            m.run_action("test_resources", "set", {"resource": "coins", "amount": 11, "player_id": ""})
        rules = m.run_action("test_resources", "rule", {"rule": "ignore_resource_costs", "value": True})
        self.assertEqual(rules[0]["items"]["ignore_resource_costs"], "on")

    def test_energy_lab(self):
        m = self.m
        m.run_action("energy_lab", "profile", {"profile": "Fast testing", "refill": True, "player_id": ""})
        energy = self.call("player.energy.get", player_id="test-player-1")
        self.assertEqual((energy["max"], energy["regen_seconds"], energy["current"]), (20, 1, 20))
        m.run_action("energy_lab", "set", {"current": 0, "max": -1, "regen_seconds": -1, "player_id": ""})
        m.run_action("energy_lab", "refill", {"player_id": ""})
        self.assertEqual(self.call("player.energy.get", player_id="test-player-1")["current"], 20)
        with self.assertRaises(PluginRequestError):
            m.run_action("energy_lab", "set", {"current": -1, "max": -1, "regen_seconds": -1, "player_id": ""})
        self.assertIn("regen_readable", m.panel("energy_lab")[0]["items"])


if __name__ == "__main__":
    unittest.main()


class TesterAccessTests(unittest.TestCase):
    """Plugins respect per-account rules and the limits a tester token reports."""

    setUp = PluginTests.setUp
    tearDown = PluginTests.tearDown
    call = PluginTests.call
    store = PluginTests.store

    def test_per_account_rules_only_change_that_player(self):
        out = self.m.run_action("test_resources", "rule", {"rule": "ignore_resource_costs", "value": True, "player_id": ""})
        self.assertIn("test-player-1", out[0]["title"])
        self.assertFalse(self.store().call("server.rules.get", {})["ignore_resource_costs"])
        self.assertTrue(self.call("player.rules.get", player_id="test-player-1")["ignore_resource_costs"])
        # The account rule lets this player's deck use unowned cards.
        self.call("player.rules.set", player_id="test-player-1", rule="allow_any_card_in_decks", value=True)
        self.m.run_action("card_lab", "save_deck",
                          {"deck_id": "d1", "name": "D", "card_ids": SPELL, "player_id": ""})

    def test_limits_from_tester_access(self):
        self.m.server_access = {"role": "tester", "name": "t", "players": ["test-player-1"],
                                "limits": {"max_card_level": 3, "max_resource_amount": 500,
                                           "resource_limits": {"cash": 50}}}
        self.m.run_action("card_lab", "give_all", {"max_level": True, "player_id": ""})
        levels = {c["level"] for c in self.call("player.cards.get", player_id="test-player-1")}
        self.assertEqual(levels, {3})
        with self.assertRaises(PluginRequestError):
            self.m.run_action("card_lab", "set_level", {"card_id": TANK, "level": 4, "player_id": ""})
        with self.assertRaises(PluginRequestError):
            self.m.run_action("test_resources", "set", {"resource": "cash", "amount": 51, "player_id": ""})
        out = self.m.run_action("test_resources", "preset", {"preset": "large", "player_id": ""})
        self.assertEqual(out[0]["items"]["cash"], 50)
        self.assertEqual(out[0]["items"]["coins"], 500)
