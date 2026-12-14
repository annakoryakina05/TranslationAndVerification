#!/usr/bin/env python3
"""Bounded example checks for the HW6 Hoare-logic exercises.

These checks catch implementation mistakes on finite ranges. They do not replace
the symbolic wp calculations and proofs in REPORT.md.
"""

from itertools import product
from math import gcd


class Violation(Exception):
    pass


def check(condition, message):
    if not condition:
        raise Violation(message)


def gcd_inv(x, y, a, b):
    return a > 0 and b > 0 and gcd(a, b) == gcd(x, y)


def gcd_sub(x, y):
    check(x > 0 and y > 0, "gcdSub precondition")
    a, b = x, y
    check(gcd_inv(x, y, a, b), "gcdSub invariant initialization")
    while a != b:
        variant_before = a + b
        check(variant_before > 0, "gcdSub variant positive")
        if a > b:
            a = a - b
        else:
            # This is the else branch: under a != b it implies b > a.
            b = b - a
        check(gcd_inv(x, y, a, b), f"gcdSub invariant: x={x}, y={y}, a={a}, b={b}")
        check(0 < a + b < variant_before, "gcdSub variant decreases")
    check(a == gcd(x, y) and a > 0, "gcdSub postcondition")
    return a


def count_inv(n, k, i, r):
    return (
        0 <= i <= n
        and 0 <= k <= n
        and ((i <= k and r == i) or (i > k and r == k))
    )


def count_below(n, k):
    check(n >= 0 and 0 <= k <= n, "countBelow precondition")
    i, r = 0, 0
    check(count_inv(n, k, i, r), "countBelow invariant initialization")
    while i < n:
        variant_before = n - i
        check(variant_before > 0, "countBelow variant positive")
        if i < k:
            r = r + 1
        else:
            # Funny's empty else block {} is executed as Python's pass.
            pass
        i = i + 1
        check(count_inv(n, k, i, r), f"countBelow invariant: n={n}, k={k}, i={i}, r={r}")
        check(0 <= n - i < variant_before, "countBelow variant decreases")
    check(r == k, "countBelow postcondition")
    return r


def power_inv(b, e, k, p):
    return 0 <= k <= e and p == b**k


def power(b, e):
    check(e >= 0, "power precondition")
    p, k = 1, 0
    check(power_inv(b, e, k, p), "power invariant initialization")
    while k < e:
        variant_before = e - k
        check(variant_before > 0, "power variant positive")
        p = p * b
        k = k + 1
        check(power_inv(b, e, k, p), f"power invariant: b={b}, e={e}, k={k}, p={p}")
        check(0 <= e - k < variant_before, "power variant decreases")
    check(p == b**e, "power postcondition")
    return p


def vc_count_below(bound=8):
    """Exhaustively check both guarded body branches on a bounded state set."""
    then_states = 0
    else_states = 0
    for n, k, i, r in product(
        range(bound + 1), range(bound + 1), range(bound + 1), range(-1, bound + 2)
    ):
        if not (count_inv(n, k, i, r) and i < n):
            continue
        if i < k:
            then_states += 1
            r2 = r + 1
        else:
            else_states += 1
            r2 = r  # wp({}, Q) = Q: the empty else leaves state unchanged.
        i2 = i + 1
        check(count_inv(n, k, i2, r2), f"countBelow body VC: n={n}, k={k}, i={i}, r={r}")
    check(then_states > 0 and else_states > 0, "both countBelow branches were exercised")
    return then_states, else_states


def main():
    gcd_cases = 0
    for x, y in product(range(1, 31), repeat=2):
        check(gcd_sub(x, y) == gcd(x, y), f"gcdSub result: x={x}, y={y}")
        gcd_cases += 1
    print(f"gcdSub:    OK on {gcd_cases} positive (x, y) pairs")

    count_cases = 0
    for n in range(0, 101):
        for k in range(0, n + 1):
            check(count_below(n, k) == k, f"countBelow result: n={n}, k={k}")
            count_cases += 1
    then_states, else_states = vc_count_below()
    print(f"countBelow: OK on {count_cases} (n, k) pairs")
    print(f"VC countBelow body: OK; then states={then_states}, empty-else states={else_states}")

    power_cases = 0
    for b, e in product(range(-5, 6), range(0, 16)):
        check(power(b, e) == b**e, f"power result: b={b}, e={e}")
        power_cases += 1
    print(f"power:     OK on {power_cases} (b, e) pairs")


if __name__ == "__main__":
    try:
        main()
    except Violation as error:
        raise SystemExit(f"FAIL: {error}") from error
