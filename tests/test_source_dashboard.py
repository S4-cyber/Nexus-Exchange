import unittest
from tk_case import NativeTkCase
from hashlib import sha256

from nexus_exchange.source_dashboard import project_sources, latest_source_stages, source_status_hint

LABELS = {"sam": "SAM.gov", "ted": "EU TED", "usaspending": "USAspending (historical awards)"}
STAMP = "2026-12-02T00:00:00+00:00"


def finding(source, notice, title="Synthetic notice"):
    key = "finding-" + sha256((source + "\0" + notice).encode()).hexdigest()
    return (key, "Finding", title, LABELS[source] + " · " + notice + "\nSynthetic evidence", STAMP)


class SourceDashboardTests(unittest.TestCase):
    def test_groups_count_same_rows_and_keep_awards_separate(self):
        a, b, c = finding("sam", "1"), finding("ted", "1"), finding("usaspending", "1")
        groups, states, available, omitted = project_sources([a, b, c, a], LABELS)
        self.assertEqual(groups, {"sam": [a], "ted": [b], "usaspending": [c]})
        self.assertEqual(states, {})
        self.assertTrue(available)
        self.assertEqual(omitted, 0)

    def test_scope_key_must_match_source_and_notice(self):
        a = finding("sam", "1")
        forged = (*a[:3], "EU TED · 1\n" + a[3], a[4])
        groups, _, available, omitted = project_sources([forged], LABELS)
        self.assertTrue(available)
        self.assertTrue(all(not group for group in groups.values()))
        self.assertEqual(omitted, 1)

    def test_unavailable_activity_does_not_present_zero_as_available(self):
        a = finding("sam", "1")
        hold = ("scout-activity-review-required", "Needs attention", "Unavailable", "", STAMP)
        groups, states, available, _ = project_sources([a, hold], LABELS)
        self.assertFalse(available)
        self.assertEqual(states, {})
        self.assertTrue(all(not group for group in groups.values()))

    def test_stage_requires_exact_task_namespace_and_source_label(self):
        newest = ("a" * 32 + "/sam", "Engaged", "SAM.gov", "", STAMP)
        older = ("b" * 32 + "/sam", "Completed", "SAM.gov", "", "2026-12-01T00:00:00+00:00")
        impostor = ("journal-sam", "Pending", "SAM.gov", "", STAMP)
        groups, states, _, _ = project_sources([impostor, newest, older], LABELS)
        self.assertEqual(states, {"sam": "Engaged"})
        self.assertEqual(groups["sam"], [])

    def test_latest_diagnostic_and_missing_detail(self):
        older = ("a" * 32 + "/ted", "Completed", "EU TED", "old", STAMP)
        newest = ("b" * 32 + "/ted", "Needs attention", "EU TED", "Provider timed out.", STAMP)
        fake = ("journal/ted", "Needs attention", "EU TED", "not a source stage", STAMP)
        latest = latest_source_stages([fake, newest, older], LABELS)
        self.assertEqual(latest, {"ted": newest})
        self.assertIn("Provider timed out.", source_status_hint("ted", latest, LABELS, True))
        self.assertNotIn("old", source_status_hint("ted", latest, LABELS, True))
        self.assertIn("No search recorded", source_status_hint("sam", latest, LABELS, True))
        self.assertIn("unavailable", source_status_hint("ted", latest, LABELS, False))
        hold = ("scout-activity-review-required", "Needs attention", "Unavailable", "", STAMP)
        self.assertEqual(latest_source_stages([newest, hold], LABELS), {})

    def test_unclassified_legacy_row_not_misattributed(self):
        old = ("finding-legacy", "Finding", "Legacy", "No source identity", STAMP)
        groups, _, _, omitted = project_sources([old], LABELS)
        self.assertEqual(omitted, 1)
        self.assertFalse(any(groups.values()))


