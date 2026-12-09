/* cc-help-panel.c
 *
 * Help in Settings instead of an app of its own (Hoeen hides the Help app from the app grid): GNOME's guide by topic,
 * each topic opening in the Help window. The topics' names come from the guide itself, in the user's language
 * (the first <title> of a topic's page under <data dir>/help/<language>/gnome-help), so they match what opens.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <config.h>

#include <adwaita.h>
#include <glib/gi18n.h>

#include "cc-help-panel.h"
#include "cc-help-resources.h"
#include "shell/cc-application.h"

#define GUIDE "gnome-help"

/* the guide's main topics, in its own order; the name is a fallback for a guide without a page in any of the user's
 * languages */
static const struct {
    const gchar *page;
    const gchar *name;
    const gchar *icon;
} topics[] = {
    { "shell-overview", N_("Desktop"), "user-desktop-symbolic" },
    { "files", N_("Files"), "folder-symbolic" },
    { "net", N_("Networking"), "network-wireless-symbolic" },
    { "media", N_("Sound, Video & Pictures"), "applications-multimedia-symbolic" },
    { "hardware", N_("Hardware & Drivers"), "computer-symbolic" },
    { "prefs", N_("Settings"), "emblem-system-symbolic" },
    { "a11y", N_("Accessibility"), "org.gnome.Settings-accessibility-symbolic" },
};

struct _CcHelpPanel {
    CcPanel parent_instance;

    AdwPreferencesGroup *topics_group;
    AdwActionRow *all_row;
};

CC_PANEL_REGISTER (CcHelpPanel, cc_help_panel)

/* the guide's file of a page in a language ("C" is the original), where the system keeps help */
static gchar *
guide_file (const gchar *language,
            const gchar *page)
{
    const gchar * const *dirs = g_get_system_data_dirs ();
    g_autofree gchar *name = g_strconcat (page, ".page", NULL);

    for (guint i = 0; dirs[i] != NULL; i++) {
        g_autofree gchar *file = g_build_filename (dirs[i], "help", language, GUIDE, name, NULL);

        if (g_file_test (file, G_FILE_TEST_IS_REGULAR))
            return g_steal_pointer (&file);
    }

    return NULL;
}

/* the first <title> of a page of the guide, in the first of the user's languages that has the page */
static gchar *
topic_title (const gchar *page)
{
    const gchar * const *languages = g_get_language_names ();
    g_autoptr(GRegex) regex = g_regex_new ("<title[^>]*>([^<]+)</title>", 0, 0, NULL);

    for (guint i = 0; languages[i] != NULL; i++) {
        g_autofree gchar *file = guide_file (languages[i], page);
        g_autofree gchar *text = NULL;
        g_autoptr(GMatchInfo) match = NULL;

        if (file == NULL || !g_file_get_contents (file, &text, NULL, NULL))
            continue;

        if (g_regex_match (regex, text, 0, &match))
            return g_match_info_fetch (match, 1);
    }

    return NULL;
}

static void
open_help (CcHelpPanel *self,
           const gchar *uri)
{
    g_autoptr(GtkUriLauncher) launcher = gtk_uri_launcher_new (uri);

    gtk_uri_launcher_launch (launcher, GTK_WINDOW (gtk_widget_get_root (GTK_WIDGET (self))), NULL, NULL, NULL);
}

static void
topic_row_activated_cb (AdwActionRow *row,
                        CcHelpPanel  *self)
{
    g_autofree gchar *uri = g_strdup_printf ("help:" GUIDE "/%s", (const gchar *) g_object_get_data (G_OBJECT (row), "page"));

    open_help (self, uri);
}

static void
all_row_activated_cb (CcHelpPanel *self)
{
    open_help (self, "help:" GUIDE);
}

static void
cc_help_panel_class_init (CcHelpPanelClass *klass)
{
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    gtk_widget_class_set_template_from_resource (widget_class, "/org/gnome/control-center/help/cc-help-panel.ui");
    gtk_widget_class_bind_template_child (widget_class, CcHelpPanel, topics_group);
    gtk_widget_class_bind_template_child (widget_class, CcHelpPanel, all_row);
    gtk_widget_class_bind_template_callback (widget_class, all_row_activated_cb);
}

static void
cc_help_panel_init (CcHelpPanel *self)
{
    g_resources_register (cc_help_get_resource ());
    gtk_widget_init_template (GTK_WIDGET (self));

    for (guint i = 0; i < G_N_ELEMENTS (topics); i++) {
        g_autofree gchar *title = topic_title (topics[i].page);
        GtkWidget *row = adw_action_row_new ();

        adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), title ? title : _(topics[i].name));
        adw_action_row_add_prefix (ADW_ACTION_ROW (row), gtk_image_new_from_icon_name (topics[i].icon));
        adw_action_row_add_suffix (ADW_ACTION_ROW (row), gtk_image_new_from_icon_name ("go-next-symbolic"));
        gtk_list_box_row_set_activatable (GTK_LIST_BOX_ROW (row), TRUE);
        g_object_set_data (G_OBJECT (row), "page", (gpointer) topics[i].page);
        g_signal_connect (row, "activated", G_CALLBACK (topic_row_activated_cb), self);
        adw_preferences_group_add (self->topics_group, row);
    }
}

/* only there with the guide installed */
void
cc_help_panel_static_init_func (void)
{
    g_autofree gchar *guide = guide_file ("C", "index");
    CcApplication *application = CC_APPLICATION (g_application_get_default ());

    cc_shell_model_set_panel_visibility (cc_application_get_model (application), "help",
                                         guide ? CC_PANEL_VISIBLE : CC_PANEL_HIDDEN);
}
