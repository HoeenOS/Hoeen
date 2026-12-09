#!/bin/bash
# Removes what install.sh added; GDM's login screen is back to how it was after the next start.
set -euo pipefail

UUID=login-screen-hoeen@rettungsreifen
PROFILE=/etc/dconf/profile/gdm
MARK='# added by Login Screen Hoeen'

sudo rm -f /etc/dconf/db/gdm.d/90-hoeen-login-screen
sudo rm -rf "/usr/share/gnome-shell/extensions/$UUID" /usr/local/share/fonts/hoeen-login-screen

# only remove the profile when install.sh created it
if [ -e "$PROFILE" ] && head -n 1 "$PROFILE" | grep -qxF "$MARK"; then
    sudo rm -f "$PROFILE"
fi

sudo dconf update
echo "Removed. GDM uses its normal login screen from its next start."
