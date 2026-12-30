import unittest
from tk_case import NativeTkCase
from nexus_exchange.tile_grid import AdaptiveTileGrid, column_count


class ColumnCountTests(unittest.TestCase):
    def test_fit_and_boundaries(self):
        for width, expected in ((1, 1), (239, 1), (240, 1), (479, 1),
                                (480, 2), (719, 2), (720, 3), (2000, 3)):
            with self.subTest(width=width):
                self.assertEqual(column_count(width, 240, 6), expected)
        self.assertEqual(column_count(2000, 240, 2), 2)
        self.assertEqual(column_count(2000, 240, 0), 0)


class NativeTileGridTests(NativeTkCase):
    def setUp(self):
        import tkinter as tk
        from tkinter import ttk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Native display unavailable')
        self.addCleanup(self.root.destroy)
        self.root.geometry('800x550')
        self.frame = ttk.Frame(self.root)
        self.frame.pack(fill='x')
        self.calls = []
        self.buttons = [ttk.Button(self.frame, text='Source %d' % i, width=24,
                                   command=lambda i=i: self.calls.append(i)) for i in range(6)]
        self.layout = AdaptiveTileGrid(self.frame, self.buttons)
        self.root.update()

    def resize(self, width):
        self.root.geometry(f'{width}x550')
        self.root.update()

    def test_reflow_preserves_widgets_selection_and_callback(self):
        minimum = max(b.winfo_reqwidth() for b in self.buttons) + 4
        chosen = self.buttons[4]
        chosen.state(['selected'])
        chosen.focus_force()
        self.root.update()
        self.assertEqual(self.root.focus_get(), chosen)
        for columns, width in ((3, minimum * 3 + 8), (2, minimum * 2 + 8),
                               (1, minimum + 8), (3, minimum * 3 + 8)):
            self.resize(width)
            self.assertEqual(self.layout.columns, columns)
            for i, button in enumerate(self.buttons):
                info = button.grid_info()
                self.assertEqual((info['row'], info['column']), divmod(i, columns))
                self.assertTrue(button.winfo_ismapped())
                self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
            self.assertTrue(chosen.instate(['selected']))
            chosen.focus_force()
            self.root.update()
            self.assertEqual(self.root.focus_get(), chosen)
        chosen.invoke()
        self.assertEqual(self.calls, [4])

    def test_reflow_after_text_changes_without_window_resize(self):
        self.resize(600)
        self.buttons[0].configure(width=42)
        self.layout.refresh()
        self.root.update()
        needed = max(b.winfo_reqwidth() for b in self.buttons) + 4
        self.assertEqual(self.layout.columns, column_count(self.frame.winfo_width(), needed, 6))
        self.assertLess(self.layout.columns, 3)


if __name__ == '__main__':
    unittest.main()
