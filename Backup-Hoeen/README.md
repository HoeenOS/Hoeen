Backup Hoeen
============

Your files backed up every hour to a disk of your own, like macOS's Time Machine, in the MacTahoe look (GTK 4 /
libadwaita, like Passwords and Notes).

- Choose a backup disk (best an external one only for backups, connected now and then or always). A disk with a file
  system backups can't be kept on (FAT, exFAT, NTFS) is offered to be erased for it: ext4, named "Hoeen Backup",
  belonging to you (after a confirmation: everything on it is deleted).
- Every hour, while the disk is connected, the home folder is backed up (Back Up Automatically; Back Up Now any time,
  with its progress, and Stop). Each backup is a folder of its own on the disk, `Hoeen Backups/<computer> <user>/
  2026-10-22 14.05.00`, that holds everything as it was then: files unchanged since the backup before are hard links
  to it (`rsync --link-dest`), so a backup takes only the space of what changed. Old backups are thinned out as Time
  Machine does: all of the last day, one a day for a month, one a week before that; when the disk gets full, the
  oldest go.
- Left out: what can be had again (caches, the trash, apps from the app store, games from Steam, containers, the
  Windows drive's Windows folder) and the folders you add under Left Out. A list of the apps from the app store goes
  with every backup (`.hoeen-backup/apps.txt`), to install them again. Hoeen OS itself needs no backup: it is an image,
  installed anew in minutes, then the home folder comes back from the backup.
- Restore Files: the backups by their time ("Today, 14:05"), each looked into folder by folder; the chosen items go
  back where they were (an item that is there now stays, the restored one gets a number). Show in Files opens the
  backup's folder (the backups are plain folders: Files and any other computer read them too).
- Backups run as user services (`hoeen-backup.timer` every hour, `hoeen-backup-now.service` for Back Up Now), so they
  go on when the window closes; a failure, and no backup for ten days, are said in a notification.
  `hoeen-backup --run` makes one from the command line.

Not yet: encrypted backups, backing up to a network share, a second backup disk.

Install (the package `hoeen-backup`; `hoeen-desktop` brings it on new systems):

    ./install.sh
