"""Player Hoeen: video and audio like macOS's QuickTime Player, in the MacTahoe look.

Video: the picture on black, the controls in a glass bar that fades out while the pointer rests (back and ahead 15
seconds, play, the time line with the time played and left, the volume, full screen). Audio: a small window with the
album's cover (or a note), title, artist and album. Several files (or a folder's) play one after the other. The media
keys and GNOME Shell's media controls steer it through MPRIS.

GStreamer's GstPlay plays, its frames go to GTK through gtk4paintablesink (GtkMediaFile's own GStreamer player aborts on
MP3s with GStreamer 1.28).

Keys: Space plays and pauses, ← → 5 seconds, ↑ ↓ the volume, M mutes, F (or a double click) full screen, N and P the
next and previous file, L loops, Escape leaves full screen."""

import os
import sys

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('Gst', '1.0')
gi.require_version('GstPlay', '1.0')
from gi.repository import Adw, Gdk, Gio, GLib, Gst, GstPlay, Gtk  # noqa: E402

from .mpris import Mpris  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Player'
HERE = os.path.dirname(os.path.abspath(__file__))
RATES = ('0.5', '0.75', '1.0', '1.25', '1.5', '2.0')

Gst.init(None)


def clock(nanoseconds):
    seconds = max(0, int(nanoseconds // Gst.SECOND))
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f'{hours}:{minutes:02}:{seconds:02}' if hours else f'{minutes}:{seconds:02}'


def is_media(info):
    return (info.get_content_type() or '').startswith(('audio/', 'video/'))


def video_sink():
    """gtk4paintablesink, inside glsinkbin when GTK draws with GL (the frames then stay on the graphics card)"""
    sink = Gst.ElementFactory.make('gtk4paintablesink')
    paintable = sink.props.paintable
    if paintable.props.gl_context:
        bin_ = Gst.ElementFactory.make('glsinkbin')
        bin_.props.sink = sink
        return bin_, paintable
    return sink, paintable


class PlayerWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Player', default_width=900, default_height=560)
        self.app = app
        self.playlist = []
        self.index = 0
        self.kind = None  # 'video' or 'audio' once the file's streams are known
        self.state = GstPlay.PlayState.STOPPED
        self.duration = 0
        self.position = 0
        self.seekable = False
        self.rate = 1.0
        self.tags = {}
        self.cover_url = ''
        self.hide_id = 0
        self.pointer = None
        self.sized = False

        sink, paintable = video_sink()
        self.play = GstPlay.Play.new(GstPlay.PlayVideoOverlayVideoRenderer.new_with_sink(None, sink))
        config = self.play.get_config()
        GstPlay.Play.config_set_position_update_interval(config, 250)
        self.play.set_config(config)
        self.signals = GstPlay.PlaySignalAdapter.new(self.play)
        self.signals.connect('position-updated', self._position_updated)
        self.signals.connect('duration-changed', self._duration_changed)
        self.signals.connect('state-changed', self._state_changed)
        self.signals.connect('media-info-updated', self._media_info)
        self.signals.connect('end-of-stream', self._ended)
        self.signals.connect('error', self._error)
        self.signals.connect('seek-done', lambda *_: self.app.mpris.seeked(self))
        self.signals.connect('video-dimensions-changed', self._video_size)

        # the video
        self.picture = Gtk.Picture(paintable=paintable, content_fit=Gtk.ContentFit.CONTAIN, hexpand=True,
                                   vexpand=True, css_classes=['player-video'])
        # the audio: cover (or a note), title, artist and album
        self.art = Gtk.Image(pixel_size=240)
        note = Gtk.Box(css_classes=['player-note'], width_request=240, height_request=240)
        note.append(Gtk.Image(icon_name='audio-x-generic-symbolic', pixel_size=96, hexpand=True))
        self.cover = Gtk.Stack(css_classes=['player-cover'], overflow=Gtk.Overflow.HIDDEN, halign=Gtk.Align.CENTER)
        self.cover.add_named(note, 'note')
        self.cover.add_named(self.art, 'art')
        self.song = Gtk.Label(css_classes=['player-song'], wrap=True, justify=Gtk.Justification.CENTER)
        self.artist = Gtk.Label(css_classes=['player-artist', 'dim-label'], wrap=True,
                                justify=Gtk.Justification.CENTER)
        audio = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER,
                        halign=Gtk.Align.CENTER, margin_top=40, margin_bottom=90, margin_start=24, margin_end=24)
        for widget in (self.cover, self.song, self.artist):
            audio.append(widget)
        empty = Adw.StatusPage(icon_name='media-playback-start-symbolic', title='Player',
                               description='Open a video or a song, or drop it here')
        open_button = Gtk.Button(label='Open…', css_classes=['pill', 'suggested-action'], halign=Gtk.Align.CENTER)
        open_button.connect('clicked', lambda *_: self.open_dialog())
        empty.set_child(open_button)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(empty, 'empty')
        self.stack.add_named(self.picture, 'video')
        self.stack.add_named(audio, 'audio')

        # the controls: a glass bar over the picture
        def button(icon, tooltip, callback):
            widget = Gtk.Button(icon_name=icon, tooltip_text=tooltip, css_classes=['circular', 'flat'],
                                focus_on_click=False)
            widget.connect('clicked', lambda *_: callback())
            return widget

        back = button('media-seek-backward-symbolic', '15 seconds back', lambda: self.skip(-15))
        self.play_button = button('media-playback-start-symbolic', 'Play (Space)', self.toggle)
        self.play_button.add_css_class('player-play')
        ahead = button('media-seek-forward-symbolic', '15 seconds ahead', lambda: self.skip(15))
        self.played = Gtk.Label(label='0:00', css_classes=['numeric', 'player-time'], xalign=1)
        self.left = Gtk.Label(label='0:00', css_classes=['numeric', 'player-time'], xalign=0)
        self.scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, hexpand=True, draw_value=False,
                               focus_on_click=False, adjustment=Gtk.Adjustment(lower=0, upper=1))
        self.scale.connect('change-value', self._scrubbed)
        self.volume = Gtk.ScaleButton(icons=['audio-volume-muted-symbolic', 'audio-volume-high-symbolic',
                                             'audio-volume-low-symbolic', 'audio-volume-medium-symbolic'],
                                      focus_on_click=False,
                                      adjustment=Gtk.Adjustment(lower=0, upper=1, value=1, step_increment=0.05))
        self.volume.connect('value-changed', self._volume_changed)
        self.full_button = button('view-fullscreen-symbolic', 'Full Screen (F)', self.toggle_fullscreen)
        self.bar_box = Gtk.Box(spacing=4, css_classes=['player-bar'], halign=Gtk.Align.CENTER, valign=Gtk.Align.END,
                               margin_bottom=22, margin_start=16, margin_end=16)
        for widget in (back, self.play_button, ahead, self.played, self.scale, self.left, self.volume,
                       self.full_button):
            self.bar_box.append(widget)
        self.bar = Gtk.Revealer(child=self.bar_box, transition_type=Gtk.RevealerTransitionType.CROSSFADE,
                                valign=Gtk.Align.END)
        overlay = Gtk.Overlay(child=self.stack)
        overlay.add_overlay(self.bar)

        header = Adw.HeaderBar(css_classes=['flat'])
        self.title = Adw.WindowTitle(title='Player')
        header.set_title_widget(self.title)
        header.pack_start(button('document-open-symbolic', 'Open (Ctrl+O)', self.open_dialog))
        menu = Gio.Menu()
        speeds = Gio.Menu()
        for rate in RATES:
            speeds.append('Normal' if rate == '1.0' else f'{float(rate):g}×', f'win.rate::{rate}')
        menu.append_submenu('Speed', speeds)
        menu.append('Loop', 'win.loop')
        menu.append('Show in Files', 'win.show-in-files')
        header.pack_end(Gtk.MenuButton(icon_name='open-menu-symbolic', menu_model=menu, tooltip_text='Menu'))
        self.header = Gtk.Revealer(child=header, reveal_child=True)
        view = Adw.ToolbarView(top_bar_style=Adw.ToolbarStyle.FLAT, extend_content_to_top_edge=True)
        view.add_top_bar(self.header)
        view.set_content(overlay)
        self.toasts = Adw.ToastOverlay(child=view)
        self.set_content(self.toasts)
        self.add_css_class('player-window')

        rate = Gio.SimpleAction.new_stateful('rate', GLib.VariantType('s'), GLib.Variant('s', '1.0'))
        rate.connect('change-state', lambda action, value: self.set_rate(float(value.get_string())))
        self.add_action(rate)
        self.loop = Gio.SimpleAction.new_stateful('loop', None, GLib.Variant('b', False))
        self.loop.connect('change-state', lambda action, value: action.set_state(value))
        self.add_action(self.loop)
        show = Gio.SimpleAction.new('show-in-files', None)
        show.connect('activate', lambda *_: self.show_in_files())
        self.add_action(show)

        motion = Gtk.EventControllerMotion()
        motion.connect('motion', self._moved)
        self.add_controller(motion)
        click = Gtk.GestureClick()
        click.connect('pressed', lambda _g, n, _x, _y: n == 2 and self.toggle_fullscreen())
        self.picture.add_controller(click)
        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        for trigger, callback in (('space', self.toggle), ('k', self.toggle), ('Left', lambda: self.skip(-5)),
                                  ('Right', lambda: self.skip(5)), ('Up', lambda: self.change_volume(0.1)),
                                  ('Down', lambda: self.change_volume(-0.1)), ('m', self.mute),
                                  ('f', self.toggle_fullscreen), ('Escape', self.unfullscreen),
                                  ('n', lambda: self.step(1)), ('p', lambda: self.step(-1)),
                                  ('l', lambda: self.loop.change_state(GLib.Variant('b', not self.looping()))),
                                  ('<Control>o', self.open_dialog), ('<Control>w', self.close)):
            keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                           action=Gtk.CallbackAction.new(lambda *_a, c=callback: c() or True)))
        self.add_controller(keys)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect('drop', lambda _t, files, _x, _y: self.open_files(files.get_files()) or True)
        self.add_controller(drop)
        self.connect('notify::is-active', lambda *_: self.is_active() and self.app.mpris.speak_for(self))
        self.connect('notify::fullscreened', lambda *_: self.full_button.set_icon_name(
            'view-restore-symbolic' if self.is_fullscreen() else 'view-fullscreen-symbolic'))
        self.connect('close-request', self._closed)

    # ---------- opening ----------

    def open_dialog(self):
        media = Gtk.FileFilter(name='Videos and Music')
        media.add_mime_type('video/*')
        media.add_mime_type('audio/*')
        filters = Gio.ListStore(item_type=Gtk.FileFilter)
        filters.append(media)
        dialog = Gtk.FileDialog(title='Open', filters=filters)

        def chosen(dialog, result):
            try:
                files = dialog.open_multiple_finish(result)
            except GLib.Error:
                return
            self.open_files([files.get_item(i) for i in range(files.get_n_items())])
        dialog.open_multiple(self, None, chosen)

    def open_files(self, files):
        """the files in this order; a folder: its videos and songs by name"""
        found = []
        for file in files:
            if file.query_file_type(Gio.FileQueryInfoFlags.NONE, None) == Gio.FileType.DIRECTORY:
                try:
                    children = file.enumerate_children('standard::name,standard::content-type',
                                                       Gio.FileQueryInfoFlags.NONE, None)
                except GLib.Error:
                    continue
                found += sorted((file.get_child(info.get_name()) for info in children if is_media(info)),
                                key=lambda f: f.get_basename().casefold())
            else:
                found.append(file)
        if found:
            self.playlist = found
            self.load(0)

    def load(self, index):
        if not self.playlist:
            return
        self.index = index % len(self.playlist)
        file = self.playlist[self.index]
        self.kind = None
        self.sized = False
        self.duration = self.position = 0
        self.seekable = False
        self.tags = {}
        self._forget_cover()
        name = file.get_basename()
        self.title.set_title(name)
        self.title.set_subtitle(f'{self.index + 1} of {len(self.playlist)}' if len(self.playlist) > 1 else '')
        self.set_title(f'{name} — Player')
        self.song.set_label(os.path.splitext(name)[0])
        self.artist.set_label('')
        self.cover.set_visible_child_name('note')
        self.play.set_uri(file.get_uri())
        self.play.set_rate(self.rate)
        self.play.play()
        self.app.mpris.speak_for(self)
        self.app.mpris.changed('Metadata', 'CanGoNext', 'CanGoPrevious', 'CanSeek', window=self)

    def step(self, delta):
        if len(self.playlist) > 1:
            self.load(self.index + delta)

    # ---------- what GstPlay tells ----------

    def _media_info(self, _signals, info):
        if self.kind is None and info.get_number_of_streams():
            self.kind = 'video' if info.get_number_of_video_streams() else 'audio'
            video = self.kind == 'video'
            self.stack.set_visible_child_name(self.kind)
            self.full_button.set_visible(video)
            self.bar_box.set_halign(Gtk.Align.CENTER if video else Gtk.Align.FILL)
            self.bar_box.set_size_request(560 if video else -1, -1)
            if video:
                self.add_css_class('player-video-mode')
            else:
                self.remove_css_class('player-video-mode')
                if not (self.is_maximized() or self.is_fullscreen()):
                    self.set_default_size(400, 520)
            self._show_controls()
        if self.seekable != info.is_seekable():
            self.seekable = info.is_seekable()
            self.app.mpris.changed('CanSeek', window=self)
        found = {}
        for tags in [info.get_tags()] + [stream.get_tags() for stream in info.get_stream_list()]:
            for key, tag in (('title', Gst.TAG_TITLE), ('artist', Gst.TAG_ARTIST), ('album', Gst.TAG_ALBUM)):
                ok, value = tags.get_string(tag) if tags else (False, None)
                if ok and value and key not in found:
                    found[key] = value
        if found:
            if found != self.tags:
                self.tags = found
                if 'title' in found:
                    self.song.set_label(found['title'])
                self.artist.set_label(' — '.join(found[k] for k in ('artist', 'album') if k in found))
                self.app.mpris.changed('Metadata', window=self)
        sample = info.get_image_sample()
        if sample and not self.cover_url:
            self._show_cover(sample)

    def _video_size(self, _signals, width, height):
        """the window takes the video's shape, at most three quarters of the screen"""
        if self.sized or width <= 0 or height <= 0 or self.is_maximized() or self.is_fullscreen():
            return
        self.sized = True
        surface = self.get_surface()
        monitor = surface and self.get_display().get_monitor_at_surface(surface)
        area = monitor.get_geometry() if monitor else Gdk.Rectangle()
        limit_w, limit_h = (area.width, area.height) if monitor else (1600, 900)
        scale = min(1.0, 0.75 * limit_w / width, 0.75 * limit_h / height)
        self.set_default_size(max(480, int(width * scale)), max(270, int(height * scale)))

    def _show_cover(self, sample):
        buffer = sample.get_buffer()
        ok, mapped = buffer.map(Gst.MapFlags.READ)
        if not ok:
            return
        try:
            texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(bytes(mapped.data)))
        except GLib.Error:
            return
        finally:
            buffer.unmap(mapped)
        self.art.set_from_paintable(texture)
        self.cover.set_visible_child_name('art')
        # for the shell's media controls
        folder = os.path.join(GLib.get_user_cache_dir(), 'hoeen-player')
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f'cover-{os.getpid()}-{id(self)}-{self.index}.png')
        if texture.save_to_png(path):
            self.cover_url = GLib.filename_to_uri(path)
            self.app.mpris.changed('Metadata', window=self)

    def _forget_cover(self):
        if self.cover_url:
            try:
                os.unlink(GLib.filename_from_uri(self.cover_url)[0])
            except (OSError, GLib.Error):
                pass
        self.cover_url = ''

    def _position_updated(self, _signals, position):
        self.position = position
        self.scale.get_adjustment().configure(position, 0, max(1, self.duration), Gst.SECOND, 10 * Gst.SECOND, 0)
        self.played.set_label(clock(position))
        self.left.set_label('−' + clock(self.duration - position) if self.duration else '0:00')

    def _duration_changed(self, _signals, duration):
        self.duration = max(0, duration)
        self._position_updated(None, self.position)
        self.app.mpris.changed('Metadata', window=self)

    def _state_changed(self, _signals, state):
        self.state = state
        playing = state == GstPlay.PlayState.PLAYING
        self.play_button.set_icon_name('media-playback-pause-symbolic' if playing else 'media-playback-start-symbolic')
        self.play_button.set_tooltip_text('Pause (Space)' if playing else 'Play (Space)')
        if playing:
            self.app.mpris.speak_for(self)
        self.app.mpris.changed('PlaybackStatus', window=self)
        self._show_controls()

    def _ended(self, _signals):
        if self.looping() and len(self.playlist) == 1:
            self.play.seek(0)
        elif self.index + 1 < len(self.playlist) or self.looping():
            self.load(self.index + 1)
        else:  # like QuickTime: back to the start, paused
            self.play.pause()
            self.play.seek(0)

    def _error(self, _signals, error, _details):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(error.message), timeout=6))
        if self.kind is None:
            self.stack.set_visible_child_name('empty')

    # ---------- playing (also for MPRIS) ----------

    def status(self):
        if not self.playlist or self.state == GstPlay.PlayState.STOPPED:
            return 'Stopped'
        return 'Playing' if self.state in (GstPlay.PlayState.PLAYING, GstPlay.PlayState.BUFFERING) else 'Paused'

    def track_id(self):
        return f'/io/github/rettungsreifen/Player/Track/{self.index}'

    def metadata(self):
        file = self.playlist[self.index]
        data = {'mpris:trackid': GLib.Variant('o', self.track_id()),
                'mpris:length': GLib.Variant('x', self.duration // 1000),
                'xesam:title': GLib.Variant('s', self.tags.get('title') or self.song.get_label()),
                'xesam:url': GLib.Variant('s', file.get_uri())}
        if 'artist' in self.tags:
            data['xesam:artist'] = GLib.Variant('as', [self.tags['artist']])
        if 'album' in self.tags:
            data['xesam:album'] = GLib.Variant('s', self.tags['album'])
        if self.cover_url:
            data['mpris:artUrl'] = GLib.Variant('s', self.cover_url)
        return data

    def position_us(self):
        return self.position // 1000

    def toggle(self):
        if not self.playlist:
            self.open_dialog()
        elif self.state == GstPlay.PlayState.PLAYING:
            self.play.pause()
        else:
            self.play.play()

    def pause(self):
        self.play.pause()

    def resume(self):
        if self.playlist:
            self.play.play()

    def stop(self):
        self.play.pause()
        self.play.seek(0)

    def seek_us(self, microseconds):
        if self.seekable:
            target = max(0, microseconds * 1000)
            self.play.seek(min(target, self.duration) if self.duration else target)

    def skip(self, seconds):
        self.seek_us(self.position_us() + seconds * 1_000_000)
        self._show_controls()

    def _scrubbed(self, _scale, _scroll, value):
        if self.seekable:
            self.play.seek(int(max(0, min(value, self.duration))))
        return False

    def set_rate(self, rate):
        self.rate = rate
        self.play.set_rate(rate)
        self.lookup_action('rate').set_state(GLib.Variant('s', min(RATES, key=lambda r: abs(float(r) - rate))))
        self.app.mpris.changed('Rate', window=self)

    def looping(self):
        return self.loop.get_state().get_boolean()

    def _volume_changed(self, _button, value):
        self.play.set_volume(value ** 3)  # the slider feels even: loudness grows with about the cube root of power
        self.app.mpris.changed('Volume', window=self)

    def change_volume(self, delta):
        self.volume.set_value(max(0.0, min(1.0, self.volume.get_value() + delta)))
        self._show_controls()

    def mute(self):
        muted = not self.play.get_mute()
        self.play.set_mute(muted)
        self.toasts.add_toast(Adw.Toast(title='Muted' if muted else 'Sound on', timeout=1))

    def toggle_fullscreen(self):
        if self.is_fullscreen():
            self.unfullscreen()
        elif self.kind == 'video':
            self.fullscreen()

    def show_in_files(self):
        if self.playlist:
            Gtk.FileLauncher.new(self.playlist[self.index]).open_containing_folder(self, None, None)

    # ---------- the controls fade out while the pointer rests on a playing video ----------

    def _moved(self, _motion, x, y):
        if (x, y) != self.pointer:  # GTK also reports motion when the window only changes under a resting pointer
            self.pointer = (x, y)
            self._show_controls()

    def _show_controls(self):
        if self.kind is None:
            self.bar.set_reveal_child(False)
            self.header.set_reveal_child(True)
            return
        self.bar.set_reveal_child(True)
        self.header.set_reveal_child(True)
        self.set_cursor(None)
        if self.hide_id:
            GLib.source_remove(self.hide_id)
        self.hide_id = GLib.timeout_add_seconds(3, self._hide_controls)

    def _hide_controls(self):
        self.hide_id = 0
        if self.state == GstPlay.PlayState.PLAYING and self.kind == 'video':
            self.bar.set_reveal_child(False)
            self.header.set_reveal_child(False)
            self.set_cursor_from_name('none')
        return GLib.SOURCE_REMOVE

    def _closed(self, *_args):
        if self.hide_id:
            GLib.source_remove(self.hide_id)
            self.hide_id = 0
        self.play.stop()
        self._forget_cover()
        if self.app.mpris.window is self:
            others = [w for w in self.app.get_windows() if w is not self]
            self.app.mpris.speak_for(others[0] if others else None)
        return False


class PlayerApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_OPEN | Gio.ApplicationFlags.NON_UNIQUE)
        self.mpris = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        self.mpris = Mpris(self, APP_ID)

    def do_shutdown(self):
        self.mpris.close()
        Adw.Application.do_shutdown(self)

    def new_window(self):
        window = PlayerWindow(self)
        window.present()
        return window

    def do_activate(self):
        self.new_window()

    def do_open(self, files, _n, _hint):
        self.new_window().open_files(files)


def main(argv=None):
    return PlayerApp().run(argv or sys.argv)
