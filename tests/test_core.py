"""Slice A tests: contract API, fair trace, and attack behaviour.

Assertions are on relationships the simulation must exhibit (cover beats
no-cover, sparse correlation is easier, intersection punishes fixed pairs),
with margins wide enough to be about the mechanisms, not seed 42 noise.
"""

import json
import unittest

import veil

CONTRACT_KEYS = {
    "policy", "scenario", "seed", "users", "ticks", "real_messages",
    "delivered", "delivery_rate", "observer_accuracy", "observer_top1",
    "anonymity_set", "overhead_ratio", "cover_ratio", "wire_bytes",
    "useful_bytes", "mean_latency", "p95_latency", "intersection_accuracy",
}

_cache = {}


def run(policy, scenario="normal", seed=42, **kwargs):
    key = (policy, scenario, seed, tuple(sorted(kwargs.items())))
    if key not in _cache:
        _cache[key] = veil.run_simulation(policy, scenario, seed=seed, **kwargs)
    return _cache[key]


class TestApi(unittest.TestCase):
    def test_policies_and_scenarios(self):
        self.assertEqual(
            veil.POLICIES,
            ("plain_e2e", "tor_like", "veil", "veil_no_cover"))
        self.assertEqual(
            veil.SCENARIOS,
            ("normal", "sparse", "busy", "bursty",
             "small_network", "intersection"))

    def test_contract_keys_and_json(self):
        for policy in veil.POLICIES:
            result = run(policy)
            self.assertTrue(CONTRACT_KEYS.issubset(result), policy)
            self.assertEqual(result["policy"], policy)
            self.assertEqual(json.loads(json.dumps(result)), result)

    def test_unknown_policy_and_scenario_raise(self):
        with self.assertRaises(ValueError):
            veil.run_simulation("signal")
        with self.assertRaises(ValueError):
            veil.run_simulation("veil", scenario="rush_hour")
        with self.assertRaises(ValueError):
            veil.run_simulation("veil", users=1)
        with self.assertRaises(ValueError):
            veil.run_simulation("veil", ticks=0)

    def test_users_ticks_override(self):
        result = run("veil", users=12, ticks=60)
        self.assertEqual(result["users"], 12)
        self.assertEqual(result["ticks"], 60)
        self.assertAlmostEqual(result["chance_accuracy"], 1 / 11, places=6)


class TestDeterminismAndFairTrace(unittest.TestCase):
    def test_deterministic_per_seed(self):
        first = veil.run_simulation("veil", "normal", seed=7)
        second = veil.run_simulation("veil", "normal", seed=7)
        self.assertEqual(first, second)

    def test_different_seed_different_trace(self):
        self.assertNotEqual(run("veil", seed=1)["trace_digest"],
                            run("veil", seed=2)["trace_digest"])

    def test_identical_trace_across_policies(self):
        for scenario in ("normal", "sparse", "intersection"):
            digests = {run(p, scenario)["trace_digest"] for p in veil.POLICIES}
            messages = {run(p, scenario)["real_messages"] for p in veil.POLICIES}
            useful = {run(p, scenario)["useful_bytes"] for p in veil.POLICIES}
            self.assertEqual(len(digests), 1, scenario)
            self.assertEqual(len(messages), 1, scenario)
            self.assertEqual(len(useful), 1, scenario)


