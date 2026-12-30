import unittest
from tk_case import NativeTkCase

from nexus_exchange.neon_visuals import (
    BLACK, PANEL, GREEN, PURPLE, EDGE, TILE_STYLE, contrast_ratio,
    install_source_style, neon_heading, source_icon,
)


class NeonPaletteTests(unittest.TestCase):
    def test_high_contrast_primary_text_and_structure(self):
        for background in (BLACK, PANEL):
            self.assertGreaterEqual(contrast_ratio(GREEN, background), 7.0)
            self.assertGreaterEqual(contrast_ratio(PURPLE, background), 4.5)
            self.assertGreaterEqual(contrast_ratio(EDGE, background), 3.0)


class NativeNeonTests(NativeTkCase):
    def setUp(self):
        import tkinter as tk
        from tkinter import ttk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("Native display unavailable")
        self.addCleanup(self.root.destroy)
        self.root.geometry("800x550")
        self.style = ttk.Style(self.root)
        self.style.theme_use("clam")
        self.root.configure(background=BLACK)

    def test_rounded_tile_keeps_native_command_and_keyboard_focus(self):
        from tkinter import ttk
        images = install_source_style(self.root, self.style)
        self.assertIs(install_source_style(self.root, self.style), images)
        calls = []
        button = ttk.Button(self.root, text="SAM.gov\n3 · Searching", style=TILE_STYLE,
                            image=source_icon(self.root, "sam"), compound="left",
                            takefocus=True, command=lambda: calls.append("selected"))
        # Keep the icon alive just as the source dashboard does.
        button._icon = source_icon(self.root, "sam")
        button.configure(image=button._icon)
        button.pack(fill="x")
        self.root.update()
        self.assertEqual(button.winfo_class(), "TButton")
        self.assertEqual(self.style.layout(TILE_STYLE)[0][0], "NeonSource.border")
        self.assertTrue(images[0].transparency_get(0, 0))
        self.assertFalse(images[0].transparency_get(16, 16))
        button.focus_force()
        button.event_generate("<KeyPress-space>")
        button.event_generate("<KeyRelease-space>")
        self.root.update()
        self.assertEqual(calls, ["selected"])
        button.state(["selected"])
        self.assertTrue(button.instate(["selected"]))
        button.state(["disabled"])
        button.invoke()
        self.assertEqual(calls, ["selected"])

    def test_heading_layers_have_black_outline_and_crisp_green_core(self):
        heading = neon_heading(self.root, "Opportunity sources")
        heading.pack(fill="x")
        self.root.update()
        core, = heading.find_withtag("core")
        self.assertEqual(heading.itemcget(core, "fill"), GREEN)
        self.assertEqual(heading.itemcget(core, "text"), "Opportunity sources")
        outline = heading.find_withtag("outline")
        glow = heading.find_withtag("glow")
        self.assertEqual(len(outline), 8)
        self.assertEqual(len(glow), 16)
        self.assertTrue(all(heading.itemcget(item, "fill") == BLACK for item in outline))
        self.assertGreater(min(outline), max(glow))
        self.assertGreater(core, max(outline))

    def test_source_icons_are_local_distinct_and_transparent(self):
        names = ("sam", "ted", "uk_tender", "uk_contracts", "canada", "usaspending")
        seen = set()
        for name in names:
            icon = source_icon(self.root, name)
            self.assertEqual((icon.width(), icon.height()), (20, 20))
            self.assertTrue(icon.transparency_get(0, 0))
            pixels = tuple((x, y, icon.get(x, y)) for y in range(20) for x in range(20)
                           if not icon.transparency_get(x, y))
            self.assertTrue(pixels)
            seen.add(pixels)
        self.assertEqual(len(seen), len(names))


    def test_dashboard_retains_native_source_scope_and_selection(self):
        from hashlib import sha256
        from nexus_exchange.activity_panel import ActivityPanel
        from nexus_exchange.source_dashboard import SourceDashboard
        labels = {"sam": "SAM.gov", "ted": "EU TED", "uk_tender": "UK Find a Tender",
                  "uk_contracts": "UK Contracts Finder", "canada": "CanadaBuys",
                  "usaspending": "USAspending (historical awards)"}
        stamp = "2026-12-02T00:00:00+00:00"
        def finding(source):
            key = "finding-" + sha256((source + "\0owned").encode()).hexdigest()
            return (key, "Finding", "Owned notice", labels[source] + " · owned", stamp)
        a, b = finding("sam"), finding("ted")
        opened = []
        board = SourceDashboard(self.root, labels, activity_factory=ActivityPanel, on_browse=opened.append)
        board.display([a, b], [a, b])
        self.root.update()
        self.assertTrue(all(tile.winfo_ismapped() and tile.cget("style") == TILE_STYLE
                            and tile.winfo_width() >= tile.winfo_reqwidth() for tile in board.tiles.values()))
        self.assertTrue(all(tile.cget("image") for tile in board.tiles.values()))
        board.tiles["sam"].invoke()
        board.display([a, b], [a, b])
        self.assertTrue(board.tiles["sam"].instate(["selected"]))
        self.assertEqual(set(board.activity.visible), {a[0]})
        minimum = max(tile.winfo_reqwidth() for tile in board.tiles.values()) + 4
        self.root.geometry(f"{minimum * 2 + 8}x650")
        self.root.update()
        self.assertEqual(board.tile_layout.columns, 2)
        self.assertTrue(board.tiles["sam"].instate(["selected"]))
        self.assertEqual(set(board.activity.visible), {a[0]})
        self.root.geometry("800x550")
        self.root.update()
        board.browse.invoke()
        self.assertEqual(opened, ["sam"])
        board.tiles["ted"].invoke()
        self.assertFalse(board.tiles["sam"].instate(["selected"]))
        self.assertTrue(board.tiles["ted"].instate(["selected"]))
        self.assertEqual(set(board.activity.visible), {b[0]})
        board.back.invoke()
        self.assertFalse(any(tile.instate(["selected"]) for tile in board.tiles.values()))
        self.assertFalse(board.activity.visible)


if __name__ == "__main__":
    unittest.main()
