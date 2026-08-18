"""Product rules for XP, coins, levels, combos and streaks.

*** PROPOSED DEFAULTS — awaiting product confirmation. ***

The contract lists these as open decisions. Rather than block, every number
lives here with the reasoning attached, so changing one is an edit to this file
and not a hunt through services.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.modules.tasks.enums import CategoryKey

# --------------------------------------------------------------------------
# XP
# --------------------------------------------------------------------------
# Three tiers by rough effort. The mock shows +15 / +35 / +50 on task rows,
# which these reproduce: 15 quick, 25+10 proof = 35, 35+10 proof = 45..50.
QUICK_XP, STANDARD_XP, EFFORT_XP = 15, 25, 35

CATEGORY_BASE_XP: dict[CategoryKey, int] = {
    CategoryKey.none: QUICK_XP,
    CategoryKey.life: QUICK_XP,
    CategoryKey.home: QUICK_XP,
    CategoryKey.social: QUICK_XP,
    CategoryKey.health: STANDARD_XP,
    CategoryKey.work: STANDARD_XP,
    CategoryKey.money: STANDARD_XP,
    CategoryKey.creative: STANDARD_XP,
    CategoryKey.fitness: EFFORT_XP,
    CategoryKey.education: EFFORT_XP,
}

# Proof costs the user a photo and a moment of friction, so it pays more.
PROOF_BONUS_XP = 10


def base_xp_for(category: CategoryKey, requires_proof: bool) -> int:
    xp = CATEGORY_BASE_XP.get(category, QUICK_XP)
    return xp + (PROOF_BONUS_XP if requires_proof else 0)


# --------------------------------------------------------------------------
# Combo
# --------------------------------------------------------------------------
# The mock's line is "two more before noon keeps your x2 combo alive", which
# implies a time-boxed variant. This is the simpler reading: momentum within
# one local day, expiring at local midnight. Flagged for a product decision.
COMBO_THRESHOLD = 3
COMBO_MULTIPLIER = 2


def combo_multiplier(completed_today: int) -> int:
    return COMBO_MULTIPLIER if completed_today >= COMBO_THRESHOLD else 1


def combo_expires_at(day: date, timezone: str) -> datetime:
    """Local midnight — the moment today's momentum stops counting."""
    zone = ZoneInfo(timezone)
    return datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=zone)


# --------------------------------------------------------------------------
# Coins
# --------------------------------------------------------------------------
COINS_PER_COMPLETION = 5
COINS_PER_STREAK_MILESTONE = 50
STREAK_MILESTONE_EVERY = 7
COINS_PER_LEAGUE_PROMOTION = 100


def coins_for_completion(new_streak: int, streak_extended: bool) -> int:
    coins = COINS_PER_COMPLETION
    if streak_extended and new_streak > 0 and new_streak % STREAK_MILESTONE_EVERY == 0:
        coins += COINS_PER_STREAK_MILESTONE
    return coins


# --------------------------------------------------------------------------
# Levels
# --------------------------------------------------------------------------
# Triangular curve: cumulative XP for level n is 125 * n * (n - 1).
#   L1 0 · L2 250 · L3 750 · L4 1500 · L5 2500 · L6 3750
#
# The mock's own pair (level 6 at 1840 XP, next level 2500) is not consistent
# with any simple monotonic curve, so this matches the part that is checkable:
# at 1840 XP the next threshold is 2500.
LEVEL_COEFFICIENT = 125


def xp_for_level(level: int) -> int:
    return LEVEL_COEFFICIENT * level * (level - 1)


def level_for_xp(xp: int) -> int:
    level = 1
    while xp_for_level(level + 1) <= xp:
        level += 1
    return level


def xp_for_next_level(xp: int) -> int:
    return xp_for_level(level_for_xp(xp) + 1)


# --------------------------------------------------------------------------
# Streaks
# --------------------------------------------------------------------------
# A missed day resets to zero. The Streak Freeze item in the shop only makes
# sense against a hard reset, and a freeze must be ARMED in advance rather than
# consumed automatically — a protection that spends itself silently reads as a
# bug the first time a user notices.
STREAK_RESETS_TO_ZERO = True
STREAK_FREEZE_MUST_BE_ARMED = True


# --------------------------------------------------------------------------
# League
# --------------------------------------------------------------------------
# The mock shows five people; real leagues run 20-30 on a weekly cycle. These
# are the placeholder cutoffs the contract asked to be replaced.
LEAGUE_SIZE = 25
LEAGUE_PROMOTE_TOP = 5
LEAGUE_RELEGATE_BOTTOM = 5

LEAGUE_TIERS = [
    "Bronze",
    "Silver",
    "Gold",
    "Platinum",
    "Diamond",
]
LEAGUE_DIVISIONS = ["III", "II", "I"]


def tier_name(tier: int) -> str:
    """Tier 0 is Bronze III; each step up moves through the divisions first."""
    tier = max(0, min(tier, len(LEAGUE_TIERS) * len(LEAGUE_DIVISIONS) - 1))
    band = LEAGUE_TIERS[tier // len(LEAGUE_DIVISIONS)]
    division = LEAGUE_DIVISIONS[tier % len(LEAGUE_DIVISIONS)]
    return f"{band} {division}"


MAX_TIER = len(LEAGUE_TIERS) * len(LEAGUE_DIVISIONS) - 1


def promote_relegate(rank: int, total: int) -> str:
    """Where a finishing rank lands you."""
    if rank <= LEAGUE_PROMOTE_TOP:
        return "promoted"
    if total >= LEAGUE_SIZE and rank > total - LEAGUE_RELEGATE_BOTTOM:
        return "relegated"
    return "stayed"


# Private accounts still appear on the leaderboard — a leaderboard with holes
# in it is not a ranking — but anonymised, so privacy costs a name rather than
# a place.
ANONYMOUS_LEAGUE_NAME = "Achiver"
