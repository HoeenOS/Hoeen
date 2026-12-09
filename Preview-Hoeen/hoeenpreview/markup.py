"""Mark Up: drawing on a picture, like macOS Preview's Markup toolbar.

Pen, highlighter, arrow, rectangle, ellipse, text, redact (a black bar: nothing of what is under it is kept) and crop,
in seven colours and three widths; undo and redo. Done saves the marked-up picture into its file (PNG and JPEG; other
formats are saved as a PNG beside it), Save As… elsewhere, Copy puts it into the clipboard. Everything is kept in the
picture's own pixels: a shape's width and a text's size follow the picture's size, not the zoom.
"""

import math
import os
import tempfile

import cairo
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('Pango', '1.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango, PangoCairo  # noqa: E402

COLORS = (('Red', (0.96, 0.23, 0.19)), ('Orange', (1.0, 0.58, 0.0)), ('Yellow', (1.0, 0.8, 0.0)),
          ('Green', (0.2, 0.78, 0.35)), ('Blue', (0.0, 0.48, 1.0)), ('Black', (0.08, 0.08, 0.08)),
          ('White', (1.0, 1.0, 1.0)))
# a line's width as a part of the picture's longer side, and a text's size
WIDTHS = (('Thin', 0.0022, 0.018), ('Medium', 0.0045, 0.026), ('Thick', 0.009, 0.038))
TOOLS = (('pen', 'Pen'), ('highlighter', 'Highlighter'), ('arrow', 'Arrow'), ('rectangle', 'Rectangle'),
         ('ellipse', 'Ellipse'), ('text', 'Text'), ('redact', 'Redact'), ('crop', 'Crop'))
SAVED_IN_PLACE = {'.png': 'png', '.jpg': 'jpeg', '.jpeg': 'jpeg'}
CLICK = 4           # pixels on screen a press may move and still be a click (text)


class Shape:
    def __init__(self, kind, color, width, size, point):
        self.kind = kind
        self.color = color
        self.width = width
        self.size = size        # a text's size
        self.points = [point]
        self.text = ''

    def bounds(self):
        (x0, y0), (x1, y1) = self.points[0], self.points[-1]
        return min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)


def surface_from_texture(texture):
    """the picture as a cairo surface of its own (ARGB32: BGRA in memory, premultiplied)"""
    downloader = Gdk.TextureDownloader.new(texture)
    downloader.set_format(Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED)
    data, stride = downloader.download_bytes()
    width, height = texture.get_width(), texture.get_height()
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    target, pixels = surface.get_data(), data.get_data()
    own = surface.get_stride()
    if own == stride:
        target[:] = pixels
    else:
        row = width * 4
        for y in range(height):
            target[y * own:y * own + row] = pixels[y * stride:y * stride + row]
    surface.mark_dirty()
    return surface


def texture_from_surface(surface):
    surface.flush()
    return Gdk.MemoryTexture.new(surface.get_width(), surface.get_height(), Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                 GLib.Bytes.new(bytes(surface.get_data())), surface.get_stride())


def text_layout(cr, shape):
    layout = PangoCairo.create_layout(cr)
    font = Pango.FontDescription.from_string('Sans Bold')
    font.set_absolute_size(shape.size * Pango.SCALE)
    layout.set_font_description(font)
    layout.set_text(shape.text, -1)
    return layout


