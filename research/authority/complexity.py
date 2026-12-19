"""Measure the possible-winner kernel separately from scheduling and inference."""

import argparse
import csv
import random
from pathlib import Path
from time import process_time_ns

from research.authority.certificate import (
    HIDDEN,
    INVALID,
    PENDING,
    normalize,
    possible,
    possible_by_group,
)


def case(n, shape, seed):
    if shape == "difficult":
        # A large last group is too strong to overtake and contains a maximum
        # grade that prevents the last quarter from joining it as the winner.
        small = n // 3
        missing = n // 4
        return tuple(
            [(i, 0) for i in range(small)]
            + [(small, 2)] * (n - small - missing)
            + [(HIDDEN, PENDING)] * missing
        )
    rng = random.Random(seed + n * 91)
    state = []
    for _ in range(n):
        k = rng.randrange(5)
        if k < 2:
            state.append(((HIDDEN, INVALID)[k], PENDING))
        else:
            state.append((rng.randrange(1 + n // 4), rng.randint(-1, 2)))
    return normalize(tuple(state))


def measure(fn, state, reps):
    start = process_time_ns()
    for _ in range(reps):
        fn(state, 2)
    return (process_time_ns() - start) / reps


def records():
    # Skip the lru_cache so identical states do not reduce this to a cached lookup.
    quick = possible.__wrapped__
    for n in (3, 8, 16, 32, 64, 128, 256, 512):
        for shape in ("sample", "difficult"):
            for seed in range(7):
                state = case(n, shape, seed)
                if quick(state, 2) != possible_by_group(state, 2):
                    raise ValueError("different identity set")
                slow_n = max(1, 1400 // n**2)
                fast_n = max(1, 1500 // n)
                runs = [("linear", quick, fast_n), ("by_group", possible_by_group, slow_n)]
                row = dict(actors=n, shape=shape, seed=seed)
                for label, fn, count in runs[:: 1 if seed % 2 == 0 else -1]:
                    row[label] = round(measure(fn, state, count), 2)
                yield row


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    args = p.parse_args()
    with args.out.open("w", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["actors", "shape", "seed", "linear", "by_group"], lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(records())


if __name__ == "__main__":
    main()
