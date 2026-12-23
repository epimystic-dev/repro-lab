"""A healthy script that passes one seeded generator around.

``default_rng(42)`` seeds nothing global, so a call to ``np.random.rand``
here would still be reported. Methods of ``rng`` are not.
"""

import numpy as np


def noise(rng: np.random.Generator, n: int):
    return rng.normal(size=n)


def main() -> None:
    rng = np.random.default_rng(42)
    print(noise(rng, 3))


if __name__ == "__main__":
    main()
