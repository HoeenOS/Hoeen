Disk Utility Hoeen
==================

Drives and volumes like macOS's Disk Utility, in the MacTahoe look (GTK 4 / libadwaita). It replaces Disks
(gnome-disk-utility).

- The sidebar: Internal, External and Disk Images, each drive with its volumes beneath.
- A drive: its name, kind (NVMe solid state drive, USB...), partition map and size, a colored bar of its volumes and
  the free space, and a table: connection, capacity, device, model, serial number and, from SMART, health,
  temperature and the hours it has run.
- A volume: a bar of used and free space and its mount point, type, capacity, used, available, device, UUID.
- First Aid checks a volume and repairs it if needed (unmounted meanwhile, mounted again afterwards); Erase formats a
  volume, or the whole drive with a new partition map (GUID or MBR) and one volume (ExFAT, FAT32, Ext4, Btrfs or
  NTFS, as far as their tools are installed); Mount / Unmount; Eject (unmounts everything and powers USB drives off).
- The menu: Rename, Unlock / Lock (LUKS), Show in Files, Open Disk Image (an ISO or .img attached read-only: it shows
  under Disk Images and its volumes are mounted; Eject detaches it; double-clicking an ISO in Files does the same,
  as GNOME's Disk Image Mounter did), Create Image (a drive or volume copied into an .img file) and Restore Image (an
  image written onto a drive or volume, for example Hoeen's ISO onto a USB stick, with progress).
- Everything goes through UDisks, which asks for your password through polkit where needed. The drive Hoeen runs from
  can't be erased or overwritten, and volumes the system uses can't be unmounted here.

Install (the package `hoeen-disk-utility`; `hoeen-desktop` brings it on new systems):

    ./install.sh
