"""Budgeted requests and post-request adoption are separate decisions.

All arrays in fit() are complete training panels. In application, the ranker
only takes features of initial proposals. An adoption model gets the second
proposal only for the requested rows.
"""

from dataclasses import dataclass

import numpy as np
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.model_selection import LeaveOneGroupOut


def tree(leaf=15):
    return ExtraTreesRegressor(
        n_estimators=160, min_samples_leaf=leaf, max_features=0.7, n_jobs=1, random_state=20261218
    )


def rank(scores, tie, count):
    """Return exactly 'count' query flags using a pre-drawn, outcome-blind tie order."""
    if not 0 <= count <= len(scores) or len(scores) != len(tie) or not np.isfinite(scores).all():
        raise ValueError("invalid query allocation")
    order = np.lexsort((tie, -np.asarray(scores, dtype=float)))
    flags = np.zeros(len(scores), dtype=bool)
    flags[order[:count]] = True
    return flags


def outcome_targets(current, proposed, adopt):
    """Each column has a separate observable training interpretation."""
    a, b, gate = (np.asarray(v, dtype=bool) for v in (current, proposed, adopt))
    save = ~a & b
    damage = a & ~b
    return np.column_stack((~a, save, damage, save & gate, damage & gate)).astype(float)


def priorities(estimates):
    fail, save, harm, admitted_save, admitted_harm = estimates.T
    return {
        "failure": fail,
        "rescue": save,
        "signed": save - harm,
        "admitted": admitted_save - admitted_harm,
    }


@dataclass
class Evidence:
    """Gate values +1 or -1 fix adoption/rejection. Zero leaves a decision open."""

    paired: np.ndarray
    forced: np.ndarray

    def subset(self, ids):
        return Evidence(self.paired[ids], self.forced[ids])


@dataclass
class Adopter:
    predictor: object | None
    fallback: float

    @classmethod
    def fit(cls, evidence, old, new):
        # Only unequal outcomes on eligible proposals can inform which to keep.
        useful = (evidence.forced == 0) & (old != new)
        y = np.asarray(new[useful], dtype=float)
        default = float((sum(y) + 1) / (len(y) + 2))
        model = None
        if len(y) >= 24 and len(set(y)) == 2:
            model = tree(leaf=6).fit(evidence.paired[useful], y)
        return cls(model, default)

    def decide(self, evidence):
        if not len(evidence.forced):
            return np.zeros(0, dtype=bool)
        prob = (
            self.predictor.predict(evidence.paired)
            if self.predictor
            else np.full(len(evidence.forced), self.fallback)
        )
        return np.where(evidence.forced != 0, evidence.forced > 0, prob > 0.5)


@dataclass
class DecisionRule:
    scorer: object
    adopter: Adopter

    @classmethod
    def fit(cls, early, evidence, old, new, groups, *, separate=False):
        old, new = map(np.asarray, (old, new))
        out = np.zeros(len(old), dtype=bool)
        seen = np.zeros(len(old), dtype=int)
        # Refit excluding an entire source before computing the return of an
        # actual adoption rule. Training on its own successful fits would be optimistic.
        for train, val in LeaveOneGroupOut().split(early, groups=groups):
            local = Adopter.fit(evidence.subset(train), old[train], new[train])
            out[val] = local.decide(evidence.subset(val))
            seen[val] += 1
        if not np.all(seen == 1):
            raise ValueError("each training row needs exactly one out-of-fold decision")
        targets = outcome_targets(old, new, out)
        scorer = IndependentScores.fit(early, targets) if separate else tree().fit(early, targets)
        return cls(scorer, Adopter.fit(evidence, old, new))

    def scores(self, early):
        return priorities(self.scorer.predict(early))


@dataclass
class IndependentScores:
    """Avoid giving the rescue baseline or signed baseline access to admission labels."""

    failure: object
    rescues: object
    admitted: object

    @classmethod
    def fit(cls, x, targets):
        return cls(
            tree().fit(x, targets[:, 0]),
            tree().fit(x, targets[:, 1:3]),
            tree().fit(x, targets[:, 3:5]),
        )

    def predict(self, x):
        return np.column_stack(
            (self.failure.predict(x), self.rescues.predict(x), self.admitted.predict(x))
        )
