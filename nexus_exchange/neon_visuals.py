"""Local native cockpit visuals; no external assets, timers or action policy."""
BLACK = "#050508"
PANEL = "#0B0C11"
PANEL_ALT = "#111019"
GREEN = "#7CFF8A"
TEXT = "#B6FFC0"
MUTED = "#95B2A0"
PURPLE = "#B86CFF"
PURPLE_DARK = "#28143F"
EDGE = "#9B4DFF"
DISABLED = "#829388"
TILE_STYLE = "SourceTile.TButton"


def contrast_ratio(first, second):
    """Relative-luminance contrast for the fixed hex palette."""
    def luminance(color):
        values = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
        linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in values]
        return sum(a * b for a, b in zip(linear, (.2126, .7152, .0722)))
    low, high = sorted((luminance(first), luminance(second)))
    return (high + .05) / (low + .05)


def _rounded_image(root, fill, edge, halo):
    import tkinter as tk
    size = 32
    image = tk.PhotoImage(master=root, width=size, height=size)
    def inside(x, y, inset):
        if not (inset <= x < size-inset and inset <= y < size-inset):
            return False
        radius = 8-inset
        dx = max(0, inset+radius-x, x-(size-inset-radius-1))
        dy = max(0, inset+radius-y, y-(size-inset-radius-1))
        return dx*dx+dy*dy <= radius*radius
    for y in range(size):
        for x in range(size):
            if inside(x, y, 0):
                color = fill if inside(x, y, 3) else edge if inside(x, y, 1) else halo
                image.put(color, to=(x, y))
    return image


def install_source_style(root, style):
    """A nine-slice rounded border around a real ttk button and native focus ring."""
    existing = getattr(root, "_nexus_source_tile_images", None)
    if existing is not None:
        return existing
    images = (
        _rounded_image(root, PANEL_ALT, EDGE, "#281744"),
        _rounded_image(root, PURPLE_DARK, PURPLE, "#56328A"),
        _rounded_image(root, "#201330", PURPLE, "#42266A"),
        _rounded_image(root, PANEL, "#593878", "#21172E"),
    )
    normal, selected, hover, disabled = images
    style.element_create("NeonSource.border", "image", normal,
                         ("disabled", disabled), ("selected", selected),
                         ("pressed", selected), ("focus", hover), ("active", hover),
                         border=(10, 10, 10, 10), padding=(4, 3), sticky="nsew")
    style.layout(TILE_STYLE, [("NeonSource.border", {"sticky": "nswe", "children": [
        ("Button.focus", {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [
                ("Button.label", {"sticky": "nswe"})]})]})]})])
    style.configure(TILE_STYLE, foreground=GREEN, background=PANEL_ALT,
                    font=("Segoe UI", 10, "bold"), padding=(5, 3), focuscolor=GREEN)
    style.map(TILE_STYLE, foreground=[("disabled", DISABLED), ("selected", "#D1FFD7"),
                                      ("active", "#D1FFD7")])
    root._nexus_source_tile_images = images
    return images


def neon_heading(parent, text):
    """Decorative static heading: outer halo, black outline, then a crisp core."""
    import tkinter as tk
    from tkinter import font
    face = font.Font(root=parent, family="Segoe UI", size=12, weight="bold")
    height = face.metrics("linespace")+8
    canvas = tk.Canvas(parent, background=BLACK, highlightthickness=0,
                       borderwidth=0, width=1, height=height, takefocus=False)
    canvas._nexus_heading_font = face
    x, y = 4, height//2
    offsets = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
    for radius, color, tag in ((3, "#133B20", "glow"), (2, "#28643A", "glow"), (1, BLACK, "outline")):
        for dx, dy in offsets:
            canvas.create_text(x+dx*radius, y+dy*radius, text=text, fill=color,
                               font=face, anchor="w", tags=(tag,))
    canvas.create_text(x, y, text=text, fill=GREEN, font=face, anchor="w", tags=("core",))
    return canvas


# Fixed, simple 20-pixel line icons. Distinct silhouettes supplement the source
# name; neither the icon nor its color is an eligibility indicator.
_ICONS = {
    "sam": (((2, 7), (10, 2), (17, 7), (2, 7)), ((3, 16), (16, 16)),
            ((2, 18), (17, 18)), ((5, 8), (5, 15)), ((10, 8), (10, 15)), ((14, 8), (14, 15))),
    "ted": (((5, 3), (14, 3), (17, 6), (17, 13), (14, 16), (5, 16), (2, 13), (2, 6), (5, 3)),
            ((10, 3), (7, 7), (7, 12), (10, 16), (13, 12), (13, 7), (10, 3)), ((2, 10), (17, 10))),
    "uk_tender": (((4, 17), (4, 3), (15, 3), (15, 17), (4, 17)), ((8, 17), (8, 13), (11, 13), (11, 17)),
                  ((7, 6), (8, 6)), ((11, 6), (12, 6)), ((7, 10), (8, 10)), ((11, 10), (12, 10))),
    "uk_contracts": (((4, 2), (12, 2), (16, 6), (16, 17), (4, 17), (4, 2)),
                     ((12, 2), (12, 6), (16, 6)), ((7, 9), (13, 9)), ((7, 12), (13, 12)), ((7, 15), (11, 15))),
    "canada": (((2, 7), (17, 7), (17, 16), (2, 16), (2, 7)), ((7, 7), (7, 4), (12, 4), (12, 7)),
               ((2, 10), (9, 12), (17, 10)), ((9, 10), (11, 10), (11, 13), (9, 13), (9, 10))),
    "usaspending": (((3, 3), (16, 3), (17, 6), (2, 6), (3, 3)), ((4, 6), (4, 17), (15, 17), (15, 6)),
                    ((7, 10), (12, 10)), ((7, 14), (12, 14))),
}


def source_icon(root, source):
    import tkinter as tk
    image = tk.PhotoImage(master=root, width=20, height=20)
    for path in _ICONS.get(source, _ICONS["uk_contracts"]):
        for (x1, y1), (x2, y2) in zip(path, path[1:]):
            steps = max(abs(x2-x1), abs(y2-y1), 1)
            for i in range(steps+1):
                x = round(x1+(x2-x1)*i/steps)
                y = round(y1+(y2-y1)*i/steps)
                image.put(GREEN, to=(x, y))
    return image
