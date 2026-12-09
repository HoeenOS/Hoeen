#!/usr/bin/python3
"""Makes a Hoeen fork of a GNOME Shell extension (all of them GPL: their LICENSE and authors stay):

    fork-extension.py SOURCE DEST --uuid NEW_UUID --name NAME --description TEXT
                      --schema OLD_ID=NEW_ID [--schema …] [--defaults-from /old/dconf/path/]
                      [--rename OTHER_UUID=OUR_FORK …]

- copies the extension (from where it is installed, or its checkout) to DEST,
- gives it our uuid, name and description (metadata.json; "original-authors" and the original url are kept as
  "forked-from"),
- its old uuid in the code and files (its translations, logs, paths) becomes the new one,
- renames its settings schemas (ids and paths, in the schema files and in the code),
- with --rename, the extensions of others it works together with (the dock with the blur and the lamp effect …)
  are looked up as our forks of them,
- with --defaults-from, makes the settings you have now (dconf, under the old path) the schemas' defaults: a new
  install looks like your desktop does now.

Run again with --update to take over a newer original (DEST is replaced, the same renames are made; our README.md and
install.sh stay, and hoeen.patch, our changes to the code, is applied again). The original's README is kept as README.original.md; an original without a LICENSE file (its license
only in its files' headers) gets the GPL's text as LICENSE."""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys


# our files in a fork, kept by --update (hoeen.patch: our changes to its code, made again after every update)
OURS = ('README.md', 'install.sh', 'hoeen.patch')


def dconf_dump(path):
    """{relative schema path ('' or 'sub/'): {key: value text}}"""
    out = subprocess.run(['dconf', 'dump', path], capture_output=True, text=True, check=True).stdout
    sections, current = {}, None
    for line in out.splitlines():
        if line.startswith('[') and line.endswith(']'):
            name = line[1:-1]
            current = sections.setdefault('' if name == '/' else name.strip('/') + '/', {})
        elif current is not None and '=' in line:
            key, value = line.split('=', 1)
            current[key] = value
    return sections


