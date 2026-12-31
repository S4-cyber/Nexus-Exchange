"""Drive the real Windows Scout example buttons with isolated, disposable data."""

import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def children(widget):
    for child in widget.winfo_children():
        yield child
        yield from children(child)


def control(parent, kind, text):
    result, = (item for item in children(parent) if isinstance(item, kind) and item.cget("text") == text)
    return result


def exercise(root):
    from nexus_exchange import gguf_runtime as rt

    try:
        root.update()
        tabs = next(item for item in children(root)
                    if isinstance(item, ttk.Notebook) and item.index("end") == 7)
        tabs.select(5)
        root.update()
        research = root.nametowidget(tabs.tabs()[1])
        gemma = control(research, ttk.Button, "Ask Gemma 4")
        deepseek = control(research, ttk.Button, "Ask DeepSeek")
        stop = control(research, ttk.Button, "Stop review")
        if not all(item.instate(["disabled"]) for item in (gemma, deepseek, stop)):
            raise RuntimeError("Review was enabled while halted")
        control(root, ttk.Button, "Resume offline").invoke()
        tabs.select(1)
        root.update()
        frame = gemma.master.master
        status, = (item for item in frame.winfo_children() if isinstance(item, ttk.Label))
        for model, button in (("DeepSeek", deepseek), ("Gemma 4", gemma)):
            if not button.instate(["!disabled"]):
                raise RuntimeError("Review failed to resume")
            button.invoke()
            if not stop.instate(["!disabled"]) or not all(
                item.instate(["disabled"]) for item in (gemma, deepseek)
            ):
                raise RuntimeError("Review did not acquire the worker")
            deadline = time.monotonic() + 180
            while stop.instate(["!disabled"]):
                if time.monotonic() >= deadline:
                    raise TimeoutError("Review did not finish")
                root.update()
                time.sleep(0.05)
            text = status.cget("text")
            if not any(text.startswith(model + " · " + msg)
                       for msg in ("Matches the first check.", "Different suggestion.", "No suggestion.")):
                raise RuntimeError("Unexpected Scout result: " + text)
            with rt.exclusive(rt.bundled_store()):
                print(model, "OK, real Scout result", text, flush=True)
        control(root, ttk.Button, "Emergency halt").invoke()
        root.update()
        if not all(item.instate(["disabled"]) for item in (gemma, deepseek, stop)):
            raise RuntimeError("Emergency halt did not disable review")
        print("Halt and resume OK", flush=True)
    finally:
        root.tk.call(root.protocol("WM_DELETE_WINDOW"))


def main():
    import desktop
    from nexus_exchange import gguf_runtime as rt

    engine = rt.engine_directory(rt.bundled_store())
    if sys.platform != "win32" or rt.engine_digest(engine) != rt.WINDOWS_BUNDLE:
        raise RuntimeError("Expected the verified portable Windows worker")
    print("Windows desktop review using", rt.worker_name(engine), flush=True)
    with (tempfile.TemporaryDirectory(prefix="Nexus test ") as tmp,
          patch.object(tk.Tk, "mainloop", exercise)):
        desktop.main(data_directory=Path(tmp))


if __name__ == "__main__":
    main()
