"""A dirty script: SEED-001 to SEED-006, SEED-008 and SEED-009 fire here.

SEED-006 is only shown with --include-info. SEED-007 needs a file that
never samples: see seed_declared_but_unused.py.
"""

import random

import numpy as np
import torch
import tensorflow as tf

from sklearn.model_selection import train_test_split
from sklearn.utils import shuffle


def unseeded_sample() -> list:
    # SEED-001: stdlib random is not seeded.
    a = random.random()
    # SEED-002: numpy.random is not seeded.
    b = np.random.rand(5)
    # SEED-003: torch is not seeded.
    c = torch.randn(5)
    # SEED-004: tf.random is not seeded.
    d = tf.random.uniform([5])
    return [a, b, c, d]


def unseeded_split(X, y):
    # SEED-005: scikit-learn split without random_state or a NumPy seed.
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2)
    X_train, y_train = shuffle(X_train, y_train)
    return X_train, X_test, y_train, y_test


def reseed_in_fn():
    # SEED-006: reseed inside a function.
    np.random.seed(1)
    a = np.random.rand()
    np.random.seed(2)
    b = np.random.rand()
    return a, b


def seed_without_a_value():
    # SEED-008: a new generator that takes its seed from the system.
    rng = np.random.default_rng()
    return rng.normal()


def split_after_a_global_seed(X):
    # SEED-009: repeatable only while nothing else draws from NumPy first.
    np.random.seed(0)
    return train_test_split(X)
