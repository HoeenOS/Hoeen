// Album covers: local files as they are, covers on the web (Spotify and the like) downloaded once
// into ~/.cache/hoeen-widgets/covers, so they can be drawn with round corners.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Soup from 'gi://Soup?version=3.0';

const KEEP = 40;

Gio._promisify(Soup.Session.prototype, 'send_and_read_async');
Gio._promisify(Gio.File.prototype, 'replace_contents_bytes_async', 'replace_contents_finish');
Gio._promisify(Gio.File.prototype, 'enumerate_children_async');
Gio._promisify(Gio.File.prototype, 'delete_async');

let session = null;

function cacheDir() {
    return GLib.build_filenamev([GLib.get_user_cache_dir(), 'hoeen-widgets', 'covers']);
}

export async function loadCover(url, cancellable) {
    if (url.startsWith('file://'))
        return Gio.File.new_for_uri(url).get_path();
    if (!url.startsWith('http://') && !url.startsWith('https://'))
        return null;

    const dir = cacheDir();
    const file = Gio.File.new_for_path(GLib.build_filenamev([dir, GLib.compute_checksum_for_string(GLib.ChecksumType.SHA1, url, -1)]));
    if (file.query_exists(null))
        return file.get_path();

    session ??= new Soup.Session({user_agent: 'Widgets Hoeen (GNOME Shell extension)', timeout: 20});
    const message = Soup.Message.new('GET', url);
    const bytes = await session.send_and_read_async(message, GLib.PRIORITY_DEFAULT, cancellable);
    if (message.get_status() !== Soup.Status.OK)
        return null;

    GLib.mkdir_with_parents(dir, 0o755);
    await file.replace_contents_bytes_async(bytes, null, false, Gio.FileCreateFlags.REPLACE_DESTINATION, cancellable);
    prune(dir);
    return file.get_path();
}

// only the newest covers stay
async function prune(dir) {
    try {
        const enumerator = await Gio.File.new_for_path(dir).enumerate_children_async(
            'standard::name,time::modified', Gio.FileQueryInfoFlags.NONE, GLib.PRIORITY_LOW, null);
        const infos = [];
        for await (const info of enumerator)
            infos.push(info);
        infos.sort((a, b) => b.get_attribute_uint64('time::modified') - a.get_attribute_uint64('time::modified'));
        for (const info of infos.slice(KEEP))
            Gio.File.new_for_path(GLib.build_filenamev([dir, info.get_name()])).delete_async(GLib.PRIORITY_LOW, null).catch(() => {});
    } catch {
    }
}

export function disposeCovers() {
    session?.abort();
    session = null;
}
