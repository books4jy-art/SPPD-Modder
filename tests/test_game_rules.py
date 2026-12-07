"""Game rules of the SPPD sandbox: catalogue integrity, decks, upgrades, resources, energy.

Each test names the rule it checks; see canvas/game/facts.py for which rules are documented on
the fan wiki and which are assumptions.
"""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from canvas.game import catalog, economy, energy, facts  # noqa: E402
from canvas.sandbox_store import OpError, SandboxStore  # noqa: E402

DATA = json.loads(catalog.DATA_FILE.read_text(encoding="utf-8"))
CARDS = catalog.load_catalog()["cards"]
BY_ID = catalog.index(CARDS)
P = {"player_id": "test-player-1"}


def pick(theme, n, collectible=True):
    ids = [c["card_id"] for c in CARDS if c["theme"] == theme and c.get("collectible", True) == collectible]
    assert len(ids) >= n, (theme, n)
    return ids[:n]


class CatalogueTests(unittest.TestCase):
    def test_no_duplicates(self):
        for field in ("card_id", "name", "source"):
            values = [c[field] for c in CARDS]
            self.assertEqual(len(values), len(set(values)), f"duplicate {field}")
        lower = [c["name"].lower() for c in CARDS]
        self.assertEqual(len(lower), len(set(lower)), "names differing only in capitals")

    def test_every_entry_is_well_formed(self):
        for c in CARDS:
            with self.subTest(card=c["name"]):
                self.assertIn(c["theme"], catalog.THEMES)
                self.assertIn(c["rarity"], catalog.RARITIES)
                self.assertTrue(c["class"] in catalog.CLASSES or "class" in c["uncertain"])
                if c["cost"] is None:
                    self.assertIn("cost", c["uncertain"])
                else:
                    self.assertTrue(0 <= c["cost"] <= 10)
                if c["unlocked_at_rank"] is None:
                    self.assertIn("unlocked_at_rank", c["uncertain"])
                self.assertNotIn("*", c["name"])  # no censored names
                self.assertTrue(c["source"].startswith("https://southparkphonedestroyer.fandom.com/wiki/"))
                self.assertEqual(c["kind"] == "summon", c["collectible"] is False)

    def test_counts_and_summons(self):
        collectible = [c for c in CARDS if c["collectible"]]
        self.assertEqual(len(CARDS), 178)
        self.assertEqual(len(collectible), 174)
        self.assertEqual({c["name"] for c in CARDS if not c["collectible"]},
                         {"A Cock", "Crusader", "Potted Plant", "Snake"})
        for theme in catalog.THEMES:
            self.assertGreaterEqual(len([c for c in collectible if c["theme"] == theme]), 20, theme)

    def test_renamed_ids_point_to_cards(self):
        for old, new in DATA.get("renamed", {}).items():
            self.assertNotIn(old, BY_ID)
            self.assertIn(new, BY_ID)

    def test_facts_registry(self):
        ids = [f["id"] for f in facts.FACTS]
        self.assertEqual(len(ids), len(set(ids)))
        for f in facts.FACTS:
            self.assertIn(f["status"], facts.STATUSES)
            if f["status"] == "documented":
                self.assertTrue(f["source"].startswith("https://"), f["id"])
        by_id = {f["id"]: f for f in facts.FACTS}
        # Values used by the code must match what the registry says about them.
        self.assertEqual(by_id["deck_size"]["value"], catalog.DECK_SIZE)
        self.assertEqual(by_id["deck_themes"]["value"], catalog.MAX_THEMES)
        self.assertEqual(by_id["hand_size"]["value"], catalog.HAND_SIZE)
        self.assertEqual(by_id["energy_start"]["value"], energy.DEFAULT_START)
        self.assertEqual(by_id["energy_max"]["value"], energy.DEFAULT_MAX)
        self.assertEqual(by_id["energy_double"]["value"], energy.OVERTIME_FACTOR)
        self.assertEqual(by_id["energy_regen"]["value"], energy.DEFAULT_REGEN_SECONDS)
        self.assertEqual(by_id["energy_regen"]["status"], "assumption")
        self.assertEqual(by_id["max_level"]["value"], catalog.DEFAULT_MAX_LEVEL)
        self.assertEqual(by_id["max_level"]["status"], "assumption")


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.s = SandboxStore(self.tmp / "world.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def own(self, ids):
        for cid in ids:
            self.s.owner_action("card.unlock", {**P, "card_id": cid})

    def deck(self, ids, deck_id="d"):
        return self.s.call("player.decks.set", {**P, "deck_id": deck_id, "card_ids": ids})

    def bad(self, *args, fn=None):
        with self.assertRaises(OpError) as ctx:
            (fn or self.s.call)(*args)
        return ctx.exception


class DeckRuleTests(StoreCase):
    def setUp(self):
        super().setUp()
        self.adv, self.sci, self.neu = pick("Adventure", 8), pick("Sci-Fi", 6), pick("Neutral", 6)
        self.own(self.adv + self.sci + self.neu + pick("Fantasy", 1))

    def test_full_two_theme_deck_with_neutral(self):
        deck = self.deck(self.adv[:6] + self.sci[:4] + self.neu[:2])
        self.assertEqual(len(deck["card_ids"]), 12)
        self.assertEqual(deck["warnings"], [])

    def test_neutral_only_and_partial_decks_are_allowed_with_a_warning(self):
        self.assertEqual(self.deck(self.neu)["warnings"], ["the deck has 6 of 12 cards"])

    def test_too_many_cards(self):
        self.bad("player.decks.set", {**P, "deck_id": "d", "card_ids": self.adv + self.sci[:5]})

    def test_third_theme(self):
        e = self.bad("player.decks.set", {**P, "deck_id": "d", "card_ids": self.adv[:5] + self.sci[:5] + pick("Fantasy", 1)})
        self.assertIn("at most 2 themes", str(e))

    def test_duplicate_card(self):
        self.bad("player.decks.set", {**P, "deck_id": "d", "card_ids": [self.adv[0], self.adv[0]]})

    def test_unknown_and_malformed_ids(self):
        self.bad("player.decks.set", {**P, "deck_id": "d", "card_ids": ["no_such_card"]})
        self.bad("player.decks.set", {**P, "deck_id": "d", "card_ids": [1, 2]})
        self.bad("player.decks.set", {**P, "deck_id": "", "card_ids": self.neu})
        self.bad("player.decks.set", {**P, "deck_id": "x" * 41, "card_ids": self.neu})
        self.bad("player.decks.set", {**P, "deck_id": "d", "card_ids": "a,b"})

    def test_unowned_cards_unless_rule(self):
        locked = pick("Adventure", 10)[9]
        self.bad("player.decks.set", {**P, "deck_id": "d", "card_ids": [locked]})
        self.s.call("player.rules.set", {**P, "rule": "allow_any_card_in_decks", "value": True})
        self.deck([locked])

    def test_summons_never_go_in_decks(self):
        summon = next(c["card_id"] for c in CARDS if not c["collectible"])
        self.s.call("player.rules.set", {**P, "rule": "allow_any_card_in_decks", "value": True})
        self.bad("player.decks.set", {**P, "deck_id": "d", "card_ids": [summon]})
        e = self.bad("card.unlock", {**P, "card_id": summon}, fn=self.s.owner_action)
        self.assertIn("summoned", str(e))

    def test_configurable_size_and_switch_off(self):
        self.s.owner_action("settings.set", {"values": {"deck_size": 3, "max_themes": 1}})
        self.bad("player.decks.set", {**P, "deck_id": "d", "card_ids": self.adv[:4]})
        self.bad("player.decks.set", {**P, "deck_id": "d", "card_ids": self.adv[:1] + self.sci[:1]})
        self.s.owner_action("settings.set", {"values": {"enforce_deck_rules": False}})
        self.deck(self.adv + self.sci)
        self.bad("player.decks.set", {**P, "deck_id": "d", "card_ids": ["no_such_card"]})

    def test_removing_a_card_removes_it_from_decks(self):
        self.deck(self.adv[:3])
        self.s.owner_action("card.remove", {**P, "card_id": self.adv[0]})
        self.assertEqual(self.s.call("player.decks.get", P)[0]["card_ids"], self.adv[1:3])


class UpgradeTests(StoreCase):
    def card(self, rarity, theme=None):
        return next(c for c in CARDS if c["rarity"] == rarity and c["collectible"] and (theme is None or c["theme"] == theme))

    def test_cost_grows_with_level_and_uses_theme_materials(self):
        card = self.card("Legendary", "Mystical")
        self.assertEqual(economy.upgrade_cost(card, 1, economy.DEFAULT_UPGRADE_COSTS),
                         {"coins": 800, "mystical_bronze": 5, "mystical_silver": 3, "mystical_gold": 2})
        self.assertEqual(economy.upgrade_cost(card, 4, economy.DEFAULT_UPGRADE_COSTS)["coins"], 3200)
        neutral = self.card("Common", "Neutral")
        self.assertEqual(economy.upgrade_cost(neutral, 2, economy.DEFAULT_UPGRADE_COSTS),
                         {"coins": 200, "neutral_bronze": 4})

    def test_upgrade_pays_exactly_and_stops_at_max_level(self):
        card = self.card("Common", "Adventure")
        self.own([card["card_id"]])
        self.s.owner_action("settings.set", {"values": {"max_card_level": 3}})
        before = self.s.call("player.resources.get", P)
        self.s.owner_action("card.upgrade", {**P, "card_id": card["card_id"]})
        after = self.s.call("player.resources.get", P)
        self.assertEqual(before["coins"] - after["coins"], 100)
        self.assertEqual(before["adventure_bronze"] - after["adventure_bronze"], 2)
        self.s.owner_action("card.upgrade", {**P, "card_id": card["card_id"]})
        e = self.bad("card.upgrade", {**P, "card_id": card["card_id"]}, fn=self.s.owner_action)
        self.assertIn("maximum level 3", str(e))

    def test_not_enough_resources_changes_nothing(self):
        card = self.card("Epic")
        self.own([card["card_id"]])
        self.s.owner_action("wallet.set", {**P, "resource": "coins", "amount": 399})
        before = self.s.call("player.resources.get", P)
        self.bad("card.upgrade", {**P, "card_id": card["card_id"]}, fn=self.s.owner_action)
        self.assertEqual(self.s.call("player.resources.get", P), before)
        self.assertEqual(self.s.call("player.cards.get", P)[0]["level"], 1)

    def test_locked_card_and_free_rule(self):
        card = self.card("Rare")
        self.bad("card.upgrade", {**P, "card_id": card["card_id"]}, fn=self.s.owner_action)
        self.own([card["card_id"]])
        self.s.owner_action("wallet.set", {**P, "resource": "coins", "amount": 0})
        self.s.call("player.rules.set", {**P, "rule": "ignore_resource_costs", "value": True})
        self.s.owner_action("card.upgrade", {**P, "card_id": card["card_id"]})
        self.assertEqual(self.s.call("player.resources.get", P)["coins"], 0)

    def test_lowering_max_level_lowers_cards(self):
        card = self.card("Common")
        self.s.call("player.cards.set", {**P, "card_id": card["card_id"], "copies": 1, "level": 7})
        self.s.owner_action("settings.set", {"values": {"max_card_level": 4}})
        self.assertEqual(self.s.call("player.cards.get", P)[0]["level"], 4)
        self.bad("player.cards.set", {**P, "card_id": card["card_id"], "level": 5})
        self.bad("player.cards.set", {**P, "card_id": card["card_id"], "level": 0})


class ResourceLimitTests(StoreCase):
    def test_values_are_whole_non_negative_known_resources(self):
        for amount in (-1, 1.5, "10", True, None):
            self.bad("player.resources.set", {**P, "resource": "coins", "amount": amount})
        self.bad("player.resources.set", {**P, "resource": "gems", "amount": 1})
        self.bad("player.resources.set", {**P, "amount": 1})

    def test_caps_apply_to_sets_adjustments_and_existing_balances(self):
        self.s.owner_action("wallet.set", {**P, "resource": "cash", "amount": 500})
        self.s.owner_action("settings.set", {"values": {"resource_caps": {"cash": 200}}})
        self.assertEqual(self.s.call("player.resources.get", P)["cash"], 200)
        self.bad("player.resources.set", {**P, "resource": "cash", "amount": 201})
        self.bad("wallet.adjust", {**P, "resource": "cash", "delta": 1}, fn=self.s.owner_action)
        self.s.owner_action("wallet.adjust", {**P, "resource": "cash", "delta": -50})
        self.s.owner_action("settings.set", {"values": {"resource_caps": {}}})
        self.s.call("player.resources.set", {**P, "resource": "cash", "amount": 10 ** 9})

    def test_bad_settings_are_refused(self):
        for values in ({"resource_caps": {"cash": -1}}, {"resource_caps": {"gems": 1}},
                       {"starting_resources": {"coins": "lots"}}, {"max_card_level": 0},
                       {"deck_size": True}, {"no_such_setting": 1}, {"resource_caps": []}):
            self.bad("settings.set", {"values": values}, fn=self.s.owner_action)

    def test_starting_balances_apply_to_new_players(self):
        self.s.owner_action("settings.set", {"values": {"starting_resources": {"coins": 7, "cash": 0}}})
        self.s.owner_action("player.create", {"player_id": "p2"})
        res = self.s.call("player.resources.get", {"player_id": "p2"})
        self.assertEqual((res["coins"], res["cash"]), (7, 0))


class EnergyTests(unittest.TestCase):
    def battle(self, **kw):
        args = dict(start=8, maximum=10, regen_seconds=3, seed=7, now=0.0)
        args.update(kw)
        return energy.new_battle("d", pick("Adventure", 12), **args)

    def test_regeneration_is_continuous_and_capped(self):
        b = self.battle()
        self.assertEqual(energy.energy_now(b, 0.0), 8)
        self.assertAlmostEqual(energy.energy_now(b, 1.5), 8.5)
        self.assertEqual(energy.energy_now(b, 6.0), 10)
        self.assertEqual(energy.energy_now(b, 600.0), 10)

    def test_start_above_max_is_capped(self):
        self.assertEqual(energy.energy_now(self.battle(start=15), 0.0), 10)

    def test_overtime_doubles_from_the_moment_it_starts(self):
        b = self.battle(start=0)
        self.assertEqual(energy.energy_now(b, 3.0), 1)
        energy.set_energy(b, now=3.0, overtime=True)
        self.assertEqual(energy.energy_now(b, 3.0), 1)  # nothing gained retroactively
        self.assertEqual(energy.energy_now(b, 6.0), 3)  # 2 points in 3 s
        self.assertEqual(energy.energy_now(b, 60.0), 10)  # still capped
        energy.set_energy(b, now=60.0, overtime=False, current=0)
        self.assertEqual(energy.energy_now(b, 63.0), 1)

    def test_changing_regen_or_max_keeps_what_was_earned(self):
        b = self.battle(start=0)
        energy.set_energy(b, now=6.0, regen_seconds=1)
        self.assertEqual(energy.energy_now(b, 6.0), 2)
        self.assertEqual(energy.energy_now(b, 8.0), 4)
        energy.set_energy(b, now=8.0, maximum=3)
        self.assertEqual(energy.energy_now(b, 8.0), 3)

    def test_playing_costs_energy_and_cycles_cards(self):
        b = self.battle(start=10)
        card = BY_ID[b["hand"][0]]
        drawn = b["queue"][0]
        energy.play(b, card, 4, spell=False, now=0.0)
        self.assertEqual(energy.energy_now(b, 0.0), 6)
        self.assertIn(drawn, b["hand"])
        self.assertEqual(len(b["hand"]), 5)
        with self.assertRaises(catalog.RuleError):
            energy.play(b, card, 0, spell=False, now=0.0)  # no longer in hand
        with self.assertRaises(catalog.RuleError):
            energy.play(b, BY_ID[b["hand"][0]], 7, spell=False, now=0.0)
        energy.play(b, BY_ID[b["hand"][0]], 6, spell=False, now=0.0)  # exactly enough
        self.assertEqual(energy.energy_now(b, 0.0), 0)

    def test_defeated_unit_returns_with_custom_hand_size(self):
        b = energy.new_battle("d", pick("Adventure", 3), 10, 10, 3, hand_size=3, seed=1, now=0.0)
        energy.play(b, BY_ID[b["hand"][0]], 0, spell=False, now=0.0)
        uid = b["field"][0]["uid"]
        energy.defeat(b, uid)
        self.assertEqual(len(b["hand"]), 3)
        with self.assertRaises(catalog.RuleError):
            energy.defeat(b, uid)


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "world.json"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_card_list_update_migrates_saved_worlds(self):
        s = SandboxStore(self.path)
        keep = pick("Neutral", 1)[0]
        s.call("player.cards.set", {**P, "card_id": keep, "copies": 2, "level": 3})
        w = json.loads(self.path.read_text())
        coon = next(c for c in w["players"]["test-player-1"]["cards"])
        w["players"]["test-player-1"]["cards"] += [
            {"card_id": "the_c", "level": 4, "copies": 1},          # old id of The Coon
            {"card_id": "snake", "level": 1, "copies": 1},          # a summon owned by mistake
            {"card_id": "gone_card", "level": 1, "copies": 1}]      # no longer listed
        w["players"]["test-player-1"]["decks"] = [{"deck_id": "d", "name": "d", "card_ids": ["the_c", "gone_card", keep]}]
        w["catalog_fingerprint"] = "old"
        self.path.write_text(json.dumps(w))
        s = SandboxStore(self.path)
        owned = {c["card_id"]: c for c in s.call("player.cards.get", P)}
        self.assertEqual(owned["the_coon"]["level"], 4)
        self.assertEqual(owned[keep], coon)
        self.assertNotIn("snake", owned)
        self.assertNotIn("gone_card", owned)
        self.assertEqual(s.call("player.decks.get", P)[0]["card_ids"], ["the_coon", keep])
        self.assertIn("gone_card", " ".join(s.view()["notices"]))

    def test_damaged_file_is_kept_and_replaced(self):
        self.path.write_text('{"players": {"half a fi')
        s = SandboxStore(self.path)
        self.assertIn("test-player-1", s.world["players"])
        self.assertTrue(list(self.tmp.glob("world.damaged-*.json")))
        self.assertIn("damaged", s.view()["notices"][0])


if __name__ == "__main__":
    unittest.main()
