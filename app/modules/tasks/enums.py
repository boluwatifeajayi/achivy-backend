"""Closed vocabularies from the contract.

Stored as varchar with validation at the edge rather than as a Postgres enum:
ALTER TYPE takes a lock, and the contract already says adding a value needs a
client release, so the database gains nothing by enforcing it.
"""

from enum import StrEnum


class CategoryKey(StrEnum):
    health = "health"
    fitness = "fitness"
    education = "education"
    work = "work"
    money = "money"
    home = "home"
    creative = "creative"
    social = "social"
    life = "life"
    none = "none"