class TestObserverAttacks(unittest.TestCase):
    def test_plain_observer_is_perfect(self):
        result = run("plain_e2e")
        self.assertEqual(result["observer_accuracy"], 1.0)
        self.assertEqual(result["observer_top1"], 1.0)
        self.assertEqual(result["anonymity_set"], 1.0)
        self.assertEqual(result["mean_latency"], 1.0)

    def test_veil_observer_near_chance_in_normal(self):
        result = run("veil")
        self.assertLess(result["observer_accuracy"], 0.08)
        self.assertLess(result["observer_accuracy"],
                        4 * result["chance_accuracy"])
        self.assertGreater(result["anonymity_set"], 25)

    def test_no_cover_and_tor_are_far_worse_than_veil(self):
        veil_acc = run("veil")["observer_accuracy"]
        self.assertGreater(run("veil_no_cover")["observer_accuracy"],
                           veil_acc + 0.05)
        self.assertGreater(run("tor_like")["observer_accuracy"],
                           veil_acc + 0.05)

    def test_sparse_traffic_is_easier_to_correlate(self):
        # Fewer concurrent flows -> timing correlation has fewer candidates.
        self.assertGreater(run("tor_like", "sparse")["observer_accuracy"],
                           run("tor_like", "normal")["observer_accuracy"] + 0.1)
        self.assertGreater(
            run("veil_no_cover", "sparse")["observer_accuracy"],
            run("veil_no_cover", "normal")["observer_accuracy"] + 0.1)
        # ...while cover still holds the observer near chance.
        self.assertLess(run("veil", "sparse")["observer_accuracy"], 0.08)

    def test_small_network_anonymity_collapses(self):
        small = run("veil", "small_network")
        normal = run("veil", "normal")
        self.assertLess(small["anonymity_set"], normal["anonymity_set"] / 3)
        self.assertLessEqual(small["anonymity_set"], small["users"])
        self.assertGreater(small["observer_accuracy"],
                           normal["observer_accuracy"])

    def test_intersection_punishes_repeated_pairs(self):
        veil_inter = run("veil", "intersection")["intersection_accuracy"]
        veil_normal = run("veil", "normal")["intersection_accuracy"]
        # Cover gaps accumulate: fixed pairs are identified far above the
        # rotating-partner baseline, though cover still blunts the attack
        # relative to no-cover / tor-like.
        self.assertGreater(veil_inter, veil_normal + 0.1)
        self.assertGreater(
            run("veil_no_cover", "intersection")["intersection_accuracy"],
            veil_inter + 0.2)
        self.assertGreater(
            run("tor_like", "intersection")["intersection_accuracy"], 0.6)


class TestCostsAndDelivery(unittest.TestCase):
    def test_delivery_near_total(self):
        for policy in veil.POLICIES:
            self.assertGreaterEqual(run(policy)["delivery_rate"], 0.99, policy)
            self.assertLessEqual(run(policy)["delivered"],
                                 run(policy)["real_messages"], policy)

    def test_overhead_ordering(self):
        self.assertLess(run("plain_e2e")["overhead_ratio"], 1.5)
        self.assertGreater(run("veil")["overhead_ratio"], 5)
        self.assertGreater(run("veil")["overhead_ratio"],
                           run("veil_no_cover")["overhead_ratio"])
        self.assertGreater(run("veil_no_cover")["overhead_ratio"], 1)
        for policy in veil.POLICIES:
            result = run(policy)
            self.assertAlmostEqual(
                result["overhead_ratio"],
                result["wire_bytes"] / result["useful_bytes"], places=3)

    def test_sparse_cover_overhead_is_brutal(self):
        sparse = run("veil", "sparse")
        self.assertGreater(sparse["overhead_ratio"], 50)
        self.assertGreater(sparse["overhead_ratio"],
                           run("veil", "normal")["overhead_ratio"] * 3)
        self.assertGreater(sparse["cover_ratio"], 0.9)
        self.assertEqual(run("veil_no_cover", "sparse")["cover_ratio"], 0.0)
        self.assertEqual(run("plain_e2e", "sparse")["cover_ratio"], 0.0)

    def test_latency_cost_of_mixing(self):
        self.assertGreater(run("veil")["mean_latency"],
                           run("plain_e2e")["mean_latency"])
        self.assertGreater(run("tor_like")["mean_latency"],
                           run("plain_e2e")["mean_latency"])
        for policy in veil.POLICIES:
            result = run(policy)
            self.assertGreaterEqual(result["p95_latency"],
                                    result["mean_latency"])


if __name__ == "__main__":
    unittest.main()
