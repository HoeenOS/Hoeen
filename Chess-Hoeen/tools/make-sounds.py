#!/usr/bin/env python3
"""Makes Chess Hoeen's sounds (hoeenchess/sounds/*.ogg) from nothing: a piece set down is a few decaying, not
harmonic tones of wood with a short burst of noise at the start; the chimes are marimba-like tones (a tone and its
fourth and tenth partial, the higher ones fading faster). Our own, so free like the rest of the game.

Needs ffmpeg with Vorbis to write .ogg (else it leaves .wav, which the game doesn't look for).
Run: tools/make-sounds.py"""

import math
import os
import random
import struct
import subprocess
import sys
import wave

RATE = 44100
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', 'hoeenchess', 'sounds')


def silence(seconds):
    return [0.0] * int(seconds * RATE)


def add(track, sound, at=0.0, gain=1.0):
    start = int(at * RATE)
    if len(track) < start + len(sound):
        track.extend([0.0] * (start + len(sound) - len(track)))
    for i, value in enumerate(sound):
        track[start + i] += value * gain
    return track


def knock(pitch=1.0, bright=1.0, seed=1, length=0.22):
    """a wooden piece set on a wooden board"""
    rng = random.Random(seed)
    modes = [(240, 0.55, 0.055), (930, 1.0, 0.030), (1710, 0.45 * bright, 0.017), (2870, 0.22 * bright, 0.010),
             (4300, 0.08 * bright, 0.006)]
    phases = [rng.random() * 2 * math.pi for _ in modes]
    out, low = [], 0.0
    for n in range(int(length * RATE)):
        t = n / RATE
        value = sum(a * math.exp(-t / d) * math.sin(2 * math.pi * f * pitch * t + p)
                    for (f, a, d), p in zip(modes, phases))
        low += 0.35 * (rng.uniform(-1, 1) - low)              # the burst of noise, a little dull
        value += 0.6 * bright * low * math.exp(-t / 0.0035)
        value *= 1 - math.exp(-t / 0.0004)                      # no click at the start
        out.append(value)
    return out


def tone(frequency, length=0.9, decay=0.45, partials=((1, 1.0, 1.0), (4.0, 0.28, 0.3), (10.0, 0.07, 0.12))):
    """a soft marimba-like tone"""
    out = []
    for n in range(int(length * RATE)):
        t = n / RATE
        value = sum(a * math.exp(-t / (decay * d)) * math.sin(2 * math.pi * frequency * m * t)
                    for m, a, d in partials)
        out.append(value * (1 - math.exp(-t / 0.003)))
    return out


def normal(track, peak):
    top = max(abs(v) for v in track) or 1.0
    fade = int(0.01 * RATE)
    track = [v * peak / top for v in track]
    for i in range(min(fade, len(track))):                     # the end goes to silence
        track[-1 - i] *= i / fade
    return track


def sounds():
    yield 'move', normal(knock(), 0.75)
    capture = add(knock(1.12, 1.5, seed=2), knock(0.97, 1.2, seed=3), at=0.028, gain=0.7)
    yield 'capture', normal(capture, 0.85)
    castle = add(knock(1.0, seed=4), knock(0.9, seed=5), at=0.11, gain=0.85)
    yield 'castle', normal(castle, 0.75)
    check = add(knock(1.05, 1.2, seed=6), tone(1318.5, 0.5, 0.18), at=0.015, gain=0.35)
    yield 'check', normal(check, 0.8)
    promote = add(add(knock(seed=7), tone(784.0, 0.6, 0.3), at=0.02, gain=0.3), tone(1174.7, 0.7, 0.35), at=0.11,
                  gain=0.3)
    yield 'promote', normal(promote, 0.75)
    start = add(add(silence(0.1), tone(659.3, 0.9, 0.4)), tone(987.8, 1.0, 0.45), at=0.13)
    yield 'start', normal(start, 0.5)
    win = silence(0.1)
    for i, frequency in enumerate((523.3, 659.3, 784.0, 1046.5)):
        add(win, tone(frequency, 1.3 if i == 3 else 0.8, 0.55 if i == 3 else 0.35), at=i * 0.1)
    yield 'win', normal(win, 0.5)
    loss = silence(0.1)
    for i, frequency in enumerate((493.9, 392.0, 329.6)):
        add(loss, tone(frequency, 1.2 if i == 2 else 0.8, 0.5 if i == 2 else 0.35), at=i * 0.16)
    yield 'loss', normal(loss, 0.45)
    draw = add(add(silence(0.1), tone(659.3, 0.8, 0.35)), tone(587.3, 1.0, 0.45), at=0.16)
    yield 'draw', normal(draw, 0.45)
    tick = knock(2.4, 0.6, seed=8, length=0.08)
    yield 'low-time', normal(add(list(tick), tick, at=0.13, gain=0.8), 0.55)


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, track in sounds():
        path = os.path.join(OUT, name + '.wav')
        with wave.open(path, 'wb') as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(b''.join(struct.pack('<h', int(max(-1, min(1, v)) * 32767)) for v in track))
        ogg = path[:-4] + '.ogg'
        done = subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', '-i', path, '-c:a', 'libvorbis', '-q:a', '5',
                               ogg], capture_output=True)
        if done.returncode == 0:
            os.remove(path)
            print(f'{name}: {len(track) / RATE:.2f} s, {os.path.getsize(ogg) // 1024} KB')
        else:
            print(f'{name}: no .ogg ({done.stderr.decode().strip()}); left {path}', file=sys.stderr)


if __name__ == '__main__':
    main()
