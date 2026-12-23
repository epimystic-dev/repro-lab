"""A healthy script that seeds once, in main().

``draw`` and ``noise`` run only after ``main`` has seeded, so their calls
are not reported although neither function seeds anything itself.
"""

import random

import numpy as np


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)


def noise(n: int):
    return np.random.normal(size=n)


def draw() -> list:
    return [random.random(), noise(3)]


def main() -> None:
    set_seed(42)
    print(draw())


if __name__ == "__main__":
    main()
