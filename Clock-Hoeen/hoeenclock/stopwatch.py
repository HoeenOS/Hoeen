"""Stopwatch: the time big, round Lap/Reset and Start/Stop buttons like an iPhone's, the laps below (the fastest
green, the slowest red). It keeps running while the app is closed: the start is kept in the settings."""

from gi.repository import Adw, GLib, Gtk

from . import store


class StopwatchPage(Gtk.Box):
    def __init__(self, settings):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.settings = settings
        self._tick_id = 0
        self.current_lap = None
        self._last_total = 0

        self.time = Gtk.Label(margin_top=36)
        self.time.add_css_class('stopwatch-time')
        self.append(self.time)

        buttons = Gtk.Box(spacing=0, margin_start=36, margin_end=36)
        self.left = Gtk.Button(halign=Gtk.Align.START, hexpand=True)
        self.left.add_css_class('round-button')
        self.left.connect('clicked', lambda *_: self._left())
        self.right = Gtk.Button(halign=Gtk.Align.END, hexpand=True)
        self.right.add_css_class('round-button')
        self.right.connect('clicked', lambda *_: self._right())
        buttons.append(self.left)
        buttons.append(self.right)
        clamp = Adw.Clamp(maximum_size=520)
        clamp.set_child(buttons)
        self.append(clamp)

        self.laps = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START)
        self.laps.add_css_class('laps')
        laps_clamp = Adw.Clamp(maximum_size=520, margin_start=18, margin_end=18, margin_bottom=18)
        laps_clamp.set_child(self.laps)
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scrolled.set_child(laps_clamp)
        self.append(scrolled)

        settings.connect('changed', self._changed)
        self.connect('map', lambda *_: self._sync())
        self.connect('unmap', lambda *_: self._stop_ticking())
        self._sync()

    # ---------- the state, in the settings ----------

    @property
    def running(self):
        return self.settings.get_int64('stopwatch-start') > 0

    def elapsed(self):
        start = self.settings.get_int64('stopwatch-start')
        if start > 0:
            return max(0, store.now_usec() - start)
        return self.settings.get_int64('stopwatch-elapsed')

    def _changed(self, settings, key):
        if key.startswith('stopwatch-'):
            self._sync()

    def _right(self):
        if self.running:
            self.settings.set_int64('stopwatch-elapsed', self.elapsed())
            self.settings.set_int64('stopwatch-start', 0)
        else:
            self.settings.set_int64('stopwatch-start', store.now_usec() - self.settings.get_int64('stopwatch-elapsed'))

    def _left(self):
        if self.running:
            laps = store.load(self.settings, 'stopwatch-laps')
            store.save(self.settings, 'stopwatch-laps', laps + [self.elapsed()])
        else:
            self.settings.set_int64('stopwatch-elapsed', 0)
            store.save(self.settings, 'stopwatch-laps', [])

    # ---------- showing it ----------

    def _sync(self):
        running = self.running
        elapsed = self.elapsed()
        self.right.set_label('Stop' if running else 'Start')
        for name in ('start', 'stop'):
            self.right.remove_css_class(name)
        self.right.add_css_class('stop' if running else 'start')
        self.left.set_label('Lap' if running or elapsed == 0 else 'Reset')
        self.left.set_sensitive(running or elapsed > 0)
        self._show_laps()
        self._update()
        if running and self.get_mapped():
            self._start_ticking()
        else:
            self._stop_ticking()

    def _show_laps(self):
        self.laps.remove_all()
        totals = store.load(self.settings, 'stopwatch-laps')
        self._last_total = totals[-1] if totals else 0
        self.current_lap = None
        if not totals and not self.running:
            self.laps.set_visible(False)
            return
        self.laps.set_visible(True)
        lengths = [b - a for a, b in zip([0] + totals, totals)]
        fastest = min(lengths) if len(lengths) > 1 else None
        slowest = max(lengths) if len(lengths) > 1 else None
        # the lap running now on top
        self.current_lap = self._lap_row(len(lengths) + 1, 0)
        self.laps.append(self.current_lap)
        for n, length in reversed(list(enumerate(lengths, 1))):
            row = self._lap_row(n, length)
            if length == fastest:
                row.add_css_class('lap-fastest')
            elif length == slowest:
                row.add_css_class('lap-slowest')
            self.laps.append(row)

    def _lap_row(self, n, length):
        row = Gtk.ListBoxRow(activatable=False)
        box = Gtk.Box(margin_top=10, margin_bottom=10, margin_start=8, margin_end=8)
        name = Gtk.Label(label=f'Lap {n}', hexpand=True, xalign=0)
        time = Gtk.Label(label=store.format_stopwatch(length))
        time.add_css_class('numeric')
        box.append(name)
        box.append(time)
        row.set_child(box)
        row.time_label = time
        return row

    def _update(self):
        elapsed = self.elapsed()
        self.time.set_label(store.format_stopwatch(elapsed))
        if self.current_lap:
            self.current_lap.time_label.set_label(store.format_stopwatch(elapsed - self._last_total))

    def _start_ticking(self):
        if not self._tick_id:
            self._tick_id = self.time.add_tick_callback(lambda *_: self._update() or GLib.SOURCE_CONTINUE)

    def _stop_ticking(self):
        if self._tick_id:
            self.time.remove_tick_callback(self._tick_id)
            self._tick_id = 0
