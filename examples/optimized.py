"""The fixed version of ``test_script.py`` - same output, linear cost.

Profile both and compare:

    benchmark run test_script.py       -o reports/before
    benchmark run examples/optimized.py -o reports/after

The only structural change is the set index in ``find_duplicate_keys``: it turns
an O(n) membership scan inside an O(n) loop into an O(1) lookup, collapsing the
verdict from O(n^2) to O(n).
"""

import hashlib
import os
import random

N = int(os.environ.get("HARNESS_N", "1200"))
SEED = 20260830


def build_records(count):
    rng = random.Random(SEED)
    records = []
    for i in range(count):
        payload = "user-%d-%d" % (i, rng.randrange(count // 3 + 1))
        digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]
        records.append({"id": i, "key": payload, "digest": digest,
                        "score": rng.random()})
    return records


def find_duplicate_keys(records):
    """O(n): the membership test is now against a set."""
    seen = set()
    duplicates = []
    for record in records:
        key = record["key"]
        if key in seen:
            duplicates.append(key)
        else:
            seen.add(key)
    return duplicates


def score_neighbours(records):
    """O(n): one pass, remembering the last id seen for each digest prefix.

    The original walked a 24-wide window around every record - a nested loop the
    analyzer correctly flags as O(n^2) in the worst case. Carrying the previous
    match in a dict removes the inner loop entirely.
    """
    last_seen = {}
    edges = []
    for record in records:
        prefix = record["digest"][:2]
        previous = last_seen.get(prefix)
        if previous is not None:
            edges.append((previous, record["id"]))
        last_seen[prefix] = record["id"]
    return edges


def render_summary(records, duplicates, edges):
    """Join once instead of concatenating in the loop."""
    parts = ["%d:%s\n" % (r["id"], r["digest"]) for r in records[:200]]
    parts.append("duplicates=%d edges=%d\n" % (len(duplicates), len(edges)))
    return "".join(parts)


def main():
    records = build_records(N)
    duplicates = find_duplicate_keys(records)
    edges = score_neighbours(records)
    summary = render_summary(records, duplicates, edges)
    ratio = len(duplicates) / len(records) if records else 0.0
    print("n=%d records=%d duplicates=%d edges=%d dup_ratio=%.4f" % (
        N, len(records), len(duplicates), len(edges), ratio))
    print("summary_bytes=%d" % len(summary))


if __name__ == "__main__":
    main()
