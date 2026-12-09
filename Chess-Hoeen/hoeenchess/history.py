"""The games played before: one small JSON file each in ~/.local/share/hoeen-chess/games (the moves, who played,
how it ended, the analysis when there is one), to look at again, analyse again, or delete."""

import json
import os
import random

from gi.repository import GLib

FOLDER = os.path.join(GLib.get_user_data_dir(), 'hoeen-chess', 'games')


def new_id():
    return GLib.DateTime.new_now_local().format('%Y%m%d-%H%M%S') + f'-{random.getrandbits(16):04x}'


def _path(ident):
    return os.path.join(FOLDER, os.path.basename(ident) + '.json')


def save(record):
    os.makedirs(FOLDER, exist_ok=True)
    path = _path(record['id'])
    with open(path + '.new', 'w') as f:
        json.dump(record, f)
    os.replace(path + '.new', path)


def load_all():
    """the games kept, the newest first"""
    records = []
    try:
        names = os.listdir(FOLDER)
    except OSError:
        return records
    for name in names:
        if not name.endswith('.json'):
            continue
        try:
            with open(os.path.join(FOLDER, name)) as f:
                record = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and isinstance(record.get('moves'), list) and record.get('id'):
            records.append(record)
    records.sort(key=lambda r: r.get('date', ''), reverse=True)
    return records


def delete(ident):
    """removes the game; gives back what it was (to put it back)"""
    path = _path(ident)
    try:
        with open(path) as f:
            record = json.load(f)
    except (OSError, ValueError):
        record = None
    try:
        os.remove(path)
    except OSError:
        pass
    return record


def delete_all():
    for record in load_all():
        try:
            os.remove(_path(record['id']))
        except OSError:
            pass


def count():
    try:
        return sum(1 for name in os.listdir(FOLDER) if name.endswith('.json'))
    except OSError:
        return 0
