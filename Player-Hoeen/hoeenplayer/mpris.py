"""MPRIS for Player Hoeen: the media keys and GNOME Shell's media controls (in the clock menu, in the lock screen)
steer the window used last."""

import os

from gi.repository import Gio, GLib

PATH = '/org/mpris/MediaPlayer2'
ROOT = 'org.mpris.MediaPlayer2'
PLAYER = 'org.mpris.MediaPlayer2.Player'
NO_TRACK = '/org/mpris/MediaPlayer2/TrackList/NoTrack'

XML = '''<node>
  <interface name="org.mpris.MediaPlayer2">
    <method name="Raise"/>
    <method name="Quit"/>
    <property name="CanQuit" type="b" access="read"/>
    <property name="CanRaise" type="b" access="read"/>
    <property name="HasTrackList" type="b" access="read"/>
    <property name="Identity" type="s" access="read"/>
    <property name="DesktopEntry" type="s" access="read"/>
    <property name="SupportedUriSchemes" type="as" access="read"/>
    <property name="SupportedMimeTypes" type="as" access="read"/>
  </interface>
  <interface name="org.mpris.MediaPlayer2.Player">
    <method name="Next"/>
    <method name="Previous"/>
    <method name="Pause"/>
    <method name="PlayPause"/>
    <method name="Stop"/>
    <method name="Play"/>
    <method name="Seek"><arg direction="in" name="Offset" type="x"/></method>
    <method name="SetPosition">
      <arg direction="in" name="TrackId" type="o"/>
      <arg direction="in" name="Position" type="x"/>
    </method>
    <method name="OpenUri"><arg direction="in" name="Uri" type="s"/></method>
    <signal name="Seeked"><arg name="Position" type="x"/></signal>
    <property name="PlaybackStatus" type="s" access="read"/>
    <property name="Rate" type="d" access="readwrite"/>
    <property name="Metadata" type="a{sv}" access="read"/>
    <property name="Volume" type="d" access="readwrite"/>
    <property name="Position" type="x" access="read"/>
    <property name="MinimumRate" type="d" access="read"/>
    <property name="MaximumRate" type="d" access="read"/>
    <property name="CanGoNext" type="b" access="read"/>
    <property name="CanGoPrevious" type="b" access="read"/>
    <property name="CanPlay" type="b" access="read"/>
    <property name="CanPause" type="b" access="read"/>
    <property name="CanSeek" type="b" access="read"/>
    <property name="CanControl" type="b" access="read"/>
  </interface>
</node>'''

MIME_TYPES = ['audio/mpeg', 'audio/flac', 'audio/ogg', 'audio/x-vorbis+ogg', 'audio/x-opus+ogg', 'audio/mp4',
              'audio/x-wav', 'audio/aac', 'video/mp4', 'video/webm', 'video/x-matroska', 'video/quicktime',
              'video/ogg', 'video/x-msvideo', 'video/mpeg']


class Mpris:
    """one bus name for the whole application; it speaks for self.window, which the windows set when they get the
    focus or start playing"""

    def __init__(self, app, desktop_id):
        self.app = app
        self.desktop_id = desktop_id
        self.window = None
        self.bus = None
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            return
        node = Gio.DBusNodeInfo.new_for_xml(XML)
        self.ids = [self.bus.register_object(PATH, info, self._call, self._get, self._set) for info in node.interfaces]
        self.owner = Gio.bus_own_name_on_connection(self.bus, f'{ROOT}.HoeenPlayer.instance{os.getpid()}',
                                                    Gio.BusNameOwnerFlags.NONE, None, None)

    def close(self):
        if self.bus:
            Gio.bus_unown_name(self.owner)
            for registration in self.ids:
                self.bus.unregister_object(registration)
            self.bus = None

    # ---------- what the windows tell ----------

    def speak_for(self, window):
        if window is not self.window:
            self.window = window
            self.changed('PlaybackStatus', 'Metadata', 'Volume', 'Rate', 'CanGoNext', 'CanGoPrevious', 'CanPlay',
                         'CanPause', 'CanSeek')

    def changed(self, *names, window=None):
        if not self.bus or (window is not None and window is not self.window):
            return
        values = {name: self._value(name) for name in names}
        self.bus.emit_signal(None, PATH, 'org.freedesktop.DBus.Properties', 'PropertiesChanged',
                             GLib.Variant('(sa{sv}as)', (PLAYER, values, [])))

    def seeked(self, window):
        if self.bus and window is self.window:
            self.bus.emit_signal(None, PATH, PLAYER, 'Seeked', GLib.Variant('(x)', (window.position_us(),)))

    # ---------- D-Bus ----------

    def _value(self, name):
        w = self.window
        root = {
            'CanQuit': GLib.Variant('b', True),
            'CanRaise': GLib.Variant('b', True),
            'HasTrackList': GLib.Variant('b', False),
            'Identity': GLib.Variant('s', 'Player'),
            'DesktopEntry': GLib.Variant('s', self.desktop_id),
            'SupportedUriSchemes': GLib.Variant('as', ['file']),
            'SupportedMimeTypes': GLib.Variant('as', MIME_TYPES),
        }
        if name in root:
            return root[name]
        loaded = bool(w and w.playlist)
        if name == 'PlaybackStatus':
            return GLib.Variant('s', w.status() if w else 'Stopped')
        if name == 'Metadata':
            return GLib.Variant('a{sv}', w.metadata() if loaded else {'mpris:trackid': GLib.Variant('o', NO_TRACK)})
        if name == 'Volume':
            return GLib.Variant('d', w.volume.get_value() if w else 1.0)
        if name == 'Position':
            return GLib.Variant('x', w.position_us() if loaded else 0)
        if name == 'Rate':
            return GLib.Variant('d', w.rate if w else 1.0)
        if name == 'MinimumRate':
            return GLib.Variant('d', 0.5)
        if name == 'MaximumRate':
            return GLib.Variant('d', 2.0)
        if name in ('CanGoNext', 'CanGoPrevious'):
            return GLib.Variant('b', bool(loaded and len(w.playlist) > 1))
        if name == 'CanSeek':
            return GLib.Variant('b', bool(loaded and w.seekable))
        return GLib.Variant('b', name == 'CanControl' or loaded)  # CanPlay, CanPause

    def _get(self, _bus, _sender, _path, _interface, name):
        return self._value(name)

    def _set(self, _bus, _sender, _path, _interface, name, value):
        w = self.window
        if not w:
            return False
        if name == 'Volume':
            w.volume.set_value(max(0.0, min(1.0, value.get_double())))
        elif name == 'Rate':
            w.set_rate(value.get_double())
        return True

    def _call(self, _bus, _sender, _path, _interface, method, args, invocation):
        w = self.window
        if method == 'Raise' and w:
            w.present()
        elif method == 'Quit':
            self.app.quit()
        elif method == 'OpenUri':
            target = w or self.app.new_window()
            target.open_files([Gio.File.new_for_uri(args.unpack()[0])])
        elif w:
            if method == 'Next':
                w.step(1)
            elif method == 'Previous':
                w.step(-1)
            elif method == 'Pause':
                w.pause()
            elif method == 'Play':
                w.resume()
            elif method == 'PlayPause':
                w.toggle()
            elif method == 'Stop':
                w.stop()
            elif method == 'Seek':
                w.seek_us(w.position_us() + args.unpack()[0])
            elif method == 'SetPosition':
                track, position = args.unpack()
                if track == w.track_id():
                    w.seek_us(position)
        invocation.return_value(None)
