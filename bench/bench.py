#!/usr/bin/env python3
"""Veil Protocol benchmark: all policies x scenarios x seeds {1, 42, 1337}.

RESEARCH TOY -- NOT SECURE MESSAGING. This measures a simulation model
against a defined observer; it proves nothing about any real system.

Honesty rule (CONTRACT.md / SPEC.md section 11): if the simulation core
(``veil.run_simulation``) is absent, this script refuses with exit code 2
and writes nothing, rather than fabricating plausible results. A missing
``bench/results.json`` means "not measured yet", never "measured as zero".

Exit codes:
    0  benchmark ran; results written
    2  refused: simulation core absent (nothing written)
    1  benchmark failed (bad result shape, I/O error, ...)

Usage:
    python3 bench/bench.py [--output PATH]
"""

import argparse
import json
import os
import statistics
import sys
import tempfile

SEEDS = (1, 42, 1337)

# Keys every run_simulation result must carry (CONTRACT.md, Slice A).
REQUIRED_KEYS = (
    "policy", "scenario", "seed", "users", "ticks", "real_messages",
    "delivered", "delivery_rate", "observer_accuracy", "observer_top1",
    "anonymity_set", "overhead_ratio", "cover_ratio", "wire_bytes",
    "useful_bytes", "mean_latency", "p95_latency", "intersection_accuracy",
)

# Numeric metrics averaged into the per-(policy, scenario) summary.
SUMMARY_METRICS = (
    "delivery_rate", "observer_accuracy", "observer_top1", "anonymity_set",
    "overhead_ratio", "cover_ratio", "mean_latency", "p95_latency",
    "intersection_accuracy",
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_core():
    """Return the veil module, or None if the simulation core is absent.

    Absent includes the scaffold state where ``veil/`` exists as a bare
    namespace package with no ``run_simulation`` -- importing it succeeds
    but there is nothing to measure, so we refuse.
    """
    if REPO_ROOT not in sys.path:
        sys.path.insert(0, REPO_ROOT)
    try:
        import veil
    except Exception:
        return None
    if not callable(getattr(veil, "run_simulation", None)):
        return None
    if not getattr(veil, "POLICIES", None) or not getattr(veil, "SCENARIOS", None):
        return None
    return veil


def refuse():
    print(
        "bench: refusing to run -- simulation core absent "
        "(veil.run_simulation not found).\n"
        "bench: no results written. Fabricated numbers would be worse "
        "than none;\n"
        "bench: land Slice A (veil/) and re-run to measure for real.",
        file=sys.stderr,
    )
    return 2


def run_benchmark(veil):
    """Run the full grid. Returns the results dict; raises on bad shape."""
    runs = []
    for policy in veil.POLICIES:
        for scenario in veil.SCENARIOS:
            for seed in SEEDS:
                result = veil.run_simulation(policy, scenario=scenario, seed=seed)
                if not isinstance(result, dict):
                    raise ValueError(
                        f"run_simulation({policy!r}, {scenario!r}, seed={seed}) "
                        f"returned {type(result).__name__}, expected dict"
                    )
                missing = [k for k in REQUIRED_KEYS if k not in result]
                if missing:
                    raise ValueError(
                        f"run_simulation({policy!r}, {scenario!r}, seed={seed}) "
                        f"missing keys: {', '.join(missing)}"
                    )
                # Raises TypeError if not JSON-serialisable; better here
                # than halfway through writing the file.
                json.dumps(result)
                runs.append(result)
                print(
                    f"{policy:<16} {scenario:<16} seed={seed:<5} "
                    f"observer={result['observer_accuracy']:.3f} "
                    f"intersection={result['intersection_accuracy']:.3f} "
                    f"overhead={result['overhead_ratio']:.2f}x "
                    f"p95_latency={result['p95_latency']}"
                )

    summary = {}
    for policy in veil.POLICIES:
        summary[policy] = {}
        for scenario in veil.SCENARIOS:
            cell = [r for r in runs
                    if r["policy"] == policy and r["scenario"] == scenario]
            entry = {"runs": len(cell), "seeds": list(SEEDS)}
            for metric in SUMMARY_METRICS:
                values = [r[metric] for r in cell
                          if isinstance(r[metric], (int, float))]
                entry[metric + "_mean"] = (
                    statistics.fmean(values) if values else None
                )
            summary[policy][scenario] = entry

    return {
        "research_toy": (
            "RESEARCH TOY -- NOT SECURE MESSAGING. Simulation of a "
            "metadata model against a defined observer; not a security "
            "claim about any real system."
        ),
        "generated_by": "bench/bench.py",
        "policies": list(veil.POLICIES),
        "scenarios": list(veil.SCENARIOS),
        "seeds": list(SEEDS),
        "runs": runs,
        "summary": summary,
    }


def write_results(results, output_path):
    """Write JSON atomically: a crashed bench never leaves a half file
    that looks like a result."""
    directory = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(results, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp_path, output_path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run all Veil policies x scenarios x seeds {1,42,1337} "
                    "and write bench/results.json. Refuses (exit 2) if the "
                    "simulation core is absent."
    )
    parser.add_argument(
        "--output",
        default=os.path.join(REPO_ROOT, "bench", "results.json"),
        help="where to write results (default: bench/results.json)",
    )
    args = parser.parse_args(argv)

    veil = load_core()
    if veil is None:
        return refuse()

    try:
        results = run_benchmark(veil)
        write_results(results, args.output)
    except Exception as exc:  # bad shape, I/O, simulation error
        print(f"bench: failed: {exc}", file=sys.stderr)
        return 1

    print(f"bench: wrote {len(results['runs'])} runs to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
