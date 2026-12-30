"""Compare bounded local shortlists without inferring tender eligibility."""
import re
from .lead_store import MAX_BATCH, MAX_ROWS, observation_time
from .review_ranking import MAX_SCAN

SHORTLIST_LIMIT = 15


def bind_observation(row, key, observation, batch):
    digest = observation["observation_sha256"]
    row.update(lead_key=key, observation_sha256=digest, retrieved_at=observation["retrieved_at"],
               observed_this_cycle=(row["source"], key, digest) in batch)


def observation_state(row):
    from .scout_discovery import SOURCE_LABELS

    if type(row.get("source")) is not str or row["source"] not in SOURCE_LABELS:
        return None
    try:
        stamp = row.get("retrieved_at")
        if observation_time(stamp) != stamp:
            return None
    except ValueError:
        return None
    for field in ("observation_sha256", "lead_key"):
        value = row.get(field)
        if type(value) is not str or not re.fullmatch("[0-9a-f]{64}", value):
            return None
    value = row.get("observed_this_cycle")
    return value if type(value) is bool else None


def observation_label(row):
    observed = observation_state(row)
    if observed is None:
        return "Cycle match unknown. Check the stored evidence."
    label = ("Exact observation returned this cycle" if observed else
             "Archive only. This version was not returned this cycle")
    return label + " · Retrieved " + row["retrieved_at"]


def review_scope_text(scope, rows, sources):
    """Check saved counts against both selection limits and this cycle's receipts."""
    from .scout_discovery import SOURCE_LABELS

    keys = {"latest", "evaluated", "returned_latest", "returned_versions"}
    if (type(scope) is not dict or set(scope) != keys or type(rows) is not list
            or type(sources) is not list or len(sources) > len(SOURCE_LABELS)
            or any(type(n) is not int or not 0 <= n <= MAX_ROWS for n in scope.values())):
        raise ValueError("Invalid review scope.")
    latest, evaluated = scope["latest"], scope["evaluated"]
    exact, versions = scope["returned_latest"], scope["returned_versions"]
    if (evaluated != min(latest, MAX_SCAN) or len(rows) != min(evaluated, SHORTLIST_LIMIT)
            or not exact <= versions <= latest):
        raise ValueError("Inconsistent shortlist limits.")

    # Each connector can return a given identity only once per cycle.
    found = {}
    for item in sources:
        if (type(item) is not dict or type(item.get("source")) is not str
                or item["source"] not in SOURCE_LABELS or item["source"] in found
                or type(item.get("found")) is not int or not 0 <= item["found"] <= MAX_BATCH
                or (item["found"] and item.get("status") != "Searched")):
            raise ValueError("Invalid cycle source counts.")
        found[item["source"]] = item["found"]
    if sum(found.values()) != versions:
        raise ValueError("Inconsistent cycle source counts.")
    seen = set()
    for index, row in enumerate(rows):
        if type(row) is not dict or observation_state(row) is not (index < exact):
            raise ValueError("Inconsistent cycle match.")
        identity = (row["source"], row["lead_key"])
        if identity in seen:
            raise ValueError("Duplicate shortlist identity.")
        seen.add(identity)
        if index < exact:
            if not found.get(row["source"]):
                raise ValueError("Missing cycle source.")
            found[row["source"]] -= 1

    parts = [f"Reviewed {evaluated} of {latest} latest notices"]
    if latest > evaluated:
        skipped = max(0, exact - evaluated)
        label = "exact return" if skipped == 1 else "exact returns"
        parts.append(f"{latest - evaluated} outside review ({skipped} {label})")
    if exact > len(rows):
        extra = exact - len(rows)
        parts.append(f"{extra} exact return{'s' if extra != 1 else ''} outside shortlist")
    if versions > exact:
        older = versions - exact
        parts.append(f"{older} older version{'s' if older != 1 else ''} returned")
    return " · ".join(parts)


def _index(brief):
    rows = brief.get("shortlist")
    if (brief.get("shortlist_available") is not True or type(rows) is not list or len(rows) > SHORTLIST_LIMIT):
        raise ValueError("Shortlist unavailable")
    if "shortlist_scope" in brief:
        review_scope_text(brief["shortlist_scope"], rows, brief.get("sources"))
    items = {}
    for row in rows:
        if (type(row) is not dict or observation_state(row) is None
                or any(type(row.get(field)) is not str or not row[field]
                       for field in ("source", "title", "review", "next_step"))):
            raise ValueError("Incomplete shortlist")
        identity = (row["source"], row["lead_key"])
        if identity in items:
            raise ValueError("Ambiguous shortlist")
        items[identity] = row
    return items


def changes(current, previous):
    """The caller checks both local journal digests and cycle order first."""
    from .scout_discovery import SOURCE_LABELS

    new, old = _index(current), _index(previous)
    sections = []

    def section(label, rows):
        if rows:
            names = [SOURCE_LABELS[r["source"]] + " · " + r["title"] for r in rows[:3]]
            if len(rows) > 3:
                names.append(f"and {len(rows) - 3} more")
            sections.append(f"{label} ({len(rows)}) — " + " / ".join(names))

    section("Added to shortlist", [row for key, row in new.items() if key not in old])
    section("Left shortlist", [row for key, row in old.items() if key not in new])
    pairs = [(row, old[key]) for key, row in new.items() if key in old]
    section("Now archive only", [r for r, p in pairs if not r["observed_this_cycle"] and p["observed_this_cycle"]])
    section("Returned again", [r for r, p in pairs if r["observed_this_cycle"] and not p["observed_this_cycle"]])
    section("Review changed", [r for r, p in pairs if any(
        r[k] != p[k] for k in ("review", "next_step", "title"))])
    if not sections:
        sections.append("No changes to shortlist membership, cycle matches or review steps.")
    return "\n".join(["Compared with the previous brief · " + previous["finished"], *sections,
                      "Only the saved shortlist is compared. A change does not prove a tender opened or closed."])
