"""Fixture workload for the harness - deliberately imperfect.

This is the script CI profiles on every push. It is written the way a first
draft usually looks: it works, it is readable, and it hides an O(n^2) membership
scan plus a handful of textbook anti-patterns for the analyzer to find.

The workload size is read from ``HARNESS_N`` so the harness can sweep it and fit
an empirical growth curve. Any script can opt in the same way:

    N = int(os.environ.get("HARNESS_N", "1200"))
"""

import hashlib
import json          # unused - PBH002
import os
import random
from collections import OrderedDict  # unused - PBH002

N = int(os.environ.get("HARNESS_N", "1200"))
SEED = 20260830

# Mutated from inside a function - PBH009
TOTAL_SCANNED = 0


def build_records(count, cache=[]):  # mutable default - PBH007
    """Generate deterministic pseudo-records to profile against."""
    rng = random.Random(SEED)
    records = []
    for i in range(count):
        payload = "user-%d-%d" % (i, rng.randrange(count // 3 + 1))
        digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]
        records.append({"id": i, "key": payload, "digest": digest,
                        "score": rng.random()})
    return records


def find_duplicate_keys(records):
    """The hot spot: a linear scan of a growing list, once per record.

    Membership against a list is O(n), so doing it inside the loop makes the
    whole function O(n^2). Swapping ``seen`` for a set makes it O(n) - see
    examples/optimized.py for the fixed version.
    """
    global TOTAL_SCANNED
    seen = []
    duplicates = []
    for record in records:
        key = record["key"]
        if key in seen:              # O(n) inside a loop - PBH003
            duplicates.append(key)
        else:
            seen.append(key)
        TOTAL_SCANNED += 1
    return duplicates


def score_neighbours(records, window=24):
    """Compare each record against a fixed window of its neighbours."""
    edges = []
    for i in range(len(records)):        # range(len(x)) - PBH006
        base = records[i]
        for offset in range(1, window):  # nested loop, depth 2 - PBH001
            j = i + offset
            if j >= len(records):
                break
            other = records[j]
            if base["digest"][:2] == other["digest"][:2]:
                edges.append((base["id"], other["id"]))
    return edges


def render_summary(records, duplicates, edges):
    """Build the text summary by repeated concatenation."""
    text = ""
    for record in records[:200]:
        text += "%d:%s\n" % (record["id"], record["digest"])  # quadratic copy - PBH004
    text += "duplicates=%d edges=%d\n" % (len(duplicates), len(edges))
    return text


def main():
    records = build_records(N)
    duplicates = find_duplicate_keys(records)
    edges = score_neighbours(records)
    summary = render_summary(records, duplicates, edges)

    try:
        ratio = len(duplicates) / len(records)
    except:  # bare except - PBH008
        ratio = 0.0

    print("n=%d records=%d duplicates=%d edges=%d dup_ratio=%.4f" % (
        N, len(records), len(duplicates), len(edges), ratio))
    print("scanned=%d summary_bytes=%d" % (TOTAL_SCANNED, len(summary)))


if __name__ == "__main__":
    main()
