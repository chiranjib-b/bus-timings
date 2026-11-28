import os
import threading
import traceback
from datetime import datetime, timezone, timedelta

import pygame

ENV = os.environ.get("ENVIRONMENT", "development").lower()

# Loading system fonts via pygame.font.SysFont() shells out to fc-list, which can hang for minutes
# on a Pi, so look for known font files directly and fall back to pygame's built-in font.
FONT_PATHS = {
    False: [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ],
    True: [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ],
}

# UI palette (deep matte tech theme)
BACKGROUND_CLR = (15, 18, 26)
CARD_CLR = (24, 30, 43)
BAND_CLR = (32, 40, 57)
TEXT_PRIMARY = (240, 244, 255)
TEXT_MUTED = (140, 155, 175)
ACCENT_GREEN = (0, 230, 135)
BORDER_CLR = (40, 52, 74)

SG_TZ = timezone(timedelta(hours=8))


class FontCache:
    """Caches fonts by (size, bold) and picks the largest size that fits a given space."""

    def __init__(self):
        self._cache = {}
        self._paths = {}

    def get(self, size, bold=False):
        size = max(8, int(size))
        key = (size, bold)
        font = self._cache.get(key)
        if font is None:
            path = self._paths.get(bold)
            if path is None:
                path = next((p for p in FONT_PATHS[bold] if os.path.exists(p)), "")
                self._paths[bold] = path
            font = pygame.font.Font(path or None, size)
            self._cache[key] = font
        return font

    def fit(self, text, max_width, max_size, bold=False, min_size=12):
        """Largest font (<= max_size) in which `text` fits within max_width."""
        size = int(max_size)
        while size > min_size:
            font = self.get(size, bold)
            if font.size(text)[0] <= max_width:
                return font
            size -= 2
        return self.get(min_size, bold)


def widest(fonts, strings):
    """The string that renders widest (so one font size can be chosen for a whole group)."""
    probe = fonts.get(40, True)
    return max(strings, key=lambda s: probe.size(s)[0])


def wrap_text(text, font, max_width):
    lines, current = [], ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if current and font.size(trial)[0] > max_width:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def fit_wrapped(fonts, text, max_width, max_height, max_size, bold=True, min_size=14, max_lines=2):
    """Largest font at which `text` wraps into <= max_lines lines that fit in the box."""
    size = int(max_size)
    while size >= min_size:
        font = fonts.get(size, bold)
        lines = wrap_text(text, font, max_width)
        if (
            len(lines) <= max_lines
            and len(lines) * font.get_linesize() <= max_height
            and all(font.size(line)[0] <= max_width for line in lines)
        ):
            return font, lines
        size -= 2
    font = fonts.get(min_size, bold)
    return font, wrap_text(text, font, max_width)[:max_lines]


