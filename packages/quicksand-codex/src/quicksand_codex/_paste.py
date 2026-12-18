"""Paste multiline or Unicode input using only the guest X11 clipboard."""

import subprocess
import sys
import tkinter


def main() -> None:
    """Serve the text while the focused guest application requests the paste."""
    text = sys.stdin.read()
    app = tkinter.Tk()
    app.withdraw()
    app.clipboard_clear()
    app.clipboard_append(text)
    # XTerm expects PRIMARY. Taking PRIMARY from a graphical editor would
    # cancel its selection before the paste can replace the selected text.
    window = subprocess.check_output(["xdotool", "getactivewindow"], timeout=2).strip()
    window_class = subprocess.check_output(
        ["xprop", "-id", window, "WM_CLASS"], timeout=2
    )
    if b'"XTerm"' in window_class:

        def selection(start: str, size: str) -> str:
            """Return the requested chunk of the terminal paste."""
            return text[int(start) : int(start) + int(size)]

        app.selection_handle(selection, selection="PRIMARY", type="UTF8_STRING")
        app.selection_own(selection="PRIMARY")
    app.update()
    subprocess.run(["xdotool", "key", "Shift_L+Insert"], check=True, timeout=2)
    app.after(200, app.quit)
    app.mainloop()
    app.destroy()


if __name__ == "__main__":
    main()