def xml_escape(text):
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def bake_defaults(xml, values_by_path):
    """Sets <default> of the keys of every <schema path=…> to the values dumped for that path."""
    changed = 0

    def schema_block(match):
        nonlocal changed
        block = match.group(0)
        path = re.search(r'path="([^"]+)"', match.group(1))
        values = values_by_path.get(path.group(1)) if path else None
        if not values:
            return block
        for key, value in values.items():
            pattern = re.compile(r'(<key\b[^>]*\bname="%s"[^>]*>)(.*?)(</key>)' % re.escape(key), re.S)
            found = pattern.search(block)
            if not found:
                continue
            body = re.sub(r'(<default\b[^>]*>)(.*?)(</default>)', lambda d: d.group(1) + xml_escape(value) + d.group(3),
                          found.group(2), count=1, flags=re.S)
            if body != found.group(2):
                changed += 1
            block = block[:found.start(2)] + body + block[found.end(2):]
        return block

    xml = re.sub(r'<schema\b([^>]*)>.*?</schema>', schema_block, xml, flags=re.S)
    return xml, changed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('source')
    parser.add_argument('dest')
    parser.add_argument('--uuid', required=True)
    parser.add_argument('--name', required=True)
    parser.add_argument('--description', required=True)
    parser.add_argument('--schema', action='append', default=[], help='OLD_ID=NEW_ID')
    parser.add_argument('--defaults-from', help='the dconf path of the settings you have now')
    parser.add_argument('--rename', action='append', default=[], help='OTHER_UUID=OUR_FORK')
    parser.add_argument('--update', action='store_true')
    args = parser.parse_args()

    ours = {}
    if os.path.exists(args.dest):
        if not args.update:
            sys.exit(f'{args.dest} exists (--update to replace it)')
        for name in OURS:
            if os.path.exists(os.path.join(args.dest, name)):
                with open(os.path.join(args.dest, name), 'rb') as f:
                    ours[name] = (f.read(), os.stat(f.fileno()).st_mode)
        shutil.rmtree(args.dest)
    shutil.copytree(args.source, args.dest, symlinks=True,
                    ignore=shutil.ignore_patterns('gschemas.compiled', '.git', '__pycache__', 'node_modules'))
    readme = os.path.join(args.dest, 'README.md')
    if os.path.exists(readme):
        os.rename(readme, os.path.join(args.dest, 'README.original.md'))
    if not glob.glob(os.path.join(args.dest, 'LICENSE*')) and not glob.glob(os.path.join(args.dest, 'COPYING*')):
        gpl = [file for file in ('/usr/share/licenses/spdx/GPL-3.0-or-later.txt',
                                 '/usr/share/licenses/common/GPL3/license.txt') if os.path.exists(file)]
        if gpl:
            shutil.copy(gpl[0], os.path.join(args.dest, 'LICENSE'))
        else:
            print('no LICENSE in the original and no GPL text found here: add it', file=sys.stderr)

    meta_path = os.path.join(args.dest, 'metadata.json')
    with open(meta_path) as f:
        meta = json.load(f)
    old_uuid = meta['uuid']
    meta.pop('_generated', None)
    meta['forked-from'] = {'uuid': old_uuid, 'name': meta.get('name'), 'url': meta.get('url'),
                           'version': meta.get('version')}
    meta['uuid'] = args.uuid
    meta['name'] = args.name
    meta['description'] = args.description
    meta['url'] = 'https://github.com/vinceliuice/MacTahoe-gtk-theme'
    # "version" stays the original's: others check it (the dock wants Blur my Shell 70 or newer)
    if meta.get('gettext-domain') == old_uuid:
        meta['gettext-domain'] = args.uuid

    renames = [tuple(pair.split('=', 1)) for pair in args.schema]
    # ids and their paths (org.gnome.shell.extensions.x → /org/gnome/shell/extensions/x/), and the path a schema file
    # really gives when it is another (the magic lamp's is …/ncom/…)
    def as_path(schema_id):
        return '/' + schema_id.replace('.', '/') + '/'
    path_renames = [(as_path(old), as_path(new)) for old, new in renames]
    schemas = os.path.join(args.dest, 'schemas')
    for name in os.listdir(schemas) if os.path.isdir(schemas) else []:
        if name.endswith('.gschema.xml'):
            with open(os.path.join(schemas, name)) as f:
                for tag in re.findall(r'<schema\b[^>]*>', f.read()):
                    schema_id, path = (re.search(r'\b%s="([^"]*)"' % attr, tag) for attr in ('id', 'path'))
                    if not schema_id or not path:
                        continue
                    schema_id, path = schema_id.group(1), path.group(1)
                    for old, new in renames:
                        if schema_id == old and path != as_path(old):
                            path_renames.append((path, as_path(new)))
    if 'settings-schema' in meta:
        for old, new in renames:
            if meta['settings-schema'] == old:
                meta['settings-schema'] = new
    if 'schema-id' in meta:
        for old, new in renames:
            if meta['schema-id'] == old:
                meta['schema-id'] = new
    with open(meta_path, 'w') as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
        f.write('\n')

    # the schema ids and paths in every text file (longest first: sub-schemas share the main id as prefix)
    others = [tuple(pair.split('=', 1)) for pair in args.rename]
    pairs = sorted(renames + path_renames + others + [(old_uuid, args.uuid)], key=lambda p: -len(p[0]))
    for root, dirs, files in os.walk(args.dest):
        for name in files:
            file = os.path.join(root, name)
            if name.endswith('.mo') and name[:-3] == old_uuid:
                os.rename(file, os.path.join(root, args.uuid + '.mo'))
                continue
            if not name.endswith(('.js', '.xml', '.ui', '.json', '.css', '.py', '.desktop', '.sh')) or name == 'metadata.json':
                continue
            with open(file, encoding='utf-8', errors='surrogateescape') as f:
                text = f.read()
            new_text = text
            for old, new in pairs:
                new_text = new_text.replace(old, new)
            if new_text != text:
                with open(file, 'w', encoding='utf-8', errors='surrogateescape') as f:
                    f.write(new_text)
    # schema file names follow their ids
    if os.path.isdir(schemas):
        for name in os.listdir(schemas):
            for old, new in renames:
                if name.startswith(old + '.') and name.endswith('.gschema.xml'):
                    os.rename(os.path.join(schemas, name),
                              os.path.join(schemas, new + name[len(old):]))

    # ours back (after the renames: they name the original on purpose)
    for name, (content, mode) in ours.items():
        with open(os.path.join(args.dest, name), 'wb') as f:
            f.write(content)
        os.chmod(os.path.join(args.dest, name), mode)

    baked = 0
    if args.defaults_from and os.path.isdir(schemas):
        old_root = args.defaults_from
        new_root = old_root
        for old, new in path_renames:
            if old_root.startswith(old):
                new_root = new + old_root[len(old):]
        values_by_path = {new_root + rel: values for rel, values in dconf_dump(old_root).items()}
        for name in os.listdir(schemas):
            if not name.endswith('.gschema.xml'):
                continue
            file = os.path.join(schemas, name)
            with open(file) as f:
                xml = f.read()
            xml, changed = bake_defaults(xml, values_by_path)
            baked += changed
            with open(file, 'w') as f:
                f.write(xml)
    patch = os.path.join(args.dest, 'hoeen.patch')
    if os.path.exists(patch):
        # a change that no longer fits a newer original stops here: make it anew, then the patch with it
        with open(patch) as f:
            subprocess.run(['patch', '-p1', '--forward', '--no-backup-if-mismatch', '-d', args.dest], stdin=f,
                           check=True)
    if os.path.isdir(schemas):
        subprocess.run(['glib-compile-schemas', '--strict', schemas], check=True)
    print(f'{args.dest}: {old_uuid} → {args.uuid}, {len(renames)} schema(s) renamed, {len(others)} other extension(s) '
          f'as our forks, {baked} default(s) from your settings')


if __name__ == '__main__':
    main()
