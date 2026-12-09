Files Hoeen
===========

A file manager laid out as GNOME's Files (Nautilus) is, in the MacTahoe look (GTK 4 / libadwaita, like Notes and
Clock). It replaces Nautilus as the app; Nautilus stays installed (hidden), because GNOME's file chooser dialog uses
it. Its widgets carry Nautilus' style names (`.nautilus-window`, `#NautilusPathBar`, `placessidebar`,
`.nautilus-grid-view`, `#NautilusViewCell`…) and its stylesheet is Nautilus' own for those parts, so the MacTahoe
theme's rules for Nautilus style Files the same way.

- The sidebar, as Nautilus': Search Everywhere, the title and the main menu (New Window, New Tab, Show All Tabs) atop
  it; Home, Apps, Recent, Starred, Network, Trash; the bookmarks (GTK's, shared with Nautilus and the file choosers);
  the drives (those inside the computer mounted at login as Windows shows its drives: Hardware Hoeen's udev and
  polkit rules; USB drives and network places with an eject button), the Windows apps' drive. A right click: open in
  a new tab or window, remove a bookmark, empty the Trash, eject, properties. Files can be dropped onto them. The
  progress of copying and moving shows at its foot.
- Atop the folder: back and forward, the path bar (the folder and the folders it is in, from Home, a drive or the
  system disk; at its end the folder's menu ⋯: New Folder, New Document from the Templates folder, Open With, Open in
  Terminal, Reload, Add to Bookmarks, Star Folder, Copy Location, Paste, Select All, Properties), Search Current
  Folder, and the view button (a click switches icons and list; its menu: icon size, sorting, Show Hidden Files).
  A click beside the folders, Ctrl+L, or typing "/" or "~" makes the path bar a field with the location, all of it
  selected to copy or to type over: a path (~/…, or without "/" from the folder shown) or an address (smb://,
  sftp://… are connected first); Tab completes a folder's name, Enter goes there, Escape goes back.
- Dragging over the files draws the desktop's selection box (see-through with a light edge, round corners; above
  the theme's blue one) and selects what it touches.
- Icons with thumbnails (pictures, videos, PDFs: those GNOME made, else made with GNOME's thumbnailers and saved for
  every app; see-through ones on Nautilus' checkerboard) in Nautilus' five sizes (Ctrl+plus / minus, Ctrl+0), or a
  list (name, size: a folder's number of items, modified, the star; a click on a column sorts). Ctrl+1 list, Ctrl+2
  icons. The view, the icon sizes, hidden files and the sorting are Nautilus' settings (`org.gnome.nautilus.*`), and
  folders come first when GTK's "Sort Folders Before Files" is on: Files and Nautilus show folders alike. Names sort
  as Nautilus sorts them ("file 2" before "file 10").
- Nautilus' floating bar at the bottom right: what is selected (with its size, or a folder's number of items), or
  that the folder loads.
- Tabs (Ctrl+T, Ctrl+Shift+O shows all), back and forward (Alt+← / Alt+→, Backspace), up (Alt+↑), Reload (F5).
- Search (Ctrl+F, the button, or just type): below the current folder, while you type; Search Everywhere (the
  sidebar's button) below the home folder. The search field takes the path bar's place.
- Starred: Star / Unstar in the menus, the star in the list; the sidebar's Starred shows them (Files' own list,
  `~/.local/share/hoeen-files/starred`: Nautilus keeps its stars in LocalSearch's database). A renamed item keeps its
  star.
- Apps, as the Finder's Applications (`hoeenfiles/apps.py`): every app of the app grid, a double click opens it,
  the list shows each one's size. Show Contents opens an app's own folder with where its things are: its program, its
  settings, data and cache (a Flatpak's in `~/.var/app`, others' in `~/.config`, `~/.local/share`, `~/.cache`), a
  Windows program's folder on the Windows drive, a Steam game's folder and Windows files. Uninstall… as on GNOME
  Settings' Apps page. All from Hardware Hoeen's apps helper (`/usr/lib/hardware-hoeen/hoeen-apps`,
  `HOEEN_APPS_HELPER` for another). What Software or Windows Apps installs shows there by itself; downloaded files
  (installers too) stay in Downloads.
- `.appdata`, as Windows' AppData: the home folder's hidden files and folders (`.config`, `.local`, `.cache`, `.var`,
  `.ssh`, the shell's `.bashrc`…, each with a tooltip saying what it is) show in one hidden folder of the home folder
  instead of each on its own (Home / .appdata / .config / … in the path bar), and are kept from going by mistake: Files
  doesn't move them to the trash, delete, rename or move them (nor `.local`'s own folders), and says why. What is
  inside them can be changed as always. Nothing is moved on the disk: the apps find everything where they look for
  it. (The file chooser dialogs are Nautilus' and still show them each.)
- Passwords' folder of vaults, `Documents/.passwords`, is kept from going by mistake the same way (the vaults in it
  are asked about by Passwords before they go, as anywhere).
- A folder only the administrator may open (`/root`…) offers Open as Administrator: gvfs' `admin://`, which asks for
  the password.
- Network: the network's places, and the address field at its bottom to connect to a server (Ctrl+K: smb://,
  sftp://, dav://…).
- Copy, cut and paste (Ctrl+C / X / V, also with Nautilus and other apps), Move to… and Copy to…, drag and drop (a
  move on the same disk, else a copy; Ctrl copies). When names clash: Replace or Keep Both. Long operations show their
  progress in the sidebar and can be stopped.
- Share… (a file's menu, with Air Share installed): Air Share sends the chosen files to nearby phones, tablets and
  Macs.
- Archives: a double click extracts one beside it (its one item, or a folder of its name; zip, 7z, rar,
  tar.gz/.bz2/.xz/.zst, cab, single .gz/.xz/.bz2/.zst files: libarchive), asking for the password of a protected one;
  Compress makes "name.zip" or "Archive.zip" beside the items. Nothing is written outside the new folder (no absolute
  paths, "..", or writing through links an archive brings), set-id bits are dropped. Archives opened from the desktop
  or other apps extract in Files too (`hoeen-files --expand`, "Archive Utility": not in the app grid).
- Move to Trash (Delete) with Undo; in the Trash: Restore From Trash, Delete From Trash, Empty Trash. Places without
  a trash (/tmp, some network shares) offer to delete at once. `hoeen-files --empty-trash` asks to empty it (the
  dock's Trash).
- Password vaults (KeePass .kdbx files, also inside folders that go and in the Trash) don't go by mistake: before
  they go to the Trash or for good, Passwords asks twice, and for the vault's password when its setting says so
  (`hoeen-passwords --confirm-delete`, see Passwords Hoeen).
- App launchers (`.desktop` files, like the ones Add to Desktop puts on the desktop) show with the app's icon and name
  and open the app: one named like an installed app opens that app, a trusted one (`metadata::trusted` and
  executable, as GNOME's desktops mark them) runs, any other shows the command it runs and asks first.
- Properties (Ctrl+I, Alt+Enter: size of folders counted, where, dates, which app opens it), Rename (F2), New Folder
  (Ctrl+Shift+N), Open With (Ctrl+O), Quick Look (Space: Preview for pictures and PDFs, Player for music and videos),
  Open in Terminal, Copy Path (Ctrl+Alt+C), Show Hidden Files (Ctrl+H), Add to Bookmarks (Ctrl+D).
- Files answers `org.freedesktop.FileManager1` (ShowFolders, ShowItems, ShowItemProperties): "Show in Folder" in
  Firefox, GTK's "open containing folder" and others open Files with the item selected. Its D-Bus service file is in
  `/usr/share/hoeen-defaults/xdg/dbus-1/services`, which Desktop Hoeen puts before `/usr/share` in `XDG_DATA_DIRS`.

`hoeenfiles/checkerboard.png` is Nautilus' (GPL-3.0-or-later, as Files).

Install (the package `hoeen-files`; `hoeen-desktop` brings it on new systems):

    ./install.sh

Run from the checkout: `./hoeen-files [FOLDER|FILE…]`.
