"""Source status history is distinct from finding counts and provider uptime."""
from unittest import TestCase
from nexus_exchange import source_dashboard as ui

LABELS = {"ted": "EU TED", "canada": "CanadaBuys"}


def stage(n, state="Completed", source="ted", detail=""):
    return (f"{n:032x}/{source}", state, LABELS[source], detail, f"2026-12-01T10:{n:02d}:00+00:00")


class SourceHistoryTests(TestCase):
    def test_newest_state_wins_and_other_sources_are_separate(self):
        rows = [stage(9, "Needs attention", detail="Check the dataset."), stage(9), stage(8, "Needs attention"),
                stage(7), stage(6, "Skipped"), stage(5, "Stopped"), stage(4, source="canada")]
        history = ui.source_history(rows, LABELS)
        self.assertEqual(history["ted"], dict(total=5, completed=1, attention=2, skipped=1, stopped=1,
                                               attention_streak=2, last_completed=stage(7)[-1]))
        self.assertEqual(history["canada"]["total"], 1)
        hint = ui.source_status_hint("ted", ui.latest_source_stages(rows, LABELS), LABELS, True, history)
        for part in ("Check the dataset.", "2 in a row", "10:07 UTC", "1 finished", "retained findings"):
            self.assertIn(part, hint)

    def test_active_run_supersedes_duplicate_and_skips_break_streak(self):
        rows = [stage(7, "Engaged"), stage(7), stage(6, "Needs attention"), stage(5, "Skipped"),
                stage(4, "Needs attention")]
        info = ui.source_history(rows, LABELS)["ted"]
        self.assertEqual((info["total"], info["attention_streak"], info["last_completed"]), (3, 1, None))

    def test_window_is_per_source_and_bounded(self):
        rows = [stage(n, "Needs attention") for n in range(16, 6, -1)] + [stage(6), stage(5, source="canada")]
        info = ui.source_history(rows, LABELS)
        self.assertEqual((info["ted"]["total"], info["ted"]["completed"]), (10, 0))
        self.assertIsNone(info["ted"]["last_completed"])
        self.assertEqual(info["canada"]["total"], 1)

    def test_hold_and_invalid_scope_remain_unavailable(self):
        spoof = ("f"*32 + "/ted", "Completed", "CanadaBuys", "", stage(8)[-1])
        fake = ("journal/ted", "Needs attention", "EU TED", "ignore", stage(9)[-1])
        self.assertEqual(ui.source_history([spoof, fake, stage(6,"Pending"),stage(1,"Finding")], LABELS), {})
        hold = (ui.HOLD_KEY, "Needs attention", "Unavailable", "", stage(9)[-1])
        self.assertEqual(ui.source_history([stage(1), hold], LABELS), {})
