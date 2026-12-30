"""Compare bounded local shortlists without inferring tender eligibility."""
import re
from .lead_store import observation_time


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


def _index(brief):
    rows = brief.get("shortlist")
    if (brief.get("shortlist_available") is not True or type(rows) is not list or len(rows) > 15):
        raise ValueError("Shortlist unavailable")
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
