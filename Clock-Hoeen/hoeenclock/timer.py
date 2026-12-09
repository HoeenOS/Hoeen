"""Timer: the same timer as Widgets Hoeen's Timer widget (both keep it in the Clock's settings). Hours, minutes and
seconds to set, the usual and the last lengths one click away; while it runs, a ring with the time left and when it
ends. GNOME Shell rings it, also while the app is closed."""

import math

from gi.repository import Adw, GLib, Gtk

from . import face, store

PRESETS = [60, 180, 300, 600, 900, 1800, 3600]
MAX_RECENTS = 4
RING_SIZE = 300


def two_digits(spin):
    spin.set_text(f'{int(spin.get_value()):02d}')
    return True


class TimerPage(Gtk.Box):
    def __init__(self, settings):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.settings = settings
        self._tick_id = 0

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.stack.add_named(self._setup_view(), 'setup')
        self.stack.add_named(self._running_view(), 'running')
        self.append(self.stack)

        settings.connect('changed', self._changed)
        self.connect('map', lambda *_: self._sync())
        self.connect('unmap', lambda *_: self._stop_ticking())
        self._sync()

    # ---------- views ----------

    def _setup_view(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24, valign=Gtk.Align.CENTER)
        picker = Gtk.Box(spacing=18, halign=Gtk.Align.CENTER)
        picker.add_css_class('time-picker')
        self.spins = []
        for unit, top in (('hours', 23), ('min', 59), ('sec', 59)):
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            spin = Gtk.SpinButton.new_with_range(0, top, 1)
            spin.set_orientation(Gtk.Orientation.VERTICAL)
            spin.set_wrap(True)
            spin.set_numeric(True)
            spin.connect('output', two_digits)
            spin.connect('value-changed', lambda *_: self._sync_start())
            spin.connect('activate', lambda *_: self._start_from_picker())
            name = Gtk.Label(label=unit)
            name.add_css_class('dim-label')
            column.append(spin)
            column.append(name)
            picker.append(column)
            self.spins.append(spin)
        box.append(picker)

        self.presets = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, halign=Gtk.Align.CENTER,
                                   max_children_per_line=8, column_spacing=8, row_spacing=8)
        box.append(self.presets)

        self.start_button = Gtk.Button(label='Start', halign=Gtk.Align.CENTER)
        self.start_button.add_css_class('round-button')
        self.start_button.add_css_class('start')
        self.start_button.connect('clicked', lambda *_: self._start_from_picker())
        box.append(self.start_button)
        self._fill_presets()
        self._show_duration(self.settings.get_int('timer-duration'))
        # Enter starts it; the picker isn't focused (and selected) from the start
        self.start_button.set_receives_default(True)
        self.connect('map', lambda *_: self.start_button.grab_focus() if self.state() == 'idle' else None)
        return box

    def _running_view(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=28, valign=Gtk.Align.CENTER)
        overlay = Gtk.Overlay(halign=Gtk.Align.CENTER)
        self.ring = Gtk.DrawingArea(content_width=RING_SIZE, content_height=RING_SIZE)
        self.ring.set_draw_func(self._draw_ring)
        overlay.set_child(self.ring)
        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.CENTER,
                         valign=Gtk.Align.CENTER)
        self.time = Gtk.Label()
        self.time.add_css_class('timer-time')
        ends = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        self.bell = Gtk.Image(icon_name='alarm-symbolic')
        self.ends = Gtk.Label()
        ends.add_css_class('timer-ends')
        ends.append(self.bell)
        ends.append(self.ends)
        center.append(self.time)
        center.append(ends)
        overlay.add_overlay(center)
        box.append(overlay)

        buttons = Gtk.Box(margin_start=36, margin_end=36)
        self.cancel = Gtk.Button(label='Cancel', halign=Gtk.Align.START, hexpand=True)
        self.cancel.add_css_class('round-button')
        self.cancel.connect('clicked', lambda *_: self._cancel())
        self.pause = Gtk.Button(halign=Gtk.Align.END, hexpand=True)
        self.pause.add_css_class('round-button')
        self.pause.connect('clicked', lambda *_: self._pause_resume())
        buttons.append(self.cancel)
        buttons.append(self.pause)
        clamp = Adw.Clamp(maximum_size=520)
        clamp.set_child(buttons)
        box.append(clamp)
        return box

    def _fill_presets(self):
        self.presets.remove_all()
        recents = [r for r in store.load(self.settings, 'timer-recents') if isinstance(r, int) and r > 0]
        lengths = recents + [p for p in PRESETS if p not in recents]
        for seconds in lengths[:8]:
            button = Gtk.Button(label=store.format_length(seconds))
            button.add_css_class('pill')
            button.add_css_class('timer-preset')
            if seconds in recents:
                button.add_css_class('recent')
                button.set_tooltip_text('Started lately')
            button.connect('clicked', lambda b, s=seconds: self.start(s))
            self.presets.append(button)
            button.get_parent().set_focusable(False)

    # ---------- the state, in the settings ----------

    def state(self):
        end = self.settings.get_int64('timer-end')
        if end > 0:
            return 'running' if end > store.now_usec() else 'done'
        if self.settings.get_int('timer-remaining') > 0:
            return 'paused'
        return 'idle'

    def remaining(self):
        state = self.state()
        if state == 'running':
            return max(0, (self.settings.get_int64('timer-end') - store.now_usec()) / store.USEC)
        if state == 'paused':
            return self.settings.get_int('timer-remaining')
        if state == 'done':
            return 0
        return self.settings.get_int('timer-duration')

    def start(self, seconds):
        seconds = max(1, min(86400, int(seconds)))
        recents = [seconds] + [r for r in store.load(self.settings, 'timer-recents') if r != seconds]
        store.save(self.settings, 'timer-recents', recents[:MAX_RECENTS])
        self.settings.set_int('timer-duration', seconds)
        self.settings.set_int('timer-remaining', 0)
        self.settings.set_int64('timer-end', store.now_usec() + seconds * store.USEC)

    def _picker_seconds(self):
        for spin in self.spins:
            spin.update()
        h, m, s = (int(spin.get_value()) for spin in self.spins)
        return h * 3600 + m * 60 + s

    def _start_from_picker(self):
        seconds = self._picker_seconds()
        if seconds > 0:
            self.start(seconds)

    def _pause_resume(self):
        state = self.state()
        if state == 'running':
            left = self.remaining()
            self.settings.set_int64('timer-end', 0)
            self.settings.set_int('timer-remaining', max(1, int(round(left))))
        elif state == 'paused':
            left = self.settings.get_int('timer-remaining')
            self.settings.set_int('timer-remaining', 0)
            self.settings.set_int64('timer-end', store.now_usec() + left * store.USEC)
        elif state == 'done':
            self.start(self.settings.get_int('timer-duration'))

    def _cancel(self):
        self.settings.set_int64('timer-end', 0)
        self.settings.set_int('timer-remaining', 0)

    # ---------- showing it ----------

    def _changed(self, settings, key):
        if key == 'timer-recents':
            self._fill_presets()
        elif key == 'timer-duration' and self.state() == 'idle':
            self._show_duration(settings.get_int('timer-duration'))
        if key.startswith('timer-'):
            self._sync()

    def _show_duration(self, seconds):
        h, rest = divmod(int(seconds), 3600)
        m, s = divmod(rest, 60)
        for spin, value in zip(self.spins, (h, m, s)):
            spin.set_value(value)

    def _sync_start(self):
        self.start_button.set_sensitive(self._picker_seconds() > 0)

    def _sync(self):
        state = self.state()
        self.stack.set_visible_child_name('setup' if state == 'idle' else 'running')
        if state != 'idle':
            self.pause.set_label({'running': 'Pause', 'paused': 'Resume', 'done': 'Repeat'}[state])
            for name in ('pause', 'start'):
                self.pause.remove_css_class(name)
            self.pause.add_css_class('pause' if state == 'running' else 'start')
            self.cancel.set_label('Done' if state == 'done' else 'Cancel')
        self._update()
        if state == 'running' and self.get_mapped():
            self._start_ticking()
        else:
            self._stop_ticking()

    def _update(self):
        state = self.state()
        left = self.remaining()
        duration = max(1, self.settings.get_int('timer-duration'))
        self.time.set_label('Done' if state == 'done' else store.format_duration(math.ceil(left), duration >= 3600))
        if state == 'running':
            end = GLib.DateTime.new_from_unix_local(self.settings.get_int64('timer-end') // store.USEC)
            self.ends.set_label(store.format_clock(end))
            self.bell.set_visible(True)
        elif state == 'paused':
            self.ends.set_label('Paused')
            self.bell.set_visible(False)
        else:
            self.ends.set_label(store.format_length(duration))
            self.bell.set_visible(False)
        self._progress = min(1, left / duration)
        self.ring.queue_draw()

    def _draw_ring(self, area, cr, width, height):
        face.draw_ring(cr, width, height, getattr(self, '_progress', 1))

    def _start_ticking(self):
        if not self._tick_id:
            self._tick_id = GLib.timeout_add(100, self._tick)

    def _tick(self):
        if self.state() != 'running':
            self._tick_id = 0
            self._sync()
            return GLib.SOURCE_REMOVE
        self._update()
        return GLib.SOURCE_CONTINUE

    def _stop_ticking(self):
        if self._tick_id:
            GLib.source_remove(self._tick_id)
            self._tick_id = 0