def draw_shape(cr, shape):
    r, g, b = shape.color
    cr.save()
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    (x0, y0), (x1, y1) = shape.points[0], shape.points[-1]
    if shape.kind in ('pen', 'highlighter'):
        points = shape.points if len(shape.points) > 1 else shape.points + [(x0 + 0.01, y0)]
        if shape.kind == 'highlighter':
            cr.set_source_rgba(r, g, b, 0.38)
            cr.set_line_width(shape.width * 5)
            cr.set_line_cap(cairo.LINE_CAP_SQUARE)
        else:
            cr.set_source_rgb(r, g, b)
            cr.set_line_width(shape.width)
        cr.move_to(*points[0])
        for point in points[1:]:
            cr.line_to(*point)
        cr.stroke()
    elif shape.kind == 'arrow':
        angle = math.atan2(y1 - y0, x1 - x0)
        head = max(shape.width * 4.5, 10)
        length = math.hypot(x1 - x0, y1 - y0)
        cr.set_source_rgb(r, g, b)
        cr.set_line_width(shape.width)
        if length > head * 0.6:
            back = head * 0.8
            cr.move_to(x0, y0)
            cr.line_to(x1 - back * math.cos(angle), y1 - back * math.sin(angle))
            cr.stroke()
        cr.move_to(x1, y1)
        for side in (-1, 1):
            cr.line_to(x1 - head * math.cos(angle + side * 0.45), y1 - head * math.sin(angle + side * 0.45))
        cr.close_path()
        cr.fill()
    elif shape.kind in ('rectangle', 'ellipse'):
        x, y, w, h = shape.bounds()
        cr.set_source_rgb(r, g, b)
        cr.set_line_width(shape.width)
        if shape.kind == 'rectangle':
            cr.set_line_join(cairo.LINE_JOIN_MITER)
            cr.rectangle(x, y, w, h)
        elif w > 0 and h > 0:
            cr.save()
            cr.translate(x + w / 2, y + h / 2)
            cr.scale(w / 2, h / 2)
            cr.arc(0, 0, 1, 0, 2 * math.pi)
            cr.restore()
        cr.stroke()
    elif shape.kind == 'redact':
        x, y, w, h = shape.bounds()
        cr.set_source_rgb(0, 0, 0)
        cr.rectangle(x, y, w, h)
        cr.fill()
    elif shape.kind == 'text' and shape.text:
        layout = text_layout(cr, shape)
        cr.move_to(x0, y0)
        PangoCairo.layout_path(cr, layout)
        # an outline in the opposite brightness: readable on any picture
        light = 0.299 * r + 0.587 * g + 0.114 * b > 0.6
        cr.set_source_rgba(0, 0, 0, 0.55) if light else cr.set_source_rgba(1, 1, 1, 0.85)
        cr.set_line_width(max(1.5, shape.size / 9))
        cr.stroke_preserve()
        cr.set_source_rgb(r, g, b)
        cr.fill()
    cr.restore()


class MarkupCanvas(Gtk.DrawingArea):
    """the picture with its shapes, fitted into the window; draws with the editor's tool"""

    def __init__(self, editor):
        super().__init__(hexpand=True, vexpand=True, focusable=True, css_classes=['preview-canvas'])
        self.editor = editor
        self.set_draw_func(self._draw)
        drag = Gtk.GestureDrag()
        drag.connect('drag-begin', self._begin)
        drag.connect('drag-update', self._update)
        drag.connect('drag-end', self._end)
        self.add_controller(drag)
        self.current = None
        self.crop_drag = None
        self.set_cursor(Gdk.Cursor.new_from_name('crosshair'))

    # where the shown part of the picture is in the window
    def _layout(self):
        editor = self.editor
        vx, vy, vw, vh = editor.view_rect()
        width, height = self.get_width() or 1, self.get_height() or 1
        scale = min((width - 32) / vw, (height - 32) / vh, 2.0)
        scale = max(scale, 0.01)
        return scale, (width - vw * scale) / 2 - vx * scale, (height - vh * scale) / 2 - vy * scale

    def to_picture(self, x, y):
        scale, ox, oy = self._layout()
        return (x - ox) / scale, (y - oy) / scale

    def _draw(self, _area, cr, _width, _height):
        editor = self.editor
        if editor.base is None:
            return
        scale, ox, oy = self._layout()
        vx, vy, vw, vh = editor.view_rect()
        cr.translate(ox, oy)
        cr.scale(scale, scale)
        cr.rectangle(vx, vy, vw, vh)
        cr.clip()
        cr.set_source_surface(editor.base, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_GOOD)
        cr.paint()
        for shape in editor.shapes():
            draw_shape(cr, shape)
        if self.current:
            draw_shape(cr, self.current)
        if self.crop_drag:
            x, y, w, h = self.crop_drag.bounds()
            cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
            cr.rectangle(vx, vy, vw, vh)
            cr.rectangle(x, y, w, h)
            cr.set_source_rgba(0, 0, 0, 0.5)
            cr.fill()
            cr.rectangle(x, y, w, h)
            cr.set_source_rgb(1, 1, 1)
            cr.set_line_width(1.5 / scale)
            cr.set_dash([6 / scale, 4 / scale])
            cr.stroke()

    def _begin(self, _gesture, x, y):
        self.grab_focus()
        editor = self.editor
        point = self.to_picture(x, y)
        self.start = (x, y)
        if editor.tool == 'crop':
            self.crop_drag = Shape('crop', (1, 1, 1), 0, 0, point)
        elif editor.tool != 'text':
            self.current = editor.new_shape(editor.tool, point)

    def _update(self, _gesture, dx, dy):
        point = self.to_picture(self.start[0] + dx, self.start[1] + dy)
        vx, vy, vw, vh = self.editor.view_rect()
        point = (min(max(point[0], vx), vx + vw), min(max(point[1], vy), vy + vh))
        target = self.crop_drag or self.current
        if target is None:
            return
        if target.kind in ('pen', 'highlighter'):
            target.points.append(point)
        else:
            target.points[1:] = [point]
        self.queue_draw()

    def _end(self, _gesture, dx, dy):
        editor = self.editor
        clicked = math.hypot(dx, dy) < CLICK
        if editor.tool == 'text':
            if clicked:
                editor.ask_text(self.to_picture(*self.start), self.start)
        elif self.crop_drag:
            x, y, w, h = self.crop_drag.bounds()
            self.crop_drag = None
            if w >= 8 and h >= 8:
                editor.crop_to((round(x), round(y), round(w), round(h)))
        elif self.current:
            shape, self.current = self.current, None
            # a click with the pen is a dot; other shapes need some size
            if shape.kind in ('pen', 'highlighter') or not clicked:
                editor.add(shape)
        self.queue_draw()


