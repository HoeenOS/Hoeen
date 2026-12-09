"""The game's sounds (sounds/*.ogg, made by tools/make-sounds.py): played through GSound (libcanberra, straight to
PipeWire or PulseAudio), which costs far less than GStreamer; connected only at the first sound. Without GSound, or
without a sound server, the game is quiet."""

import os

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sounds')
NAMES = ('move', 'capture', 'castle', 'check', 'promote', 'start', 'win', 'loss', 'draw', 'low-time')


class Sounds:
    def __init__(self):
        self.on = True
        self.context = None
        self.failed = False

    def _context(self):
        if self.context is None and not self.failed:
            try:
                import gi
                gi.require_version('GSound', '1.0')
                from gi.repository import GSound
                context = GSound.Context()
                context.init()
                self.context, self.GSound = context, GSound
            except Exception:      # no GSound, no sound server: quiet
                self.failed = True
        return self.context

    def play(self, name):
        if not self.on or name not in NAMES:
            return
        context = self._context()
        if context is None:
            return
        try:
            context.play_simple({self.GSound.ATTR_MEDIA_FILENAME: os.path.join(HERE, name + '.ogg'),
                                 self.GSound.ATTR_MEDIA_ROLE: 'game',
                                 self.GSound.ATTR_CANBERRA_CACHE_CONTROL: 'volatile'}, None)
        except Exception:
            pass