def render_dashboard(screen, status_data, fonts, now=None, message=None):
    """Draw the whole dashboard. Every dimension is derived from the screen size, so it adapts to
    any resolution (tuned for 1024x600: a header row plus up to ~3 data rows in 2 columns)."""
    W, H = screen.get_size()
    now = now or datetime.now(SG_TZ)
    pad = max(8, W // 64)
    screen.fill(BACKGROUND_CLR)

    # --- Title bar ---
    title_h = round(H * 0.095)
    title_rect = pygame.Rect(pad, pad, W - 2 * pad, title_h)
    pygame.draw.rect(screen, CARD_CLR, title_rect, border_radius=8)
    pygame.draw.rect(screen, BORDER_CLR, title_rect, 2, border_radius=8)
    title_font = fonts.fit("LTA LIVE TRANSIT FEED", title_rect.w - 2 * pad, title_h * 0.58, bold=True)
    title_surf = title_font.render("LTA LIVE TRANSIT FEED", True, TEXT_PRIMARY)
    screen.blit(title_surf, (title_rect.x + pad, title_rect.centery - title_surf.get_height() // 2))

    # --- Footer ---
    footer_text = f"Singapore Live Transit Datastream — Last Updated: {now.strftime('%I:%M:%S %p')}"
    footer_font = fonts.fit(footer_text, W - 2 * pad, H * 0.036)
    footer_surf = footer_font.render(footer_text, True, TEXT_MUTED)
    footer_y = H - footer_surf.get_height() - pad // 2
    screen.blit(footer_surf, (pad + 4, footer_y))

    col_top = pad + title_h + pad
    col_bottom = footer_y - pad // 2
    col_h = col_bottom - col_top

    columns = sorted(status_data.keys())
    if not columns:
        msg = message or "Waiting for live API data packet sync..."
        font = fonts.fit(msg, W - 4 * pad, H * 0.05, bold=True)
        screen.blit(font.render(msg, True, TEXT_MUTED), (2 * pad, col_top + pad))
        return

    # --- Column / row geometry ---
    gap = pad
    col_w = (W - 2 * pad - gap * (len(columns) - 1)) // len(columns)
    inner = pad
    inner_w = col_w - 2 * inner

    buses = sorted({bus for col in columns for bus in status_data[col]})
    n_rows = max(1, len(buses))
    header_h = round(col_h * 0.18)
    row_h = min(round(col_h * 0.27), (col_h - header_h - inner) // n_rows)

    time_lists = [times for col in columns for times in status_data[col].values()]
    n_times = max([len(t) for t in time_lists] + [3])
    all_times = [t for times in time_lists for t in times] or ["00m"]

    label_zone = round(inner_w * 0.27)
    cell_w = (inner_w - label_zone) // n_times
    time_font = fonts.fit(widest(fonts, all_times), cell_w - 18, row_h * 0.50, bold=True)
    bus_font = fonts.fit(widest(fonts, buses or ["00"]), label_zone - 6, row_h * 0.50, bold=True)

    # --- Draw each column ---
    for ci, col in enumerate(columns):
        x = pad + ci * (col_w + gap)
        rect = pygame.Rect(x, col_top, col_w, col_h)
        pygame.draw.rect(screen, CARD_CLR, rect, border_radius=8)
        pygame.draw.rect(screen, BORDER_CLR, rect, 2, border_radius=8)

        # Header (wraps onto 2 lines if the direction name is long)
        head_font, lines = fit_wrapped(fonts, str(col).upper(), inner_w, header_h - 12, header_h * 0.40)
        line_h = head_font.get_linesize()
        ty = col_top + (header_h - line_h * len(lines)) // 2
        for line in lines:
            screen.blit(head_font.render(line, True, ACCENT_GREEN), (x + inner, ty))
            ty += line_h
        pygame.draw.line(screen, BORDER_CLR, (x + inner, col_top + header_h), (x + col_w - inner, col_top + header_h), 2)

        # Data rows, centred in the space below the header
        rows_y = col_top + header_h + (col_h - header_h - n_rows * row_h) // 2
        col_data = status_data[col]
        for ri, bus_id in enumerate(buses):
            top = rows_y + ri * row_h
            cy = top + row_h // 2
            if ri % 2 == 0:
                pygame.draw.rect(screen, BAND_CLR, (x + inner // 2, top + 2, col_w - inner, row_h - 4), border_radius=6)

            bus_surf = bus_font.render(str(bus_id), True, TEXT_PRIMARY)
            screen.blit(bus_surf, (x + inner, cy - bus_surf.get_height() // 2))

            times = col_data.get(bus_id) or []
            if not times:
                dash = time_font.render("--", True, TEXT_MUTED)
                screen.blit(dash, (x + inner + label_zone, cy - dash.get_height() // 2))
                continue
            for ti, t in enumerate(times):
                if t == "--":
                    colour = TEXT_MUTED
                elif ti == 0:
                    colour = ACCENT_GREEN
                else:
                    colour = TEXT_PRIMARY
                surf = time_font.render(t, True, colour)
                cx = x + inner + label_zone + ti * cell_w + cell_w // 2
                screen.blit(surf, (cx - surf.get_width() // 2, cy - surf.get_height() // 2))


class LCDDisplay:
    def __init__(self, width=None, height=None):
        # width/height are optional overrides. By default the app uses the screen's own size.
        self.width = width
        self.height = height

        # RAW dictionary status payload: { column header: { bus no: [times] } }
        self.status_data = {}
        self.message = None  # optional text shown when there is no data (e.g. paused overnight)
        self.is_running = True

        self.thread = threading.Thread(target=self._run_display_loop, daemon=True)
        self.thread.start()

    def _create_screen(self):
        if ENV == "production":
            # Borderless fullscreen at the display's native size (or an explicit override, scaled)
            if self.width and self.height:
                screen = pygame.display.set_mode((self.width, self.height), pygame.FULLSCREEN | pygame.SCALED)
            else:
                screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        else:
            # Development: a normal window that never exceeds the desktop
            info = pygame.display.Info()
            w = self.width or min(1024, info.current_w or 1024)
            h = self.height or min(600, info.current_h or 600)
            screen = pygame.display.set_mode((w, h))
        self.width, self.height = screen.get_size()
        return screen

    def _run_display_loop(self):
        if "DISPLAY" not in os.environ and "WAYLAND_DISPLAY" not in os.environ:
            os.environ["SDL_VIDEODRIVER"] = "dummy"
            print("No screen detected. Running Pygame in headless testing mode.")

        # Init only what is needed; pygame.init() also starts audio, which spams ALSA underruns
        pygame.display.init()
        pygame.font.init()
        screen = self._create_screen()
        pygame.display.set_caption("LTA Transit Live Dashboard")
        pygame.mouse.set_visible(False)  # kiosk mode
        print(f"Display initialised at {self.width}x{self.height}")

        fonts = FontCache()
        clock = pygame.time.Clock()

        while self.is_running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                    self.is_running = False

            try:
                render_dashboard(screen, dict(self.status_data), fonts, message=self.message)
                pygame.display.flip()
            except Exception:
                traceback.print_exc()

            clock.tick(4)  # data changes every few seconds; a low frame rate keeps a Pi Zero cool

        pygame.quit()

    def update_data(self, real_status_dict):
        """Pass your RAW live status dictionary straight here from main.py"""
        self.status_data = real_status_dict

    def set_message(self, message):
        self.message = message

    def check_active(self):
        return self.is_running

    def close(self):
        self.is_running = False
