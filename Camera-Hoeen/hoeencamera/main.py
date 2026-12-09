"""Camera Hoeen: photos and videos like macOS's Photo Booth, in the MacTahoe look.

The camera's picture, mirrored like a mirror; below it Photo or Video, the red shutter and the effects (Mono, Sepia,
Vivid, Thermal, X-Ray, Cross Process); below that a strip of the newest photos and videos (a click opens them). Photos
go to ~/Pictures/Camera, videos (WebM: VP8 and Opus, with the default microphone) to ~/Videos/Camera. What is saved
looks like the picture shown: mirrored and with the effect. A timer (3 or 10 seconds) counts down before a photo.

GStreamer: the camera (from the device monitor: PipeWire, else V4L2) → jpegdec if it sends MJPEG → the effect → a tee
to gtk4paintablesink (the picture) and to an appsink, from which a second pipeline records while recording. Photos are
the picture's current frame.

HOEEN_CAMERA_TEST=1 shows a test picture and records silence instead of opening a real camera and microphone."""

import os
import sys
import time

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('Gst', '1.0')
gi.require_version('GdkPixbuf', '2.0')
gi.require_version('Graphene', '1.0')
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gst, Graphene, Gtk  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Camera'
HERE = os.path.dirname(os.path.abspath(__file__))
TEST = os.environ.get('HOEEN_CAMERA_TEST') == '1'
STRIP = 24  # how many of the newest photos and videos the strip shows

# name, videobalance settings, coloreffects preset
EFFECTS = [
    ('Normal', {}, 'none'),
    ('Mono', {'saturation': 0.0, 'contrast': 1.1}, 'none'),
    ('Sepia', {}, 'sepia'),
    ('Vivid', {'saturation': 1.7, 'contrast': 1.12}, 'none'),
    ('Thermal', {}, 'heat'),
    ('X-Ray', {}, 'xray'),
    ('Cross Process', {}, 'xpro'),
]
BALANCE = {'saturation': 1.0, 'contrast': 1.0, 'brightness': 0.0, 'hue': 0.0}

Gst.init(None)


def folder(kind):
    base = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES if kind == 'photo'
                                     else GLib.UserDirectory.DIRECTORY_VIDEOS)
    path = os.path.join(base or os.path.join(GLib.get_home_dir(), 'Pictures' if kind == 'photo' else 'Videos'),
                        'Camera')
    os.makedirs(path, exist_ok=True)
    return path


def new_name(kind):
    stamp = time.strftime('%Y-%m-%d %H.%M.%S')
    extension = 'jpg' if kind == 'photo' else 'webm'
    path = os.path.join(folder(kind), f'{kind.title()} {stamp}.{extension}')
    count = 2
    while os.path.exists(path):
        path = os.path.join(folder(kind), f'{kind.title()} {stamp} {count}.{extension}')
        count += 1
    return path


def clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f'{minutes}:{seconds:02}'


class Device:
    """a camera: its name and how to make its GStreamer source"""

    def __init__(self, name, make, gst_device=None):
        self.name = name
        self.make = make
        self.gst_device = gst_device

    def sends_jpeg(self):
        """cameras that can send MJPEG do so in full size and speed (raw 1080p is often 5 frames a second)"""
        caps = self.gst_device.get_caps() if self.gst_device else None
        return bool(caps) and any(caps.get_structure(i).get_name() == 'image/jpeg' for i in range(caps.get_size()))


def test_device():
    return Device('Test Camera', lambda: Gst.parse_bin_from_description(
        'videotestsrc is-live=true pattern=smpte ! video/x-raw,width=1280,height=720,framerate=30/1 ! '
        'timeoverlay font-desc="Sans 28" valignment=bottom halignment=right', True))


class CameraWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Camera', default_width=880, default_height=700)
        self.devices = []
        self.device = None
        self.pipeline = None
        self.recorder = None
        self.record_started = 0
        self.record_path = None
        self.record_thumb = None
        self.record_caps = None
        self.tick_id = 0
        self.countdown_id = 0
        self.effect = 'Normal'
        self.thumbs = {}  # path → texture, for videos taken here

        # the picture
        self.view = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, hexpand=True, vexpand=True,
                                css_classes=['camera-view', 'camera-mirrored'])
        self.count_label = Gtk.Label(css_classes=['camera-countdown'], visible=False, halign=Gtk.Align.CENTER,
                                     valign=Gtk.Align.CENTER)
        self.flash = Gtk.Box(css_classes=['camera-flash'], can_target=False)
        self.badge = Gtk.Label(css_classes=['camera-badge', 'numeric'], visible=False, halign=Gtk.Align.CENTER,
                               valign=Gtk.Align.START, margin_top=14)
        stage = Gtk.Overlay(child=self.view, css_classes=['camera-stage'], overflow=Gtk.Overflow.HIDDEN)
        for widget in (self.flash, self.count_label, self.badge):
            stage.add_overlay(widget)
        self.none = Adw.StatusPage(icon_name='camera-disabled-symbolic', title='No Camera Found',
                                   description='Connect a camera; it appears here on its own')
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self.none, 'none')
        self.stack.add_named(stage, 'camera')

        # the controls
        self.photo_mode = Gtk.ToggleButton(icon_name='camera-photo-symbolic', tooltip_text='Photo', active=True)
        self.video_mode = Gtk.ToggleButton(icon_name='camera-video-symbolic', tooltip_text='Video',
                                           group=self.photo_mode)
        self.photo_mode.connect('toggled', lambda *_: self._mode_changed())
        modes = Gtk.Box(css_classes=['linked', 'camera-modes'], valign=Gtk.Align.CENTER)
        modes.append(self.photo_mode)
        modes.append(self.video_mode)
        self.shutter = Gtk.Button(css_classes=['camera-shutter'], tooltip_text='Take Photo (Space)',
                                  valign=Gtk.Align.CENTER, focus_on_click=False)
        self.shutter.set_child(Gtk.Box(css_classes=['camera-shutter-inner'], halign=Gtk.Align.CENTER,
                                       valign=Gtk.Align.CENTER))
        self.shutter.connect('clicked', lambda *_: self.shoot())
        effects = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4, min_children_per_line=2,
                              column_spacing=6, row_spacing=6, margin_top=6, margin_bottom=6, margin_start=6,
                              margin_end=6)
        self.effect_toggles = {}
        first = None
        for name, _balance, _preset in EFFECTS:
            toggle = Gtk.ToggleButton(label=name, group=first, active=first is None, css_classes=['camera-effect'])
            toggle.connect('toggled', lambda t, n=name: t.get_active() and self.set_effect(n))
            first = first or toggle
            self.effect_toggles[name] = toggle
            effects.append(toggle)
        self.effects_button = Gtk.MenuButton(label='Effects', valign=Gtk.Align.CENTER,
                                             popover=Gtk.Popover(child=effects), css_classes=['camera-effects'])
        controls = Gtk.CenterBox(css_classes=['camera-controls'], start_widget=modes, center_widget=self.shutter,
                                 end_widget=self.effects_button)

        # the strip of the newest photos and videos
        self.strip = Gtk.Box(spacing=6, css_classes=['camera-strip'])
        self.strip_scroll = Gtk.ScrolledWindow(child=self.strip, vscrollbar_policy=Gtk.PolicyType.NEVER,
                                               hscrollbar_policy=Gtk.PolicyType.AUTOMATIC, min_content_height=72)

        header = Adw.HeaderBar()
        self.cameras = Gtk.DropDown(visible=False, tooltip_text='Camera')
        self.cameras.connect('notify::selected', lambda *_: self._camera_chosen())
        header.pack_start(self.cameras)
        menu = Gio.Menu()
        timer = Gio.Menu()
        for seconds, label in (('0', 'No Timer'), ('3', '3 Seconds'), ('10', '10 Seconds')):
            timer.append(label, f'win.timer::{seconds}')
        menu.append_section('Timer', timer)
        view_section = Gio.Menu()
        view_section.append('Mirror', 'win.mirror')
        menu.append_section(None, view_section)
        folders = Gio.Menu()
        folders.append('Open Photos Folder', 'win.open-folder::photo')
        folders.append('Open Videos Folder', 'win.open-folder::video')
        menu.append_section(None, folders)
        header.pack_end(Gtk.MenuButton(icon_name='open-menu-symbolic', menu_model=menu, tooltip_text='Menu'))

        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(self.stack)
        view.add_bottom_bar(controls)
        view.add_bottom_bar(self.strip_scroll)
        self.toasts = Adw.ToastOverlay(child=view)
        self.set_content(self.toasts)
        self.add_css_class('camera-window')

        timer_action = Gio.SimpleAction.new_stateful('timer', GLib.VariantType('s'), GLib.Variant('s', '0'))
        timer_action.connect('change-state', lambda action, value: action.set_state(value))
        self.add_action(timer_action)
        mirror = Gio.SimpleAction.new_stateful('mirror', None, GLib.Variant('b', True))
        mirror.connect('change-state', self._mirror_changed)
        self.add_action(mirror)
        open_folder = Gio.SimpleAction.new('open-folder', GLib.VariantType('s'))
        open_folder.connect('activate', lambda _a, kind: Gtk.FileLauncher.new(
            Gio.File.new_for_path(folder(kind.get_string()))).launch(self, None, None))
        self.add_action(open_folder)
        for name, callback in (('item-open', self._item_open), ('item-show', self._item_show),
                               ('item-trash', self._item_trash)):
            action = Gio.SimpleAction.new(name, GLib.VariantType('s'))
            action.connect('activate', lambda _a, path, c=callback: c(Gio.File.new_for_path(path.get_string())))
            self.add_action(action)
        shoot = Gio.SimpleAction.new('shoot', None)
        shoot.connect('activate', lambda *_: self.shoot())
        self.add_action(shoot)
        mode = Gio.SimpleAction.new('mode', GLib.VariantType('s'))  # 'photo' or 'video'
        mode.connect('activate', lambda _a, value: (self.video_mode if value.get_string() == 'video'
                                                    else self.photo_mode).set_active(True))
        self.add_action(mode)
        effect = Gio.SimpleAction.new('effect', GLib.VariantType('s'))
        effect.connect('activate', lambda _a, value: value.get_string() in self.effect_toggles
                       and self.effect_toggles[value.get_string()].set_active(True))
        self.add_action(effect)

        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        for trigger, callback in (('space', self.shoot), ('Return', self.shoot), ('<Control>w', self.close),
                                  ('<Control>1', lambda: self.photo_mode.set_active(True)),
                                  ('<Control>2', lambda: self.video_mode.set_active(True))):
            keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                           action=Gtk.CallbackAction.new(lambda *_a, c=callback: c() or True)))
        self.add_controller(keys)
        self.connect('close-request', self._closed)

        self._fill_strip()
        self._watch_devices()

    # ---------- cameras ----------

    def _watch_devices(self):
        if TEST:
            self.monitor = None
            self._set_devices([test_device()])
            return
        self.monitor = Gst.DeviceMonitor()
        self.monitor.add_filter('Video/Source', None)
        self.monitor.get_bus().add_watch(GLib.PRIORITY_DEFAULT, self._device_message)
        self.monitor.start()
        self._read_devices()

    def _read_devices(self):
        found, seen = [], set()
        for gst_device in self.monitor.get_devices():
            name = gst_device.get_display_name()
            if name in seen:  # PipeWire and V4L2 may both offer the same camera
                continue
            seen.add(name)
            found.append(Device(name, lambda d=gst_device: d.create_element(None), gst_device))
        self._set_devices(found)

    def _device_message(self, _bus, message):
        if message.type in (Gst.MessageType.DEVICE_ADDED, Gst.MessageType.DEVICE_REMOVED):
            GLib.idle_add(self._read_devices)
        return True

    def _set_devices(self, devices):
        current = self.device.name if self.device else None
        self.devices = devices
        names = [d.name for d in devices]
        self.cameras.set_model(Gtk.StringList.new(names))
        self.cameras.set_visible(len(devices) > 1)
        if not devices:
            self._stop_pipeline()
            self.device = None
            self.stack.set_visible_child_name('none')
            self._update_controls()
            return
        index = names.index(current) if current in names else 0
        self.cameras.set_selected(index)
        if self.devices[index].name != current or not self.pipeline:
            self._start(self.devices[index])

    def _camera_chosen(self):
        index = self.cameras.get_selected()
        if 0 <= index < len(self.devices) and self.devices[index] is not self.device:
            self._start(self.devices[index])

    def _start(self, device):
        if self.recorder:
            self.stop_recording()
        self._stop_pipeline()
        self.device = device
        sink = Gst.ElementFactory.make('gtk4paintablesink')
        paintable = sink.props.paintable
        if paintable.props.gl_context:
            gl = Gst.ElementFactory.make('glsinkbin')
            gl.props.sink = sink
            sink = gl
        self.view.set_paintable(paintable)
        try:
            source = device.make()
            decode = 'image/jpeg ! jpegdec' if device.sends_jpeg() else 'video/x-raw'
            pipeline = Gst.parse_launch(
                f'capsfilter name=decode caps={decode} ! videoconvert ! videobalance name=balance ! '
                'coloreffects name=effect ! '
                'videoconvert ! tee name=split '
                'split. ! queue leaky=downstream max-size-buffers=2 name=viewq '
                'split. ! queue leaky=downstream max-size-buffers=4 ! '
                'appsink name=frames emit-signals=false drop=true max-buffers=4 sync=false')
        except GLib.Error as error:
            self._failed(error.message)
            return
        pipeline.add(source)
        pipeline.add(sink)
        source.link(pipeline.get_by_name('decode'))
        pipeline.get_by_name('viewq').link(sink)
        pipeline.get_by_name('frames').connect('new-sample', self._frame)
        bus = pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect('message::error', lambda _b, m: self._failed(m.parse_error()[0].message))
        self.pipeline = pipeline
        self._apply_effect()
        if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            self._failed(f'{device.name} could not be started')
            return
        self.stack.set_visible_child_name('camera')
        self._update_controls()

    def _stop_pipeline(self):
        if self.pipeline:
            self.pipeline.get_bus().remove_signal_watch()
            self.pipeline.set_state(Gst.State.NULL)
            self.pipeline = None

    def _failed(self, message):
        self._stop_pipeline()
        self.none.set_title('The Camera Cannot Be Used')
        self.none.set_description(GLib.markup_escape_text(message))
        self.stack.set_visible_child_name('none')
        self._update_controls()

    # ---------- effects and mirror ----------

    def set_effect(self, name):
        self.effect = name
        self.effects_button.set_label('Effects' if name == 'Normal' else name)
        self._apply_effect()

    def _apply_effect(self):
        if not self.pipeline:
            return
        _name, balance, preset = next(e for e in EFFECTS if e[0] == self.effect)
        element = self.pipeline.get_by_name('balance')
        for key, default in BALANCE.items():
            element.set_property(key, balance.get(key, default))
        self.pipeline.get_by_name('effect').set_property('preset', preset)

    def mirrored(self):
        return self.lookup_action('mirror').get_state().get_boolean()

    def _mirror_changed(self, action, value):
        action.set_state(value)
        if value.get_boolean():
            self.view.add_css_class('camera-mirrored')
        else:
            self.view.remove_css_class('camera-mirrored')

    # ---------- photos ----------

    def _mode_changed(self):
        photo = self.photo_mode.get_active()
        self.shutter.set_tooltip_text('Take Photo (Space)' if photo else 'Record Video (Space)')
        self._update_controls()

    def _update_controls(self):
        ready = self.pipeline is not None
        recording = self.recorder is not None
        self.shutter.set_sensitive(ready)
        self.effects_button.set_sensitive(ready and not recording)
        self.photo_mode.set_sensitive(not recording)
        self.video_mode.set_sensitive(not recording)
        for css, on in (('video', self.video_mode.get_active()), ('recording', recording)):
            if on:
                self.shutter.add_css_class(css)
            else:
                self.shutter.remove_css_class(css)

    def shoot(self):
        if not self.pipeline or self.countdown_id:
            return
        if self.video_mode.get_active():
            if self.recorder:
                self.stop_recording()
            else:
                self.start_recording()
            return
        seconds = int(self.lookup_action('timer').get_state().get_string())
        if seconds:
            self._count(seconds)
        else:
            self.take_photo()

    def _count(self, left):
        """the countdown: big numbers over the picture, a second each"""
        if left == 0:
            self.countdown_id = 0
            self.count_label.set_visible(False)
            self.take_photo()
            return GLib.SOURCE_REMOVE
        self.count_label.set_label(str(left))
        self.count_label.set_visible(True)
        self.count_label.remove_css_class('tick')
        GLib.idle_add(lambda: self.count_label.add_css_class('tick'))
        self.countdown_id = GLib.timeout_add(1000, self._count, left - 1)
        return GLib.SOURCE_REMOVE

    def current_frame(self):
        """the frame shown now as a texture, mirrored if the picture is"""
        paintable = self.view.get_paintable()
        width, height = paintable.get_intrinsic_width(), paintable.get_intrinsic_height()
        if width <= 0 or height <= 0:
            return None
        snapshot = Gtk.Snapshot()
        if self.mirrored():
            snapshot.translate(Graphene.Point().init(width, 0))
            snapshot.scale(-1, 1)
        paintable.snapshot(snapshot, width, height)
        node = snapshot.to_node()
        if node is None:
            return None
        return self.get_native().get_renderer().render_texture(node, Graphene.Rect().init(0, 0, width, height))

    def take_photo(self):
        texture = self.current_frame()
        if texture is None:
            self.toasts.add_toast(Adw.Toast(title='No picture yet', timeout=2))
            return
        downloader = Gdk.TextureDownloader.new(texture)
        downloader.set_format(Gdk.MemoryFormat.R8G8B8)
        data, stride = downloader.download_bytes()
        pixbuf = GdkPixbuf.Pixbuf.new_from_bytes(data, GdkPixbuf.Colorspace.RGB, False, 8, texture.get_width(),
                                                 texture.get_height(), stride)
        path = new_name('photo')
        try:
            pixbuf.savev(path, 'jpeg', ['quality'], ['92'])
        except GLib.Error as error:
            self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(error.message), timeout=5))
            return
        self._flash()
        self._add_to_strip(path, texture)

    def _flash(self):
        self.flash.add_css_class('on')
        GLib.timeout_add(90, lambda: self.flash.remove_css_class('on') or GLib.SOURCE_REMOVE)

    # ---------- videos ----------

    def start_recording(self):
        audio = ('audiotestsrc is-live=true wave=silence' if TEST else 'autoaudiosrc')
        path = new_name('video')
        flip = 'videoflip video-direction=horiz ! ' if self.mirrored() else ''
        try:
            recorder = Gst.parse_launch(
                'appsrc name=video is-live=true do-timestamp=true format=time ! queue ! videoconvert ! '
                f'{flip}videoconvert ! vp8enc deadline=1 cpu-used=8 threads=4 target-bitrate=6000000 '
                'keyframe-max-dist=60 ! queue ! webmmux name=mux ! filesink name=file '
                f'{audio} ! queue ! audioconvert ! audioresample ! opusenc ! queue ! mux.')
        except GLib.Error as error:
            self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(error.message), timeout=5))
            return
        recorder.get_by_name('file').set_property('location', path)
        self.record_caps = None
        self.record_path = path
        self.record_thumb = self.current_frame()
        bus = recorder.get_bus()
        bus.add_signal_watch()
        bus.connect('message::eos', lambda *_: self._recorded())
        bus.connect('message::error', self._record_failed)
        if recorder.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            self.toasts.add_toast(Adw.Toast(title='Recording could not be started', timeout=5))
            return
        self.recorder = recorder
        self.record_started = time.monotonic()
        self.pipeline.get_by_name('frames').set_property('emit-signals', True)
        self.badge.set_label('● 0:00')
        self.badge.set_visible(True)
        self.tick_id = GLib.timeout_add(500, self._tick)
        self._update_controls()

    def _frame(self, appsink):
        """streaming thread: a frame of the camera; while recording it goes to the recorder"""
        sample = appsink.emit('pull-sample')
        recorder = self.recorder
        if sample is None or recorder is None:
            return Gst.FlowReturn.OK
        source = recorder.get_by_name('video')
        if self.record_caps is None:
            self.record_caps = sample.get_caps()
            source.set_property('caps', self.record_caps)
        # the same memory without the camera pipeline's times: the recorder stamps its own (a plain copy() stays
        # unwritable from Python)
        frame = sample.get_buffer()
        flags = Gst.BufferCopyFlags
        source.emit('push-buffer', frame.copy_region(flags.FLAGS | flags.META | flags.MEMORY, 0, frame.get_size()))
        return Gst.FlowReturn.OK

    def _tick(self):
        self.badge.set_label('● ' + clock(time.monotonic() - self.record_started))
        return GLib.SOURCE_CONTINUE

    def stop_recording(self):
        if not self.recorder:
            return
        if self.pipeline:
            self.pipeline.get_by_name('frames').set_property('emit-signals', False)
        if self.tick_id:
            GLib.source_remove(self.tick_id)
            self.tick_id = 0
        self.badge.set_label('Saving…')
        self.shutter.set_sensitive(False)
        self.recorder.send_event(Gst.Event.new_eos())

    def _recorded(self):
        recorder, self.recorder = self.recorder, None
        if recorder:
            recorder.get_bus().remove_signal_watch()
            recorder.set_state(Gst.State.NULL)
        self.badge.set_visible(False)
        if self.record_path and os.path.exists(self.record_path):
            self._add_to_strip(self.record_path, self.record_thumb)
        self.record_path = self.record_thumb = None
        self._update_controls()

    def _record_failed(self, _bus, message):
        error = message.parse_error()[0]
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(error.message), timeout=6))
        self._recorded()

    # ---------- the strip ----------

    def _fill_strip(self):
        items = []
        for kind in ('photo', 'video'):
            try:
                with os.scandir(folder(kind)) as entries:
                    items += [(entry.stat().st_mtime, entry.path) for entry in entries
                              if entry.is_file() and entry.name.lower().endswith(('.jpg', '.jpeg', '.png', '.webm',
                                                                                   '.mp4', '.mkv'))]
            except OSError:
                pass
        for _mtime, path in sorted(items)[-STRIP:]:
            self._add_to_strip(path, None)
        self.strip_scroll.set_visible(bool(items))

    def _add_to_strip(self, path, texture):
        if texture is None:
            texture = self._thumbnail(path)
        if texture is not None and path.lower().endswith(('.webm', '.mp4', '.mkv')):
            self.thumbs[path] = texture
        picture = Gtk.Picture(paintable=texture, content_fit=Gtk.ContentFit.COVER, can_shrink=True,
                              width_request=86, height_request=58)
        holder = Gtk.Overlay(child=picture if texture else Gtk.Image(icon_name='video-x-generic-symbolic',
                                                                       pixel_size=28, width_request=86,
                                                                       height_request=58),
                             overflow=Gtk.Overflow.HIDDEN, css_classes=['camera-thumb'])
        if path.lower().endswith(('.webm', '.mp4', '.mkv')):
            holder.add_overlay(Gtk.Image(icon_name='media-playback-start-symbolic', halign=Gtk.Align.END,
                                         valign=Gtk.Align.END, margin_end=4, margin_bottom=4,
                                         css_classes=['camera-thumb-video']))
        button = Gtk.Button(child=holder, css_classes=['flat', 'camera-thumb-button'],
                            tooltip_text=os.path.basename(path))
        button.path = path
        button.connect('clicked', lambda *_: self._item_open(Gio.File.new_for_path(path)))
        target = GLib.Variant('s', path)
        menu = Gio.Menu()
        for label, action in (('Open', 'win.item-open'), ('Show in Files', 'win.item-show'),
                              ('Move to Trash', 'win.item-trash')):
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value(action, target)
            menu.append_item(item)
        popover = Gtk.PopoverMenu(menu_model=menu, has_arrow=True)
        popover.set_parent(button)
        right = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        right.connect('pressed', lambda *_: popover.popup())
        button.add_controller(right)
        self.strip.prepend(button)
        self.strip_scroll.set_visible(True)
        self.strip_scroll.get_hadjustment().set_value(0)

    def _thumbnail(self, path):
        if path.lower().endswith(('.jpg', '.jpeg', '.png')):
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 172, 116, True)
                return Gdk.Texture.new_for_pixbuf(pixbuf)
            except GLib.Error:
                return None
        # a video: the thumbnail GNOME made, if there is one
        uri = Gio.File.new_for_path(path).get_uri()
        name = GLib.compute_checksum_for_string(GLib.ChecksumType.MD5, uri, -1) + '.png'
        for size in ('normal', 'large', 'x-large'):
            thumb = os.path.join(GLib.get_user_cache_dir(), 'thumbnails', size, name)
            if os.path.exists(thumb):
                try:
                    return Gdk.Texture.new_from_filename(thumb)
                except GLib.Error:
                    pass
        return None

    def _item_open(self, file):
        Gtk.FileLauncher.new(file).launch(self, None, None)

    def _item_show(self, file):
        Gtk.FileLauncher.new(file).open_containing_folder(self, None, None)

    def _item_trash(self, file):
        try:
            file.trash(None)
        except GLib.Error as error:
            self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(error.message), timeout=5))
            return
        child = self.strip.get_first_child()
        while child:
            following = child.get_next_sibling()
            if getattr(child, 'path', None) == file.get_path():
                self.strip.remove(child)
            child = following
        self.thumbs.pop(file.get_path(), None)
        self.strip_scroll.set_visible(self.strip.get_first_child() is not None)
        self.toasts.add_toast(Adw.Toast(title='Moved to the Trash', timeout=3))

    def _closed(self, *_args):
        if self.countdown_id:
            GLib.source_remove(self.countdown_id)
            self.countdown_id = 0
        if self.recorder:  # finish the video before the window goes
            self.stop_recording()
            bus = self.recorder.get_bus()
            bus.timed_pop_filtered(5 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
            self._recorded()
        self._stop_pipeline()
        if self.monitor:
            self.monitor.stop()
        return False


class CameraApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_activate(self):
        window = self.get_active_window() or CameraWindow(self)
        window.present()


def main(argv=None):
    return CameraApp().run(argv or sys.argv)
