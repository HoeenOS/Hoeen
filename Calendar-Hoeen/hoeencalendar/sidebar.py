"""The sidebar, as on macOS: the calendars by account with a checkbox in their color (hidden ones are left out, also
of Widgets Hoeen's Calendar widget), a new calendar, and the small month below."""

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from .common import rounded_rect
from .year import MiniMonth

COLORS = ['#ff453a', '#ff9f0a', '#ffd60a', '#30d158', '#64d2ff', '#0a84ff', '#bf5af2', '#ac8e68']


class ColorCheck(Gtk.DrawingArea):
    """A checkbox in a calendar's color."""

    def __init__(self, rgb, active):
        super().__init__(content_width=16, content_height=16, valign=Gtk.Align.CENTER)
        self.rgb = rgb
        self.active = active
        self.set_draw_func(self._draw)

    def set_active(self, active):
        self.active = active
        self.queue_draw()

    def _draw(self, area, cr, width, height):
        rounded_rect(cr, 1, 1, width - 2, height - 2, 4)
        if self.active:
            cr.set_source_rgb(*self.rgb)
            cr.fill()
            cr.set_source_rgb(1, 1, 1)
            cr.set_line_width(2)
            cr.move_to(4.2, 8.4)
            cr.line_to(6.8, 11)
            cr.line_to(11.8, 5.2)
            cr.stroke()
        else:
            cr.set_source_rgb(*self.rgb)
            cr.set_line_width(1.6)
            cr.stroke()


