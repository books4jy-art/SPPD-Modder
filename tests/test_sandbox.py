"""Tests for the SPPD sandbox: game systems, the sandbox store and its local token authority."""

import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from canvas.connectors.base import ConnectorError  # noqa: E402
from canvas.connectors.http_admin import HttpAdminConnector  # noqa: E402
from canvas.connectors.sandbox import SandboxConnector  # noqa: E402
from canvas.game import catalog, economy, energy  # noqa: E402
from canvas.sandbox_authority import AccessDenied, SandboxAuthority  # noqa: E402
from canvas.sandbox_store import OpError, SandboxStore  # noqa: E402
from tools.reference_admin_server import make_server  # noqa: E402

CARDS = catalog.load_catalog()["cards"]
BY_ID = catalog.index(CARDS)
P = {"player_id": "test-player-1"}


def theme_cards(theme, n):
    return [c["card_id"] for c in CARDS if c["theme"] == theme][:n]


class GameSystemTests(unittest.TestCase):
    def test_card_database(self):
        self.assertGreater(len(CARDS), 150)
        self.assertEqual({c["theme"] for c in CARDS}, set(catalog.THEMES))
        self.assertEqual({c["rarity"] for c in CARDS}, set(catalog.RARITIES))
        for c in CARDS:
            self.assertTrue(c["card_id"] and c["name"] and c["source"].startswith("https://"))

    def test_deck_rules(self):
        ok = theme_cards("Adventure", 6) + theme_cards("Sci-Fi", 4) + theme_cards("Neutral", 2)
        self.assertEqual(catalog.check_deck(ok, BY_ID), [])
        self.assertTrue(catalog.check_deck(ok[:5], BY_ID))  # warning: not full
        with self.assertRaises(catalog.RuleError):
            catalog.check_deck(ok + theme_cards("Fantasy", 1), BY_ID)  # 13 cards
        with self.assertRaises(catalog.RuleError):
            catalog.check_deck(ok[:10] + theme_cards("Mystical", 1), BY_ID)  # 3 themes
        with self.assertRaises(catalog.RuleError):
            catalog.check_deck([ok[0], ok[0]], BY_ID)

    def test_upgrade_costs(self):
        card = dict(BY_ID[theme_cards("Fantasy", 1)[0]], rarity="Epic")
        cost = economy.upgrade_cost(card, 3, economy.DEFAULT_UPGRADE_COSTS)
        self.assertEqual(cost["coins"], 1200)
        self.assertEqual(cost["fantasy_gold"], 3)
        wallet = {"coins": 1000}
        with self.assertRaises(catalog.RuleError):
            economy.pay(wallet, cost)
        self.assertEqual(wallet["coins"], 1000)

    def test_battle_energy(self):
        deck = theme_cards("Adventure", 12)
        b = energy.new_battle("d", deck, start=8, maximum=10, regen_seconds=2, seed=1, now=100.0)
        self.assertEqual(len(b["hand"]), catalog.HAND_SIZE)
        self.assertEqual(energy.energy_now(b, 100.0), 8)
        self.assertEqual(energy.energy_now(b, 102.0), 9)
        self.assertEqual(energy.energy_now(b, 200.0), 10)  # capped
        spell = {"card_id": b["hand"][0], "name": "X", "cost": 4}
        energy.play(b, spell, 4, spell=True, now=200.0)
        self.assertEqual(energy.energy_now(b, 200.0), 6)
        self.assertEqual(b["queue"][-1], spell["card_id"])  # spells return to the deck at once
        unit = {"card_id": b["hand"][0], "name": "Y"}
        with self.assertRaises(catalog.RuleError):
            energy.play(b, unit, 9, spell=False, now=200.0)  # not enough energy
        energy.play(b, unit, 2, spell=False, now=200.0)
        self.assertEqual(len(b["field"]), 1)
        energy.defeat(b, b["field"][0]["uid"])
        self.assertIn(unit["card_id"], b["queue"])
        energy.set_energy(b, now=200.0, overtime=True)
        self.assertEqual(energy.energy_now(b, 201.0), 5)  # 4 + 1 point in 1 s at double rate
        energy.refill(b, now=201.0)
        self.assertEqual(energy.energy_now(b, 201.0), 10)


class SandboxStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.s = SandboxStore(self.tmp / "world.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_persists_between_sessions(self):
        self.s.call("player.resources.set", {**P, "resource": "cash", "amount": 77})
        again = SandboxStore(self.tmp / "world.json")
        self.assertEqual(again.call("player.resources.get", P)["cash"], 77)

    def test_old_placeholder_world_is_kept_and_replaced(self):
        old = self.tmp / "old" / "world.json"
        old.parent.mkdir()
        old.write_text(json.dumps({"card_catalog": [], "players": {}}))
        store = SandboxStore(old)
        self.assertEqual(store.world["schema"], 2)
        self.assertTrue((old.parent / "world.v1.json").exists())

    def test_rules_change_behaviour(self):
        card = theme_cards("Adventure", 1)[0]
        self.s.owner_action("card.unlock", {**P, "card_id": card})
        self.s.owner_action("wallet.set", {**P, "resource": "coins", "amount": 0})
        with self.assertRaises(OpError):
            self.s.owner_action("card.upgrade", {**P, "card_id": card})
        self.s.call("player.rules.set", {**P, "rule": "ignore_resource_costs", "value": True})
        view = self.s.owner_action("card.upgrade", {**P, "card_id": card})
        self.assertEqual(next(c for c in view["player"]["cards"] if c["card_id"] == card)["level"], 2)
        # Free energy: an expensive card can be played with no energy.
        deck = theme_cards("Adventure", 12)
        self.s.call("player.rules.set", {**P, "rule": "allow_any_card_in_decks", "value": True})
        self.s.call("player.decks.set", {**P, "deck_id": "d", "card_ids": deck})
        self.s.call("player.energy.set", {**P, "current": 0})
        self.s.owner_action("battle.start", {**P, "deck_id": "d"})
        hand = self.s.view()["player"]["battle"]["hand"]
        dear = max(hand, key=lambda c: BY_ID[c]["cost"] or 0)
        with self.assertRaises(OpError):
            self.s.owner_action("battle.play", {**P, "card_id": dear})
        self.s.call("player.rules.set", {**P, "rule": "ignore_energy_costs", "value": True})
        self.s.owner_action("battle.play", {**P, "card_id": dear})

    def test_resource_caps_and_starting_balances(self):
        self.s.owner_action("settings.set", {"values": {"resource_caps": {"cash": 10},
                                                         "starting_resources": {"coins": 42}}})
        with self.assertRaises(OpError):
            self.s.call("player.resources.set", {**P, "resource": "cash", "amount": 11})
        self.s.owner_action("player.reset", P)
        self.assertEqual(self.s.call("player.resources.get", P)["coins"], 42)


class SandboxAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.world = self.tmp / "sandbox" / "world.json"
        self.auth = SandboxAuthority(self.world.parent)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def connect(self):
        conn = SandboxConnector(self.world)
        return conn, conn.connect()

    def test_default_identity_created_and_only_hash_stored(self):
        conn, info = self.connect()
        self.assertEqual(info["access"]["role"], "tester")
        self.assertEqual(info["access"]["authority"], "local sandbox")
        token = self.auth.credentials()["token"]
        self.assertNotIn(token, (self.world.parent / "authority.json").read_text())
        self.assertNotIn("server.rules.set", info["capabilities"])
        self.assertNotIn("player.create", info["capabilities"])

    def test_permissions_limits_and_log(self):
        self.auth.issue("limited", ["test-player-1"], ["resources", "energy"],
                        {"max_resource_amount": 500, "resource_limits": {"cash": 50}, "max_energy": 12,
                         "min_regen_seconds": 2})
        conn, info = self.connect()
        self.assertNotIn("player.cards.set", info["capabilities"])
        conn.call("player.resources.set", {**P, "resource": "coins", "amount": 500})
        for op, params in [("player.resources.set", {**P, "resource": "coins", "amount": 501}),
                           ("player.resources.set", {**P, "resource": "cash", "amount": 51}),
                           ("player.energy.set", {**P, "max": 13}),
                           ("player.energy.set", {**P, "regen_seconds": 1}),
                           ("player.cards.set", {**P, "card_id": CARDS[0]["card_id"], "copies": 1}),
                           ("player.resources.get", {"player_id": "someone-else"})]:
            with self.assertRaises(ConnectorError) as ctx:
                conn.call(op, params)
            self.assertEqual(ctx.exception.code, "forbidden", op)
        conn.call("player.energy.set", {**P, "max": 12, "current": 12, "regen_seconds": 2})
        log = self.auth.recent_log()
        self.assertTrue(any(e["ok"] for e in log) and any(not e["ok"] for e in log))

    def test_revoke_regenerate_expiry(self):
        conn, _ = self.connect()
        self.auth.revoke("local-tester")
        with self.assertRaises(ConnectorError) as ctx:
            conn.call("player.resources.get", P)
        self.assertEqual(ctx.exception.code, "unauthorized")
        old = self.auth.issue("t2", ["test-player-1"], ["resources"], {})
        new = self.auth.regenerate("t2")
        with self.assertRaises(AccessDenied):
            self.auth.identify(old)
        self.auth.identify(new)
        self.auth.issue("t3", ["test-player-1"], ["resources"], {}, expires="2020-01-01")
        with self.assertRaises(AccessDenied):
            self.auth.identify(self.auth.credentials()["token"], today=date(2026, 1, 1))

    def test_sandbox_token_is_useless_against_another_server(self):
        self.connect()
        token = self.auth.credentials()["token"]
        server = make_server(SandboxStore(self.tmp / "other" / "world.json"), "operator-token", port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            # SPPD Modder refuses to send it at all...
            with self.assertRaises(ConnectorError) as ctx:
                HttpAdminConnector(url, token)
            self.assertEqual(ctx.exception.code, "sandbox_token")
            # ...and a server that is sent it anyway (by another tool) does not accept it.
            req = urllib.request.Request(url + "/admin/v1/capabilities", headers={"Authorization": "Bearer " + token})
            with self.assertRaises(urllib.error.HTTPError) as http:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(http.exception.code, 401)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
