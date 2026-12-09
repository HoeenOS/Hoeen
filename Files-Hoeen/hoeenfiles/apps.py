"""Apps in Files, as the Finder's Applications: every app of the app grid (a double click opens it), and an app's own
folder (Show Contents) with where its things are: its program, its settings, data and cache, a Windows program's or
Steam game's Windows files. Those places, the apps' sizes and Uninstall come from Hardware Hoeen's apps helper
(hoeen-apps, which GNOME Settings' Apps page uses too). An app installed from Software or Windows Apps shows here by
itself; downloaded files stay in Downloads."""

import json
import os
from urllib.parse import quote, unquote

from gi.repository import Gio, GLib

APPS_URI = 'apps:///'
HELPER = os.environ.get('HOEEN_APPS_HELPER', '/usr/lib/hardware-hoeen/hoeen-apps')
# the names of an app's places in its folder, in this order
PLACES = [('program', 'Program', 'application-x-executable-symbolic'), ('settings', 'Settings', 'emblem-system-symbolic'),
          ('data', 'Data', 'folder-documents-symbolic'), ('cache', 'Cache', 'folder-symbolic'),
          ('windows', 'Windows Files', 'drive-harddisk-symbolic'), ('home', 'In the Home Folder', 'user-home-symbolic')]


def app_file(app_id):
    return Gio.File.new_for_uri(APPS_URI + quote(app_id))


def app_of(file):
    """the app id of an app's folder (apps:///ID), else None"""
    uri = file.get_uri() if file else ''
    return unquote(uri[len(APPS_URI):]) if uri.startswith(APPS_URI) and len(uri) > len(APPS_URI) else None


def find(app_id):
    try:
        return Gio.DesktopAppInfo.new(app_id)
    except TypeError:
        return None


def name_of(app_id):
    app = find(app_id)
    return app.get_name() if app else app_id.removesuffix('.desktop')


def app_infos(sizes):
    """the apps of the app grid as items of a folder (sizes: {id: bytes} from the helper, may be empty)"""
    infos = []
    for app in Gio.AppInfo.get_all():
        if not app.should_show() or not app.get_id():
            continue
        info = Gio.FileInfo()
        info.set_name(app.get_id())
        info.set_display_name(app.get_name())
        info.set_file_type(Gio.FileType.REGULAR)
        info.set_is_hidden(False)
        info.set_attribute_boolean('standard::is-backup', False)
        info.set_is_symlink(False)
        info.set_content_type('application/x-desktop')
        info.set_icon(app.get_icon() or Gio.ThemedIcon.new('application-x-executable'))
        info.set_size(max(0, sizes.get(app.get_id(), 0)))
        info.set_attribute_string('hoeen::app', app.get_id())
        info.set_attribute_boolean('hoeen::sized', app.get_id() in sizes and sizes[app.get_id()] >= 0)
        info.set_attribute_boolean('access::can-rename', False)
        info.set_attribute_boolean('access::can-trash', False)
        info.set_attribute_object('standard::file', app_file(app.get_id()))
        infos.append(info)
    return infos


def place_infos(places, attributes):
    """an app's places as the items of its folder: the real folders, under what they are for the app"""
    infos = []
    for key, label, _icon in PLACES:
        path = places.get(key)
        if not path:
            continue
        file = Gio.File.new_for_path(path)
        try:
            info = file.query_info(attributes, Gio.FileQueryInfoFlags.NONE, None)
        except GLib.Error:
            continue
        info.set_display_name(label)
        info.set_attribute_object('standard::file', file)
        infos.append(info)
    return infos


def _helper(args, done, flags=Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE):
    """the helper's output and its errors, done(ok, out, errors); done(False, '', why) when it isn't there"""
    try:
        process = Gio.Subprocess.new([HELPER, *args], flags)
    except GLib.Error as error:
        done(False, '', error.message)
        return

    def finished(process, result):
        try:
            _ok, out, errors = process.communicate_utf8_finish(result)
        except GLib.Error as error:
            done(False, '', error.message)
            return
        done(process.get_successful(), out or '', (errors or '').strip())
    process.communicate_utf8_async(None, None, finished)


def places_async(app_id, callback):
    """callback({key: path}, removable, asks, kind) of an app; ({}, False, False, '') without the helper"""
    def done(ok, out, _errors):
        try:
            described = json.loads(out) if ok else {}
        except ValueError:
            described = {}
        callback(described.get('places', {}), described.get('removable', False), described.get('asks', False),
                 described.get('kind', ''))
    _helper(['places', app_id], done)


def sizes_async(callback):
    """callback({id: bytes}) of all apps (the helper measures them: a moment)"""
    def done(ok, out, _errors):
        try:
            apps = json.loads(out) if ok else []
        except ValueError:
            apps = []
        callback({app['id']: app.get('size', -1) for app in apps if 'id' in app})
    _helper(['list'], done)


def uninstall_async(app_id, callback):
    """callback(ok, why)"""
    _helper(['uninstall', app_id], lambda ok, _out, errors: callback(ok, errors),
            Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_PIPE)