class CalendarRow(Gtk.ListBoxRow):
    def __init__(self, sidebar, calendar):
        super().__init__()
        self.calendar = calendar
        self.sidebar = sidebar
        box = Gtk.Box(spacing=10, margin_top=4, margin_bottom=4, margin_start=4, margin_end=4)
        self.check = ColorCheck(calendar.rgb, calendar.visible)
        name = Gtk.Label(label=calendar.name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        box.append(self.check)
        box.append(name)
        if not calendar.writable:
            lock = Gtk.Image(icon_name='changes-prevent-symbolic', tooltip_text='Can’t be changed here')
            lock.add_css_class('dim-label')
            box.append(lock)
        self.set_child(box)
        click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        click.connect('pressed', self._menu)
        self.add_controller(click)

    def toggle(self):
        visible = not self.calendar.visible
        self.calendar.store.set_visible(self.calendar.uid, visible)
        self.check.set_active(visible)

    def _menu(self, gesture, n, x, y):
        actions = [('Show Only This Calendar', lambda: self.sidebar.only(self.calendar))]
        if self.calendar.source.get_writable():
            actions += [('Rename…', lambda: self.sidebar.rename(self.calendar)),
                        ('Color…', lambda: self.sidebar.recolor(self.calendar))]
        if self.calendar.writable:
            actions.append(('Use for New Events', lambda: self.sidebar.make_default(self.calendar)))
        if self.calendar.removable:
            actions.append(('Delete…', lambda: self.sidebar.delete(self.calendar)))
        menu = Gio.Menu()
        group = Gio.SimpleActionGroup()
        for i, (label, callback) in enumerate(actions):
            action = Gio.SimpleAction.new(f'a{i}', None)
            action.connect('activate', lambda a, p, cb=callback: cb())
            group.add_action(action)
            menu.append(label, f'row.a{i}')
        self.insert_action_group('row', group)
        popover = Gtk.PopoverMenu(menu_model=menu, has_arrow=False)
        popover.set_parent(self)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        popover.set_pointing_to(rect)
        popover.connect('closed', lambda p: GLib.idle_add(p.unparent))
        popover.popup()


class Sidebar(Gtk.Box):
    def __init__(self, window, store):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.add_css_class('calendar-sidebar')
        self.window = window
        self.store = store

        self.groups = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_start=10, margin_end=10,
                              margin_top=6)
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scrolled.set_child(self.groups)
        self.append(scrolled)

        new = Gtk.Button(margin_start=10, margin_end=10, margin_bottom=6, halign=Gtk.Align.START)
        new.set_child(Adw.ButtonContent(icon_name='list-add-symbolic', label='New Calendar'))
        new.add_css_class('flat')
        new.connect('clicked', lambda *_: self.new_calendar())
        self.append(new)
        self.append(Gtk.Separator())

        self.mini = MiniMonth(store)
        self.mini.set_margin_start(12)
        self.mini.set_margin_end(12)
        self.mini.set_margin_top(10)
        self.mini.set_margin_bottom(12)
        self.append(self.mini)

        store.connect('calendars-changed', lambda *_: self.rebuild())
        store.connect('changed', lambda *_: self.mini.refresh())
        self.rebuild()

    def rebuild(self):
        while child := self.groups.get_first_child():
            self.groups.remove(child)
        groups = {}
        for calendar in self.store.sorted_calendars():
            groups.setdefault(calendar.group, []).append(calendar)
        for name, calendars in groups.items():
            title = Gtk.Label(label=name, xalign=0, margin_top=10, margin_start=6)
            title.add_css_class('sidebar-group')
            self.groups.append(title)
            box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            box.add_css_class('navigation-sidebar')
            box.connect('row-activated', lambda b, row: row.toggle())
            for calendar in calendars:
                box.append(CalendarRow(self, calendar))
            self.groups.append(box)

    # ---------- the calendars' menu ----------

    def only(self, calendar):
        if self.store.settings:
            self.store.settings.set_strv('hidden-calendars',
                                         [uid for uid in self.store.calendars if uid != calendar.uid])
        self.rebuild()

    def make_default(self, calendar):
        if self.store.settings:
            self.store.settings.set_string('default-calendar', calendar.uid)
        self.window.toast(f'New events go to “{calendar.name}”')

    def _name_dialog(self, heading, name, button, callback, color=None):
        dialog = Adw.AlertDialog(heading=heading)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        entry = Gtk.Entry(text=name, activates_default=True, placeholder_text='Name')
        box.append(entry)
        colors = None
        if color is not None:
            colors = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
            first = None
            for value in COLORS:
                toggle = Gtk.ToggleButton(group=first, active=value == color, tooltip_text=value)
                toggle.add_css_class('color-choice')
                toggle.add_css_class('circular')
                swatch = Gtk.DrawingArea(content_width=18, content_height=18)
                rgb = tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))
                swatch.set_draw_func(lambda a, cr, w, h, rgb=rgb: (cr.arc(w / 2, h / 2, 9, 0, 6.3),
                                                                    cr.set_source_rgb(*rgb), cr.fill()))
                toggle.set_child(swatch)
                toggle.color = value
                first = first or toggle
                colors.append(toggle)
            box.append(colors)
        dialog.set_extra_child(box)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('ok', button)
        dialog.set_response_appearance('ok', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response('ok')
        dialog.set_close_response('cancel')

        def response(d, answer):
            if answer != 'ok' or not entry.get_text().strip():
                return
            chosen = None
            if colors is not None:
                child = colors.get_first_child()
                while child:
                    if child.get_active():
                        chosen = child.color
                    child = child.get_next_sibling()
            callback(entry.get_text().strip(), chosen)

        dialog.connect('response', response)
        dialog.present(self.window)
        entry.grab_focus()

    def new_calendar(self):
        def create(name, color):
            try:
                self.store.new_calendar(name, color or COLORS[5])
            except GLib.Error as e:
                self.window.toast(f'Could not create the calendar: {e.message}')
        self._name_dialog('New Calendar', '', 'Create', create, color=COLORS[5])

    def rename(self, calendar):
        self._name_dialog('Rename Calendar', calendar.name, 'Rename',
                          lambda name, color: self.store.change_calendar(calendar, name=name))

    def recolor(self, calendar):
        self._name_dialog('Calendar Color', calendar.name, 'Change',
                          lambda name, color: self.store.change_calendar(calendar, name=name, color=color),
                          color=calendar.color if calendar.color in COLORS else COLORS[5])

    def delete(self, calendar):
        dialog = Adw.AlertDialog(heading=f'Delete “{calendar.name}”?',
                                 body='The calendar and all its events are deleted. This can’t be undone.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('delete', 'Delete')
        dialog.set_response_appearance('delete', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response('cancel')

        def response(d, answer):
            if answer == 'delete':
                try:
                    self.store.delete_calendar(calendar)
                except GLib.Error as e:
                    self.window.toast(f'Could not delete the calendar: {e.message}')

        dialog.connect('response', response)
        dialog.present(self.window)
