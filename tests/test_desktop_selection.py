"""No implicit selection or fallback to the last item on either supported Tk series."""
from tkinter import TclError, Tk, ttk
from tk_case import NativeTkCase
from unittest.mock import Mock

from nexus_exchange.desktop_selection import selection_index


class SelectionIndexTests(NativeTkCase):
    def test_normalizes_only_the_native_empty_result(self):
        widget = Mock()
        widget.tk.getint.side_effect = int
        for value, expected in [("", -1), (-1, -1), ("0", 0), (0, 0), (1, 1)]:
            with self.subTest(value=value):
                widget.tk.call.return_value = value
                self.assertEqual(selection_index(widget), expected)
                widget.tk.call.assert_called_with(str(widget), "current")
        widget.tk.call.side_effect = TclError("widget destroyed")
        with self.assertRaises(TclError):
            selection_index(widget)

    def test_stale_label_does_not_fall_back_to_another_row(self):
        try:
            root = Tk()
        except TclError:
            self.skipTest("Native Tk display unavailable")
        self.addCleanup(root.destroy)
        root.withdraw()
        picker = ttk.Combobox(root, state="readonly", values=("First plan", "Second plan"))
        self.assertEqual(selection_index(picker), -1)
        picker.current(0)
        self.assertEqual(selection_index(picker), 0)
        picker.current(1)
        self.assertEqual(selection_index(picker), 1)
        picker.configure(values=("Different plan",))
        self.assertEqual(selection_index(picker), -1)
        picker.set("")
        self.assertEqual(selection_index(picker), -1)
