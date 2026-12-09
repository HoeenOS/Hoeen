"""What a Windows program says about itself: its name, maker and version (the version resource) and its icon (the
largest image of its first icon group), read with pefile. An .msi or a file pefile can't read gets its file name and
no icon."""

import io
import os

try:
    import pefile
except ImportError:  # without it every program is just its file name
    pefile = None

RT_ICON = 3
RT_GROUP_ICON = 14


class Program:
    def __init__(self, path):
        self.path = path
        self.name = None
        self.publisher = None
        self.version = None
        self.description = None
        self.icon_png = None   # PNG bytes
        self.is_msi = path.lower().endswith('.msi')
        if pefile and not self.is_msi:
            try:
                self._read()
            except Exception:  # a damaged or unusual file: still installable, just without the details
                pass
        if not self.name:
            self.name = os.path.splitext(os.path.basename(path))[0]

    def _read(self):
        pe = pefile.PE(self.path, fast_load=True)
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
        strings = {}
        for info in getattr(pe, 'FileInfo', None) or []:
            for entry in info:
                for table in getattr(entry, 'StringTable', []):
                    for key, value in table.entries.items():
                        text = value.decode('utf-8', 'replace').strip()
                        if text:
                            strings.setdefault(key.decode('utf-8', 'replace'), text)
        # installers often name the product in ProductName and themselves ("Setup") in FileDescription
        self.name = strings.get('ProductName') or strings.get('FileDescription')
        self.description = strings.get('FileDescription')
        self.publisher = strings.get('CompanyName')
        self.version = strings.get('ProductVersion') or strings.get('FileVersion')
        self.icon_png = self._icon(pe)
        pe.close()

    @staticmethod
    def _icon(pe):
        groups = icons = None
        resources = getattr(pe, 'DIRECTORY_ENTRY_RESOURCE', None)
        for entry in resources.entries if resources else []:
            if entry.id == RT_GROUP_ICON:
                groups = entry
            elif entry.id == RT_ICON:
                icons = entry
        if groups is None or icons is None:
            return None
        leaf = groups.directory.entries[0].directory.entries[0]
        group = pe.get_data(leaf.data.struct.OffsetToData, leaf.data.struct.Size)
        best = None
        for i in range(int.from_bytes(group[4:6], 'little')):
            entry = group[6 + i * 14:6 + (i + 1) * 14]
            width = entry[0] or 256
            bits = int.from_bytes(entry[6:8], 'little')
            if best is None or (width, bits) > best[0]:
                best = ((width, bits), entry, int.from_bytes(entry[12:14], 'little'))
        if best is None:
            return None
        for icon in icons.directory.entries:
            if icon.id != best[2]:
                continue
            leaf = icon.directory.entries[0]
            image = pe.get_data(leaf.data.struct.OffsetToData, leaf.data.struct.Size)
            if image.startswith(b'\x89PNG'):
                return image
            # a bitmap: one icon file of it (the group entry is an icon file entry with the image's id in place of
            # its offset), turned into PNG
            ico = b'\0\0\1\0\1\0' + best[1][:12] + (22).to_bytes(4, 'little') + image
            try:
                from PIL import Image
                out = io.BytesIO()
                Image.open(io.BytesIO(ico)).save(out, 'PNG')
                return out.getvalue()
            except Exception:
                return None
        return None
