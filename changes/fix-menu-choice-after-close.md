kind: fixed
reason: direct request: Add ▸ Duplicate in a slide's context menu opened the Add slide dialog, which took no clicks; on GNOME with Wayland the whole desktop then stopped taking input until a forced restart

PopoverMenu (ui/kit/widgets.py) closes on a click or Enter and passes the choice on to `triggered` on the next turn of
the event loop (a queued signal, posted before the close's deleteLater). A dialog that the choice opens then starts
after the menu and its flyout are gone, instead of inside the popup's own mouse event while it still held the mouse.

NEW: Commands in menus and submenus open their dialogs reliably.
- Add ▸ Duplicate (and the other entries that open a dialog) no longer freezes the dialog or the desktop on Linux.
