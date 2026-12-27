"""Place the desktop window inside its monitor's usable work area at startup."""

import sys


def fit_bounds(work, width, height, margin=16):
    left, top, right, bottom = work
    available_w, available_h = right - left, bottom - top
    width = min(width, max(1, available_w - 2 * margin))
    height = min(height, max(1, available_h - 2 * margin))
    return left + (available_w - width) // 2, top + (available_h - height) // 2, width, height


def center_on_start(window):
    if sys.platform != "win32":
        return

    # WinForms has already applied DPI scaling. Use outer bounds and working
    # area in the same units, including title bar and excluding the taskbar.
    from System.Drawing import Size
    from System.Windows.Forms import FormStartPosition, Screen

    form = window.native
    area = Screen.FromHandle(form.Handle).WorkingArea
    x, y, width, height = fit_bounds(
        (area.Left, area.Top, area.Right, area.Bottom), form.Width, form.Height
    )
    form.StartPosition = FormStartPosition.Manual
    minimum = form.MinimumSize
    form.MinimumSize = Size(min(minimum.Width, width), min(minimum.Height, height))
    form.SetBounds(x, y, width, height)
