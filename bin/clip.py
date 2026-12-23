"""Put stdin on the X clipboard and keep serving it (X11 clipboards live in the owning process).
Exits when another app takes the clipboard, or after an hour. No network, no files."""
import sys, tkinter as tk
text = sys.stdin.read()
r = tk.Tk(); r.withdraw()
r.clipboard_clear(); r.clipboard_append(text); r.update()
def check():
    try:
        cur = r.clipboard_get()
    except tk.TclError:
        cur = None
    if cur != text:
        r.destroy(); return
    r.after(1000, check)
r.after(1000, check); r.after(3_600_000, r.destroy)
r.mainloop()
