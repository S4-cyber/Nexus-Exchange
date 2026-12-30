"""Native combobox selection across Tk 8.6 and 9."""
from tkinter.ttk import Combobox


def selection_index(widget: Combobox) -> int:
    """Return the exact selected index, or -1 for no matching value.

    Tk 9 returns an empty string for a cleared or obsolete value. Some
    tkinter versions call getint on that string inside Combobox.current().
    Read the Tcl result before converting it. Preserve all real widget errors.
    """
    raw = widget.tk.call(str(widget), "current")
    return -1 if raw == "" else widget.tk.getint(raw)
