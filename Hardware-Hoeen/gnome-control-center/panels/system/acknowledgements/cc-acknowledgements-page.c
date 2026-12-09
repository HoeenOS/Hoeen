/* cc-acknowledgements-page.c
 *
 * Acknowledgements, next to About in the System panel: everything Hoeen is built on that isn't its own (the look,
 * the extensions and apps it carries on as forks, the protocols its parts speak, the system below it), each with
 * what Hoeen took from it, its authors and license; a row opens the project's page.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <config.h>
#include <glib/gi18n.h>

#include "cc-acknowledgements-page.h"

struct _CcAcknowledgementsPage
{
    AdwNavigationPage parent_instance;

    AdwPreferencesPage *page;
};

G_DEFINE_TYPE (CcAcknowledgementsPage, cc_acknowledgements_page, ADW_TYPE_NAVIGATION_PAGE)

typedef struct
{
    const char *group;
    const char *name;
    const char *what;      /* what Hoeen took from it */
    const char *authors;
    const char *license;
    const char *url;
} Credit;

/* in their groups, in the order shown */
static const Credit credits[] = {
    { N_("The Look"), "MacTahoe GTK Theme", N_("GTK, GNOME Shell, libadwaita and Firefox themes"),
      "Vince Liu (vinceliuice)", "MIT", "https://github.com/vinceliuice/MacTahoe-gtk-theme" },
    { N_("The Look"), "MacTahoe Icon Theme", N_("Icons and cursors"),
      "Vince Liu (vinceliuice)", "GPL-3.0", "https://github.com/vinceliuice/MacTahoe-icon-theme" },
    { N_("The Look"), "Inter", N_("The typeface in SF Pro's place"),
      "Rasmus Andersson", "OFL-1.1", "https://rsms.me/inter/" },
    { N_("The Look"), "GNOME Backgrounds", N_("The default wallpaper and more to choose from"),
      "GNOME Design Team", "CC-BY-SA-3.0", "https://gitlab.gnome.org/GNOME/gnome-backgrounds" },

    { N_("Forks"), "Dash2Dock Animated", N_("Dock Hoeen"),
      "icedman", "GPL-3.0", "https://github.com/icedman/dash2dock-lite" },
    { N_("Forks"), "Blur my Shell", N_("Blur Hoeen"),
      "Aurélien Hamy (aunetx)", "GPL-3.0", "https://github.com/aunetx/blur-my-shell" },
    { N_("Forks"), "Coverflow Alt-Tab", N_("Coverflow Hoeen"),
      "Palatis, dmo60, dsheeler and others", "GPL-3.0", "https://github.com/dsheeler/CoverflowAltTab" },
    { N_("Forks"), "Compiz windows effect", N_("Wobbly Windows Hoeen"),
      "hermes83", "GPL-3.0", "https://github.com/hermes83/compiz-windows-effect" },
    { N_("Forks"), "Compiz alike magic lamp effect", N_("Magic Lamp Hoeen"),
      "hermes83", "GPL-3.0", "https://github.com/hermes83/compiz-alike-magic-lamp-effect" },
    { N_("Forks"), "Vitals", N_("Vitals Hoeen and its system monitor"),
      "corecoding and contributors", "GPL-2.0", "https://github.com/corecoding/Vitals" },
    { N_("Forks"), "Black Box", N_("The terminal"),
      "Paulo Queiroz (raggesilver)", "GPL-3.0", "https://gitlab.gnome.org/raggesilver/blackbox" },
    { N_("Forks"), "OpenRGB", N_("The RGB server, with Razer and Logitech devices over Bluetooth"),
      "Adam Honse (CalcProgrammer1) and contributors", "GPL-2.0", "https://gitlab.com/CalcProgrammer1/OpenRGB" },
    { N_("Forks"), "GNOME Settings", N_("These settings, with Hoeen's pages"),
      "The GNOME Project", "GPL-2.0", "https://gitlab.gnome.org/GNOME/gnome-control-center" },

    { N_("AirDrop and Quick Share"), "omdrop-owl", N_("AirDrop's radio"),
      "t4t5", "GPL-3.0 (OWL)", "https://github.com/t4t5/omdrop-owl" },
    { N_("AirDrop and Quick Share"), "OWL", N_("Apple Wireless Direct Link"),
      "SEEMOO, TU Darmstadt", "GPL-3.0", "https://github.com/seemoo-lab/owl" },
    { N_("AirDrop and Quick Share"), "omdrop", N_("The AirDrop receiver"),
      "Brent Kearney", "MIT", "https://github.com/brentkearney/omdrop-plugin" },
    { N_("AirDrop and Quick Share"), "NearDrop", N_("Quick Share's protocol"),
      "Grishka", "Unlicense", "https://github.com/grishka/NearDrop" },

    { N_("Protocols and Data"), "OpenSnek", N_("Razer's Bluetooth lighting protocol"),
      "gh123man", "Apache-2.0", "https://github.com/gh123man/opensnek" },
    { N_("Protocols and Data"), "OpenSCQ30", N_("Soundcore earbuds' batteries"),
      "Oppzippy", "GPL-3.0", "https://github.com/Oppzippy/OpenSCQ30" },
    { N_("Protocols and Data"), "GalaxyBudsClient", N_("Samsung Galaxy Buds' batteries"),
      "Tim Schneeberger (timschneeb)", "GPL-3.0", "https://github.com/timschneeb/GalaxyBudsClient" },
    { N_("Protocols and Data"), "Gadgetbridge", N_("Sony earbuds' batteries"),
      "Gadgetbridge contributors", "AGPL-3.0", "https://codeberg.org/Freeyourgadget/Gadgetbridge" },
    { N_("Protocols and Data"), "Open-Meteo", N_("Weather forecasts and air quality"),
      "Open-Meteo", "CC-BY-4.0", "https://open-meteo.com" },
    { N_("Protocols and Data"), "psutil", N_("Processes in Vitals' system monitor"),
      "Giampaolo Rodolà", "BSD-3-Clause", "https://github.com/giampaolo/psutil" },

    { N_("Built On"), "GNOME", N_("GNOME Shell, its apps and libraries"),
      "The GNOME Project", "GPL-2.0 / LGPL-2.1", "https://www.gnome.org" },
    { N_("Built On"), "GStreamer", N_("Plays and records in Player and Camera"),
      "The GStreamer team", "LGPL-2.1", "https://gstreamer.freedesktop.org" },
    { N_("Built On"), "Poppler", N_("Draws the PDF documents in Preview"),
      "Poppler developers", "GPL-2.0", "https://poppler.freedesktop.org" },
    { N_("Built On"), "UDisks", N_("Drives and volumes for Disk Utility"),
      "UDisks developers", "GPL-2.0 / LGPL-2.0", "https://github.com/storaged-project/udisks" },
    { N_("Built On"), "Fedora Linux", N_("The system below, in Hoeen's Fedora image"),
      "The Fedora Project", "MIT and others", "https://fedoraproject.org" },
    { N_("Built On"), "Universal Blue", N_("The image Hoeen's is made from, with the codecs"),
      "Universal Blue contributors", "Apache-2.0", "https://universal-blue.org" },
    { N_("Built On"), "Arch Linux", N_("The system below in Hoeen's Arch version, and its installer image (archiso)"),
      "Arch Linux contributors", "GPL-3.0 and others", "https://archlinux.org" },
};