class NativeSourceDashboardTests(NativeTkCase):
    def setUp(self):
        import tkinter as tk
        from nexus_exchange.activity_panel import ActivityPanel
        from nexus_exchange.source_dashboard import SourceDashboard
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("Native display unavailable")
        self.addCleanup(self.root.destroy)
        self.root.geometry("800x550")
        self.opened = []
        self.notice_opened = []
        self.board = SourceDashboard(self.root, LABELS, activity_factory=ActivityPanel,
                                     on_browse=self.opened.append,
                                     on_notice=lambda source, notice: self.notice_opened.append((source, notice)))
        self.task = ("a" * 32 + "/sam", "Engaged", "SAM.gov", "", STAMP)

    def test_live_count_drilldown_selection_and_back(self):
        a, b = finding("sam", "1"), finding("ted", "2")
        self.board.display([self.task, a, b], [self.task, a, b])
        self.root.update()
        self.assertEqual(set(self.board.activity.visible), {self.task[0]})
        self.assertIn("1 · Searching", self.board.tiles["sam"].cget("text"))
        self.board.tiles["sam"].invoke()
        self.root.update()
        self.assertEqual(set(self.board.activity.visible), {a[0]})
        self.board.activity.tree.selection_set(a[0])
        self.board.activity.selected()
        c = finding("sam", "3")
        self.board.display([self.task, a, b, c], [self.task, a, b, c])
        self.assertEqual(set(self.board.activity.visible), {a[0], c[0]})
        self.assertEqual(self.board.activity.tree.selection(), (a[0],))
        self.assertIn("2 · Searching", self.board.tiles["sam"].cget("text"))
        self.board.browse.invoke()
        self.assertEqual(self.opened, ["sam"])
        self.board.activity.query.set("no match")
        self.board.tiles["ted"].invoke()
        self.assertEqual(set(self.board.activity.visible), {b[0]})
        self.assertFalse(self.board.activity.tree.selection())
        self.board.back.invoke()
        self.assertEqual(set(self.board.activity.visible), {self.task[0]})
        self.assertFalse(any(isinstance(w, __import__("tkinter").Toplevel)
                             for w in self.root.winfo_children()))

    def test_open_selected_notice_uses_visible_exact_identity(self):
        from types import SimpleNamespace
        a, b = finding("sam", "1"), finding("ted", "2")
        self.board.display([self.task, a, b], [self.task, a, b])
        self.board.select("sam")
        self.root.update()
        tree = self.board.activity.tree
        self.assertTrue(tree.bind("<Double-1>"))
        self.assertTrue(tree.bind("<Return>"))
        tree.selection_set(a[0])
        self.board.open_finding()
        self.assertEqual(self.notice_opened, [("sam", "1")])
        tree.see(a[0])
        self.root.update()
        x, y, width, height = tree.bbox(a[0])
        self.board.open_clicked(SimpleNamespace(x=x + min(5, width - 1), y=y + height // 2))
        self.assertEqual(self.notice_opened, [("sam", "1"), ("sam", "1")])
        self.board.open_finding(b[0])
        self.board.select(None)
        self.board.open_finding(self.task[0])
        self.assertEqual(len(self.notice_opened), 2)

    def test_hover_diagnostics_update_and_clear(self):
        tile = self.board.tiles["ted"]
        stage = ("b" * 32 + "/ted", "Needs attention", "EU TED", "Provider timed out.", STAMP)
        self.board.display([stage], [stage])
        self.root.update()
        tile.event_generate("<Enter>")
        self.root.update()
        self.assertIn("Provider timed out.", self.board.hint.cget("text"))
        prior = ("a" * 32 + "/ted", "Needs attention", "EU TED", "Do not show old detail.", STAMP)
        self.board.display([stage, prior], [stage, prior])
        self.assertIn("2 in a row", self.board.hint.cget("text"))
        self.assertNotIn("Do not show old detail.", self.board.hint.cget("text"))
        updated = (*stage[:3], "Updated diagnostic.", STAMP)
        self.board.display([updated], [updated])
        self.assertIn("Updated diagnostic.", self.board.hint.cget("text"))
        self.assertNotIn("2 in a row", self.board.hint.cget("text"))
        tile.event_generate("<Leave>")
        self.root.update()
        self.assertNotIn("Updated diagnostic.", self.board.hint.cget("text"))
        self.board.select("ted")
        self.assertIn("Updated diagnostic.", self.board.hint.cget("text"))

    def test_unavailable_clears_selected_findings(self):
        a = finding("sam", "1")
        self.board.display([a], [a])
        self.board.tiles["sam"].invoke()
        self.board.activity.tree.selection_set(a[0])
        hold = ("scout-activity-review-required", "Needs attention", "Unavailable", "", STAMP)
        self.board.display([hold], [hold])
        self.assertIn("Unavailable", self.board.tiles["sam"].cget("text"))
        self.assertFalse(self.board.activity.visible)
        self.assertFalse(self.board.activity.tree.selection())


if __name__ == "__main__":
    unittest.main()
