"""A list of reminders, as on macOS: its name big in its color with the count, each reminder with a round checkbox in
the list's color, the title to type into right there, notes, date, repeating, the flag; an ⓘ for the details. The
last row adds a reminder."""

import math

from gi.repository import Adw, GLib, GObject, Gtk, Pango

from . import store as st

COMPLETE_DELAY_MSEC = 900


def label(text, css=None, **kwargs):
    widget = Gtk.Label(label=text, **kwargs)
    for name in (css or '').split():
        widget.add_css_class(name)
    return widget


class CheckCircle(Gtk.DrawingArea):
    """The round checkbox: a ring in the list's color, filled with a check when done."""

    __gsignals__ = {'toggled': (GObject.SignalFlags.RUN_LAST, None, ())}

    def __init__(self, rgb, done):
        super().__init__(content_width=22, content_height=22, valign=Gtk.Align.START, margin_top=2,
                         focusable=True, can_target=True)
        self.add_css_class('check-circle')
        self.rgb = rgb
        self.done = done
        self.set_draw_func(self._draw)
        click = Gtk.GestureClick()
        click.connect('released', lambda *_: self.emit('toggled'))
        self.add_controller(click)
        self.set_cursor_from_name('pointer')

    def set_done(self, done):
        self.done = done
        self.queue_draw()

    def _draw(self, area, cr, w, h):
        r = min(w, h) / 2 - 1.5
        cr.arc(w / 2, h / 2, r, 0, 2 * math.pi)
        if self.done:
            cr.set_source_rgb(*self.rgb)
            cr.fill()
            cr.set_source_rgb(1, 1, 1)
            cr.set_line_width(2)
            cr.move_to(w / 2 - 5, h / 2)
            cr.line_to(w / 2 - 1.5, h / 2 + 3.5)
            cr.line_to(w / 2 + 5, h / 2 - 3.5)
            cr.stroke()
        else:
            cr.set_source_rgba(*self.rgb, 0.85)
            cr.set_line_width(1.6)
            cr.stroke()


class ReminderRow(Gtk.ListBoxRow):
    def __init__(self, page, reminder, show_list):
        super().__init__(activatable=False, selectable=False)
        self.page = page
        self.reminder = reminder
        self.add_css_class('reminder-row')
        box = Gtk.Box(spacing=10, margin_top=7, margin_bottom=7, margin_start=4, margin_end=4)

        self.check = CheckCircle(reminder.list.rgb, reminder.completed)
        self.check.connect('toggled', lambda *_: self._toggle())
        box.append(self.check)

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, spacing=1)
        top = Gtk.Box(spacing=4)
        level = st.priority_level(reminder.priority)
        if level:
            marks = label('!' * level, 'priority')
            marks.set_markup(f'<span foreground="{reminder.list.color}" weight="bold">{"!" * level}</span>')
            top.append(marks)
        self.title = Gtk.Entry(text=reminder.summary, has_frame=False, hexpand=True,
                               placeholder_text='New Reminder', editable=reminder.list.writable)
        self.title.add_css_class('title-entry')
        if reminder.completed:
            self.title.add_css_class('done')
        self.title.connect('activate', lambda *_: self._save_title())
        focus = Gtk.EventControllerFocus()
        focus.connect('leave', lambda *_: self._save_title())
        self.title.add_controller(focus)
        top.append(self.title)
        text.append(top)

        details = []
        if reminder.notes:
            notes = label(reminder.notes.splitlines()[0], 'notes', xalign=0, ellipsize=Pango.EllipsizeMode.END)
            text.append(notes)
        line = Gtk.Box(spacing=6)
        if reminder.due:
            due = label(reminder.due_text(), 'due' + (' overdue' if reminder.overdue else ''), xalign=0)
            line.append(due)
            details.append(due)
        if reminder.repeat() != 'none':
            line.append(Gtk.Image(icon_name='view-refresh-symbolic', css_classes=['repeat']))
            details.append(line)
        if show_list:
            name = label(reminder.list.name, 'list-name', xalign=0)
            name.set_markup(f'<span foreground="{reminder.list.color}">{GLib.markup_escape_text(reminder.list.name)}'
                            '</span>')
            line.append(name)
            details.append(name)
        if details:
            text.append(line)
        box.append(text)

        if reminder.flagged:
            flag = Gtk.Image(icon_name='hoeen-flag-symbolic', valign=Gtk.Align.START, margin_top=4)
            flag.add_css_class('flag')
            box.append(flag)
        self.info = Gtk.Button(icon_name='hoeen-info-symbolic', valign=Gtk.Align.START, tooltip_text='Details',
                               opacity=0)
        self.info.add_css_class('flat')
        self.info.add_css_class('circular')
        self.info.add_css_class('info-button')
        self.info.connect('clicked', lambda *_: self.page.details(self))
        box.append(self.info)
        motion = Gtk.EventControllerMotion()
        motion.connect('enter', lambda *_: self.info.set_opacity(1))
        motion.connect('leave', lambda *_: self.info.set_opacity(0))
        self.add_controller(motion)
        self.set_child(box)

    def _save_title(self):
        text = self.title.get_text().strip()
        if self.reminder.list.writable and text and text != self.reminder.summary:
            self.reminder.summary = text
            self.page.save(self.reminder, {'summary': text}, self.reminder.list)

    def _toggle(self):
        if not self.reminder.list.writable:
            return
        done = not self.check.done
        self.check.set_done(done)
        if done:
            self.title.add_css_class('done')
        else:
            self.title.remove_css_class('done')
        # a moment to see it checked before it goes from the list
        GLib.timeout_add(COMPLETE_DELAY_MSEC, lambda: self.page.complete(self.reminder, done) or GLib.SOURCE_REMOVE)