static void
on_row_activated_cb (AdwActionRow *row)
{
    const char *url = g_object_get_data (G_OBJECT (row), "url");
    g_autoptr(GtkUriLauncher) launcher = gtk_uri_launcher_new (url);

    gtk_uri_launcher_launch (launcher, GTK_WINDOW (gtk_widget_get_root (GTK_WIDGET (row))), NULL, NULL, NULL);
}

static void
cc_acknowledgements_page_class_init (CcAcknowledgementsPageClass *klass)
{
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    gtk_widget_class_set_template_from_resource (widget_class,
                                                 "/org/gnome/control-center/system/acknowledgements/cc-acknowledgements-page.ui");
    gtk_widget_class_bind_template_child (widget_class, CcAcknowledgementsPage, page);
}

static void
cc_acknowledgements_page_init (CcAcknowledgementsPage *self)
{
    AdwPreferencesGroup *group = NULL;
    const char *current = NULL;
    gsize i;

    gtk_widget_init_template (GTK_WIDGET (self));

    for (i = 0; i < G_N_ELEMENTS (credits); i++) {
        const Credit *credit = &credits[i];
        g_autofree char *subtitle = NULL;
        AdwActionRow *row;

        if (g_strcmp0 (credit->group, current) != 0) {
            group = ADW_PREFERENCES_GROUP (adw_preferences_group_new ());
            adw_preferences_group_set_title (group, _(credit->group));
            adw_preferences_page_add (self->page, group);
            current = credit->group;
        }

        row = ADW_ACTION_ROW (adw_action_row_new ());
        /* names and authors as they are: no markup */
        adw_preferences_row_set_use_markup (ADW_PREFERENCES_ROW (row), FALSE);
        adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), credit->name);
        subtitle = g_strdup_printf ("%s · %s · %s", _(credit->what), credit->authors, credit->license);
        adw_action_row_set_subtitle (row, subtitle);
        adw_action_row_add_suffix (row, gtk_image_new_from_icon_name ("adw-external-link-symbolic"));
        gtk_list_box_row_set_activatable (GTK_LIST_BOX_ROW (row), TRUE);
        gtk_widget_set_tooltip_text (GTK_WIDGET (row), credit->url);
        g_object_set_data (G_OBJECT (row), "url", (gpointer) credit->url);
        g_signal_connect (row, "activated", G_CALLBACK (on_row_activated_cb), NULL);
        adw_preferences_group_add (group, GTK_WIDGET (row));
    }
}
