"""A workload the AST loop-depth heuristic alone would get wrong.

There is not a single nested loop here, so static analysis sees O(n). The
recursion check catches the branching, and the empirical curve fit confirms it:
run ``benchmark run examples/exponential.py --sizes 18,20,22,24,26`` and watch
the O(2^n) model win.

HARNESS_N is the Fibonacci index, so keep it small.
"""

import os

N = int(os.environ.get("HARNESS_N", "24"))


def fib(n):
    """Two self-calls per invocation, no cache: O(2^n)."""
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)


def main():
    value = fib(N)
    print("fib(%d) = %d" % (N, value))


if __name__ == "__main__":
    main()