class MarkupEditor(Gtk.Box):
    """the toolbar and the canvas; window.markup_done(saved_file or None) when left"""

    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.base = None
        self.file = None
        self.tool = 'pen'
        self.color = COLORS[0][1]
        self.width_index = 1
        self.actions = []       # ('shape', Shape) or ('crop', before, after)
        self.undone = []
        self.saved_at = 0       # how many actions the file has

        bar = Gtk.Box(spacing=12, css_classes=['toolbar', 'markup-bar'])
        tools = Gtk.Box(css_classes=['linked'])
        self.tool_buttons = {}
        group = None
        for key, name in TOOLS:
            button = Gtk.ToggleButton(icon_name=f'hoeen-markup-{key}-symbolic', tooltip_text=name, group=group)
            group = group or button
            button.connect('toggled', lambda b, k=key: b.get_active() and self._choose_tool(k))
            tools.append(button)
            self.tool_buttons[key] = button
        bar.append(tools)

        colors = Gtk.Box(spacing=4, css_classes=['markup-colors'])
        self.color_buttons = []
        group = None
        for index, (name, _rgb) in enumerate(COLORS):
            button = Gtk.ToggleButton(tooltip_text=name, group=group, valign=Gtk.Align.CENTER,
                                      css_classes=['markup-color', f'markup-color-{index}'])
            group = group or button
            button.connect('toggled', lambda b, i=index: b.get_active() and self._choose_color(i))
            colors.append(button)
            self.color_buttons.append(button)
        bar.append(colors)

        widths = Gtk.Box(css_classes=['linked'])
        group = None
        self.width_buttons = []
        for index, (name, _line, _text) in enumerate(WIDTHS):
            dot = Gtk.Box(css_classes=['markup-width', f'markup-width-{index}'], halign=Gtk.Align.CENTER,
                          valign=Gtk.Align.CENTER)
            button = Gtk.ToggleButton(child=dot, tooltip_text=name, group=group)
            group = group or button
            button.connect('toggled', lambda b, i=index: b.get_active() and setattr(self, 'width_index', i))
            widths.append(button)
            self.width_buttons.append(button)
        bar.append(widths)

        bar.append(Gtk.Box(hexpand=True))
        self.undo_button = Gtk.Button(icon_name='edit-undo-symbolic', tooltip_text='Undo (Ctrl+Z)')
        self.undo_button.connect('clicked', lambda *_: self.undo())
        self.redo_button = Gtk.Button(icon_name='edit-redo-symbolic', tooltip_text='Redo (Shift+Ctrl+Z)')
        self.redo_button.connect('clicked', lambda *_: self.redo())
        history = Gtk.Box(css_classes=['linked'])
        history.append(self.undo_button)
        history.append(self.redo_button)
        bar.append(history)

        menu = Gio.Menu()
        menu.append('Copy', 'markup.copy')
        menu.append('Save As…', 'markup.save-as')
        menu.append('Revert to Original', 'markup.revert')
        more = Gtk.MenuButton(icon_name='view-more-symbolic', menu_model=menu, tooltip_text='More')
        bar.append(more)
        cancel = Gtk.Button(label='Cancel')
        cancel.connect('clicked', lambda *_: self.leave(ask=True))
        bar.append(cancel)
        self.done_button = Gtk.Button(label='Done', css_classes=['suggested-action'], tooltip_text='Save (Ctrl+S)')
        self.done_button.connect('clicked', lambda *_: self.done())
        bar.append(self.done_button)
        self.append(bar)

        self.canvas = MarkupCanvas(self)
        self.append(self.canvas)

        actions = Gio.SimpleActionGroup()
        for name, callback in (('copy', self.copy), ('save-as', self.save_as), ('revert', self.revert)):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', lambda *_a, c=callback: c())
            actions.add_action(action)
        self.insert_action_group('markup', actions)

        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        for trigger, callback in (('<Control>z', self.undo), ('<Control><Shift>z', self.redo),
                                  ('<Control>y', self.redo), ('<Control>s', self.done),
                                  ('<Control><Shift>s', self.save_as), ('<Control>c', self.copy),
                                  ('Escape', lambda: self.leave(ask=True))):
            keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                           action=Gtk.CallbackAction.new(lambda *_a, c=callback: c() or True)))
        self.add_controller(keys)

    # ---------- state ----------

    def start(self, file, texture):
        self.file = file
        self.base = surface_from_texture(texture)
        self.actions, self.undone, self.saved_at = [], [], 0
        self.tool_buttons[self.tool].set_active(True)
        self.color_buttons[[rgb for _n, rgb in COLORS].index(self.color)].set_active(True)
        self.width_buttons[self.width_index].set_active(True)
        self._update_buttons()
        self.canvas.queue_draw()
        self.canvas.grab_focus()

    @property
    def changed(self):
        return len(self.actions) != self.saved_at

    def crop(self):
        crop = None
        for action in self.actions:
            if action[0] == 'crop':
                crop = action[2]
        return crop

    def view_rect(self):
        if self.base is None:
            return 0, 0, 1, 1
        return self.crop() or (0, 0, self.base.get_width(), self.base.get_height())

    def shapes(self):
        return [action[1] for action in self.actions if action[0] == 'shape']

    def new_shape(self, kind, point):
        longer = max(self.base.get_width(), self.base.get_height())
        _name, line, text = WIDTHS[self.width_index]
        return Shape(kind, self.color, max(2.0, longer * line), max(14.0, longer * text), point)

    def add(self, shape):
        self.actions.append(('shape', shape))
        self.undone = []
        self._update_buttons()

    def crop_to(self, rect):
        x, y, w, h = rect
        vx, vy, vw, vh = self.view_rect()
        x, y = max(x, vx), max(y, vy)
        rect = (x, y, min(w, vx + vw - x), min(h, vy + vh - y))
        self.actions.append(('crop', self.crop(), rect))
        self.undone = []
        self._update_buttons()

    def undo(self):
        if self.actions:
            self.undone.append(self.actions.pop())
            self._update_buttons()
            self.canvas.queue_draw()

    def redo(self):
        if self.undone:
            self.actions.append(self.undone.pop())
            self._update_buttons()
            self.canvas.queue_draw()

    def _update_buttons(self):
        self.undo_button.set_sensitive(bool(self.actions))
        self.redo_button.set_sensitive(bool(self.undone))

    def _choose_tool(self, key):
        self.tool = key
        self.canvas.set_cursor(Gdk.Cursor.new_from_name('text' if key == 'text' else 'crosshair'))

    def _choose_color(self, index):
        self.color = COLORS[index][1]

    def ask_text(self, point, at):
        """a field at the click: Enter puts the text there"""
        entry = Gtk.Entry(placeholder_text='Text', width_chars=24)
        popover = Gtk.Popover(child=entry, has_arrow=True, position=Gtk.PositionType.TOP)
        popover.set_parent(self.canvas)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(at[0]), int(at[1]), 1, 1
        popover.set_pointing_to(rect)

        def put(*_args):
            text = entry.get_text().strip()
            popover.popdown()
            if text:
                shape = self.new_shape('text', point)
                shape.text = text
                # the click is where the text's first line sits, its middle
                shape.points = [(point[0], point[1] - shape.size * 0.6)]
                self.add(shape)
                self.canvas.queue_draw()
        entry.connect('activate', put)
        popover.connect('closed', lambda p: GLib.idle_add(p.unparent))
        popover.popup()
        entry.grab_focus()

    # ---------- the result ----------

    def render(self):
        """the marked-up picture in full size (only the cropped part)"""
        x, y, w, h = self.view_rect()
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(w), int(h))
        cr = cairo.Context(surface)
        cr.translate(-x, -y)
        cr.set_source_surface(self.base, 0, 0)
        cr.paint()
        for shape in self.shapes():
            draw_shape(cr, shape)
        surface.flush()
        return surface

    def copy(self):
        Gdk.Display.get_default().get_clipboard().set(texture_from_surface(self.render()))
        self.window.toasts.add_toast(Adw.Toast(title='Copied'))

    def _write(self, path, kind):
        """atomically: a file beside it, then renamed over it"""
        surface = self.render()
        folder = os.path.dirname(path)
        handle, temporary = tempfile.mkstemp(prefix='.markup-', suffix='.tmp', dir=folder)
        os.close(handle)
        try:
            if kind == 'png':
                surface.write_to_png(temporary)
            else:
                pixbuf = Gdk.pixbuf_get_from_texture(texture_from_surface(surface))
                pixbuf.savev(temporary, 'jpeg', ['quality'], ['92'])
            if os.path.exists(path):
                os.chmod(temporary, os.stat(path).st_mode & 0o777)
            else:
                os.chmod(temporary, 0o644)
            os.replace(temporary, path)
        except BaseException:
            if os.path.exists(temporary):
                os.unlink(temporary)
            raise

    def done(self):
        if not self.changed:
            self.leave()
            return
        path = self.file.get_path()
        kind = SAVED_IN_PLACE.get(os.path.splitext(path or '')[1].lower())
        if not path or not kind:
            self.save_as()
            return
        try:
            self._write(path, kind)
        except (OSError, GLib.Error) as error:
            self.window.close_after_markup = False
            self.window.problem(f'Not saved: {getattr(error, "strerror", None) or error}')
            return
        self.saved_at = len(self.actions)
        self.window.markup_done(self.file)

    def save_as(self):
        dialog = Gtk.FileDialog(title='Save As', modal=True)
        stem = os.path.splitext(self.file.get_basename() or 'Picture')[0]
        dialog.set_initial_name(f'{stem} (marked up).png')
        if self.file.get_parent():
            dialog.set_initial_folder(self.file.get_parent())

        def chosen(dialog, result):
            try:
                target = dialog.save_finish(result)
            except GLib.Error:
                # not saved after all: a window that was closing stays
                self.window.close_after_markup = False
                return
            path = target.get_path()
            kind = SAVED_IN_PLACE.get(os.path.splitext(path)[1].lower(), 'png')
            try:
                self._write(path, kind)
            except (OSError, GLib.Error) as error:
                self.window.problem(f'Not saved: {getattr(error, "strerror", None) or error}')
                return
            self.saved_at = len(self.actions)
            self.window.markup_done(target)
        dialog.save(self.window, None, chosen)

    def revert(self):
        self.undone = list(reversed(self.actions)) + self.undone
        self.actions = []
        self._update_buttons()
        self.canvas.queue_draw()

    def leave(self, ask=False):
        if ask and self.changed:
            self.ask_to_save(lambda answer: answer == 'discard' and self.window.markup_done(None))
            return
        self.window.markup_done(None)

    def ask_to_save(self, then):
        """then('save' | 'discard' | 'cancel'); Save saves first (and so leaves), Cancel stays"""
        dialog = Adw.AlertDialog(heading='Save the changes?',
                                 body=f'Your marks on “{self.file.get_basename()}” are lost if you don’t save them.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('discard', 'Don’t Save')
        dialog.add_response('save', 'Save')
        dialog.set_response_appearance('discard', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_response_appearance('save', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response('save')
        dialog.set_close_response('cancel')

        def answered(dialog, result):
            response = dialog.choose_finish(result)
            if response == 'save':
                self.done()
            elif response == 'discard':
                self.saved_at = len(self.actions)
            then(response)
        dialog.choose(self.window, None, answered)