class NewRow(Gtk.ListBoxRow):
    """The last row: type a reminder, Enter adds it (and the next one)."""

    def __init__(self, page, rgb):
        super().__init__(activatable=False, selectable=False)
        self.page = page
        box = Gtk.Box(spacing=10, margin_top=7, margin_bottom=7, margin_start=4, margin_end=4)
        plus = Gtk.Image(icon_name='list-add-symbolic', valign=Gtk.Align.CENTER)
        plus.add_css_class('new-plus')
        box.append(plus)
        self.entry = Gtk.Entry(has_frame=False, hexpand=True, placeholder_text='New Reminder')
        self.entry.add_css_class('title-entry')
        self.entry.connect('activate', lambda *_: self._add())
        box.append(self.entry)
        self.set_child(box)

    def _add(self):
        text = self.entry.get_text().strip()
        if text:
            self.entry.set_text('')
            self.page.add(text)


class ListPage(Gtk.ScrolledWindow):
    """What a list (or a smart list, or a search) holds."""

    def __init__(self, window, store):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=True)
        self.window = window
        self.store = store
        self.which = 'today'
        self.search = ''
        self.show_completed = False
        self._popover = None

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=12, margin_bottom=24, margin_start=24,
                         margin_end=24)
        header = Gtk.Box(margin_bottom=8)
        self.title = label('', 'list-title', xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        self.count = label('', 'list-count')
        header.append(self.title)
        header.append(self.count)
        column.append(header)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.add_css_class('reminders')
        column.append(self.list)
        self.empty = label('', 'empty', margin_top=40, wrap=True, justify=Gtk.Justification.CENTER)
        column.append(self.empty)
        clamp = Adw.Clamp(maximum_size=860)
        clamp.set_child(column)
        self.set_child(clamp)
        self.new_row = None

    def show(self, which, search=''):
        self.which = which
        self.search = search
        self.refresh()
        self.get_vadjustment().set_value(0)

    def target_list(self):
        """Where a new reminder goes: the list shown, else the default one."""
        task_list = self.store.lists.get(self.which)
        if task_list and task_list.writable:
            return task_list
        return self.store.default_list()

    def refresh(self):
        if self._popover and self._popover.get_visible():
            return
        focused = self.new_row and self.new_row.entry.has_focus()
        self.list.remove_all()
        if self.search:
            title, color = f'Results for “{self.search}”', '#8e8e93'
            reminders = self.store.in_list('all', show_completed=True, search=self.search)
        else:
            title, color = self.store.title(self.which)
            reminders = self.store.in_list(self.which, show_completed=self.show_completed)
        self.title.set_markup(f'<span foreground="{color}">{GLib.markup_escape_text(title)}</span>')
        self.count.set_markup(f'<span foreground="{color}">{len([r for r in reminders if not r.completed]) or ""}'
                              '</span>')
        show_list = self.which in st.SMART or bool(self.search)
        last_header = None
        for reminder in reminders:
            header = self._section(reminder)
            if header and header != last_header:
                row = Gtk.ListBoxRow(activatable=False, selectable=False)
                row.add_css_class('section')
                section = label(header, 'section-title', xalign=0)
                if self.which in ('all', 'completed') or self.search:
                    section.set_markup(f'<span foreground="{reminder.list.color}">'
                                       f'{GLib.markup_escape_text(header)}</span>')
                row.set_child(section)
                self.list.append(row)
                last_header = header
            self.list.append(ReminderRow(self, reminder, show_list and self.which not in ('all', 'completed')))
        target = self.target_list()
        self.new_row = None
        if self.which != 'completed' and not self.search and target:
            self.new_row = NewRow(self, target.rgb)
            self.list.append(self.new_row)
            if focused:
                self.new_row.entry.grab_focus()
        if not reminders:
            self.empty.set_label({'today': 'Nothing due today.', 'scheduled': 'No reminders with a date.',
                                  'flagged': 'No flagged reminders.', 'completed': 'Nothing completed yet.'}
                                 .get(self.which, 'No reminders.') if not self.search else 'Nothing found.')
            self.empty.set_visible(True)
        else:
            self.empty.set_visible(False)

    def _section(self, reminder):
        if self.search or self.which in ('all', 'completed'):
            return reminder.list.name
        if self.which == 'scheduled':
            if reminder.overdue:
                return 'Overdue'
            return reminder.due_text().split(',')[0] if reminder.due else None
        return None

    def focus_new(self):
        if self.new_row:
            self.new_row.entry.grab_focus()

    # ---------- changes ----------

    def _guard(self, action):
        try:
            action()
        except GLib.Error as e:
            self.window.toast(f'Could not change the reminder: {e.message}')

    def add(self, text):
        target = self.target_list()
        if not target:
            self.window.toast('There is no list reminders can go to')
            return
        fields = {'summary': text}
        if self.which in ('today', 'scheduled'):
            fields.update(due=st.today(), has_time=False)
        if self.which == 'flagged':
            fields['flagged'] = True
        self._guard(lambda: self.store.save(None, fields, target))

    def save(self, reminder, fields, task_list):
        self._guard(lambda: self.store.save(reminder, fields, task_list))

    def complete(self, reminder, done):
        self._guard(lambda: self.store.set_completed(reminder, done))

    def details(self, row):
        from .editor import ReminderPopover
        if self._popover:
            self._popover.popdown()
        popover = ReminderPopover(self, row.reminder)
        popover.set_parent(row.info)
        popover.connect('closed', lambda p: GLib.idle_add(self._drop_popover, p))
        self._popover = popover
        popover.popup()

    def _drop_popover(self, popover):
        popover.save()
        popover.unparent()
        if self._popover is popover:
            self._popover = None
        self.refresh()
        return GLib.SOURCE_REMOVE
