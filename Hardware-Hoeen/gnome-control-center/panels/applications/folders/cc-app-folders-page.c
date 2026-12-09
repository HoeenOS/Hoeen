/* cc-app-folders-page.c
 *
 * Hoeen: Folders, a page of an app from the app store (Flatpak) in the Apps panel: the folders it may open besides
 * its own, given here and taken back (Steam its games on a second drive, an editor a project folder). They are
 * Flatpak's overrides of the user (~/.local/share/flatpak/overrides/APP, [Context] filesystems, the same as
 * `flatpak override --user --filesystem`), which the app reads when it is opened again.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <config.h>
#include <errno.h>
#include <string.h>
#include <glib/gi18n.h>
#include <glib/gstdio.h>

#include "cc-app-folders-page.h"

struct _CcAppFoldersPage
{
    AdwNavigationPage parent_instance;

    AdwPreferencesGroup *group;
    GPtrArray *rows;
    char *app_id;
    char *app_name;
};

G_DEFINE_TYPE (CcAppFoldersPage, cc_app_folders_page, ADW_TYPE_NAVIGATION_PAGE)

static void fill (CcAppFoldersPage *self);

/* ---------- Flatpak's overrides ---------- */

static char *
overrides_path (const char *app_id)
{
    return g_build_filename (g_get_user_data_dir (), "flatpak", "overrides", app_id, NULL);
}

static GStrv
read_filesystems (const char *app_id)
{
    g_autoptr(GKeyFile) keyfile = g_key_file_new ();
    g_autofree char *path = overrides_path (app_id);
    GStrv list;

    if (!g_key_file_load_from_file (keyfile, path, G_KEY_FILE_KEEP_COMMENTS, NULL))
        return g_new0 (char *, 1);
    list = g_key_file_get_string_list (keyfile, "Context", "filesystems", NULL, NULL);
    return list != NULL ? list : g_new0 (char *, 1);
}

static gboolean
write_filesystems (const char *app_id, const char *const *list)
{
    g_autoptr(GKeyFile) keyfile = g_key_file_new ();
    g_autofree char *path = overrides_path (app_id);
    g_autofree char *folder = g_path_get_dirname (path);
    g_autoptr(GError) error = NULL;

    g_key_file_load_from_file (keyfile, path, G_KEY_FILE_KEEP_COMMENTS, NULL);
    if (list[0] == NULL)
        g_key_file_remove_key (keyfile, "Context", "filesystems", NULL);
    else
        g_key_file_set_string_list (keyfile, "Context", "filesystems", list, g_strv_length ((GStrv) list));
    if (g_mkdir_with_parents (folder, 0755) != 0 || !g_key_file_save_to_file (keyfile, path, &error)) {
        g_warning ("Could not save the folders of %s: %s", app_id, error ? error->message : g_strerror (errno));
        return FALSE;
    }
    return TRUE;
}

/* "xdg-download", "~/Games", "/run/media/me/Games:ro" → its name, where it is, whether only to read */
static void
describe (const char *entry, char **name, char **where, gboolean *read_only)
{
    g_autofree char *path = NULL;
    const char *colon = strrchr (entry, ':');
    const char *home = g_get_home_dir ();
    static const struct { const char *token; GUserDirectory directory; } user_dirs[] = {
        { "xdg-desktop", G_USER_DIRECTORY_DESKTOP }, { "xdg-documents", G_USER_DIRECTORY_DOCUMENTS },
        { "xdg-download", G_USER_DIRECTORY_DOWNLOAD }, { "xdg-music", G_USER_DIRECTORY_MUSIC },
        { "xdg-pictures", G_USER_DIRECTORY_PICTURES }, { "xdg-videos", G_USER_DIRECTORY_VIDEOS },
    };
    gsize i;

    *read_only = colon != NULL && g_str_equal (colon, ":ro");
    path = colon != NULL && (g_str_equal (colon, ":ro") || g_str_equal (colon, ":rw") || g_str_equal (colon, ":create"))
           ? g_strndup (entry, colon - entry) : g_strdup (entry);

    for (i = 0; i < G_N_ELEMENTS (user_dirs); i++) {
        if (g_str_has_prefix (path, user_dirs[i].token)) {
            const char *dir = g_get_user_special_dir (user_dirs[i].directory);
            g_autofree char *full = g_strconcat (dir ? dir : home, path + strlen (user_dirs[i].token), NULL);
            g_clear_pointer (&path, g_free);
            path = g_steal_pointer (&full);
            break;
        }
    }
    if (g_str_equal (path, "home")) {
        *name = g_strdup (_("Home Folder"));
        *where = g_strdup ("~");
        return;
    }
    if (g_str_equal (path, "host") || g_str_equal (path, "host-os") || g_str_equal (path, "host-etc")) {
        *name = g_strdup (_("The Whole Computer"));
        *where = g_strdup ("/");
        return;
    }
    if (g_str_has_prefix (path, "~/")) {
        g_autofree char *full = g_build_filename (home, path + 2, NULL);
        g_clear_pointer (&path, g_free);
        path = g_steal_pointer (&full);
    }
    *name = g_path_get_basename (path);
    *where = g_str_has_prefix (path, home) ? g_strconcat ("~", path + strlen (home), NULL) : g_strdup (path);
}

/* ---------- what is shown ---------- */

static void
on_remove_clicked_cb (GtkButton *button, CcAppFoldersPage *self)
{
    const char *gone = g_object_get_data (G_OBJECT (button), "entry");
    g_auto(GStrv) list = read_filesystems (self->app_id);
    g_autoptr(GStrvBuilder) kept = g_strv_builder_new ();
    g_auto(GStrv) result = NULL;
    gsize i;

    for (i = 0; list[i] != NULL; i++)
        if (!g_str_equal (list[i], gone))
            g_strv_builder_add (kept, list[i]);
    result = g_strv_builder_end (kept);
    write_filesystems (self->app_id, (const char *const *) result);
    fill (self);
}

static void
fill (CcAppFoldersPage *self)
{
    g_auto(GStrv) list = NULL;
    guint i;

    for (i = 0; i < self->rows->len; i++)
        adw_preferences_group_remove (self->group, g_ptr_array_index (self->rows, i));
    g_ptr_array_set_size (self->rows, 0);
    if (self->app_id == NULL)
        return;

    list = read_filesystems (self->app_id);
    for (i = 0; list[i] != NULL; i++) {
        g_autofree char *name = NULL;
        g_autofree char *where = NULL;
        g_autofree char *subtitle = NULL;
        gboolean read_only;
        GtkWidget *row, *remove;

        if (list[i][0] == '!')  /* a folder taken away from what the app brings: not one given here */
            continue;
        describe (list[i], &name, &where, &read_only);
        subtitle = read_only ? g_strdup_printf (_("%s · read only"), where) : g_strdup (where);
        row = adw_action_row_new ();
        adw_preferences_row_set_use_markup (ADW_PREFERENCES_ROW (row), FALSE);
        adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), name);
        adw_action_row_set_subtitle (ADW_ACTION_ROW (row), subtitle);
        adw_action_row_add_prefix (ADW_ACTION_ROW (row), gtk_image_new_from_icon_name ("folder-symbolic"));
        remove = gtk_button_new_from_icon_name ("user-trash-symbolic");
        gtk_widget_set_tooltip_text (remove, _("Take Back"));
        gtk_widget_set_valign (remove, GTK_ALIGN_CENTER);
        gtk_widget_add_css_class (remove, "flat");
        g_object_set_data_full (G_OBJECT (remove), "entry", g_strdup (list[i]), g_free);
        g_signal_connect (remove, "clicked", G_CALLBACK (on_remove_clicked_cb), self);
        adw_action_row_add_suffix (ADW_ACTION_ROW (row), remove);
        adw_preferences_group_add (self->group, row);
        g_ptr_array_add (self->rows, row);
    }
    if (self->rows->len == 0) {
        GtkWidget *row = adw_action_row_new ();

        adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), _("No folders given yet"));
        gtk_widget_add_css_class (row, "dim-label");
        adw_preferences_group_add (self->group, row);
        g_ptr_array_add (self->rows, row);
    }
}

static void
on_folder_chosen_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    CcAppFoldersPage *self;
    g_autoptr(GFile) folder = gtk_file_dialog_select_folder_finish (GTK_FILE_DIALOG (source), result, NULL);
    g_autofree char *path = NULL;
    g_auto(GStrv) list = NULL;
    g_autoptr(GStrvBuilder) builder = NULL;
    g_auto(GStrv) result_list = NULL;

    if (folder == NULL || (path = g_file_get_path (folder)) == NULL)
        return;
    self = CC_APP_FOLDERS_PAGE (user_data);
    list = read_filesystems (self->app_id);
    if (g_strv_contains ((const char *const *) list, path))
        return;
    builder = g_strv_builder_new ();
    g_strv_builder_addv (builder, (const char **) list);
    g_strv_builder_add (builder, path);
    result_list = g_strv_builder_end (builder);
    write_filesystems (self->app_id, (const char *const *) result_list);
    fill (self);
}

static void
on_add_clicked_cb (CcAppFoldersPage *self)
{
    g_autoptr(GtkFileDialog) dialog = gtk_file_dialog_new ();
    g_autofree char *title = g_strdup_printf (_("A Folder for “%s”"), self->app_name ? self->app_name : "");

    gtk_file_dialog_set_title (dialog, title);
    gtk_file_dialog_set_accept_label (dialog, _("Give Access"));
    gtk_file_dialog_select_folder (dialog, GTK_WINDOW (gtk_widget_get_root (GTK_WIDGET (self))), NULL,
                                   on_folder_chosen_cb, self);
}

/* ---------- the page ---------- */

void
cc_app_folders_page_set_app (CcAppFoldersPage *self, const char *app_id, const char *app_name)
{
    g_autofree char *description = NULL;

    g_free (self->app_id);
    self->app_id = g_strdup (app_id);
    g_free (self->app_name);
    self->app_name = g_strdup (app_name);
    description = g_strdup_printf (_("Besides its own files, %s can open and save files in these folders. It notices a "
                                     "change when it is opened again."), app_name ? app_name : "");
    adw_preferences_group_set_description (self->group, description);
    fill (self);
}

guint
cc_app_folders_page_count (CcAppFoldersPage *self)
{
    g_auto(GStrv) list = NULL;
    guint count = 0, i;

    if (self->app_id == NULL)
        return 0;
    list = read_filesystems (self->app_id);
    for (i = 0; list[i] != NULL; i++)
        count += list[i][0] != '!';
    return count;
}

CcAppFoldersPage *
cc_app_folders_page_new (void)
{
    return g_object_new (CC_TYPE_APP_FOLDERS_PAGE, "title", _("Folders"), "tag", "folders-page", NULL);
}

static void
cc_app_folders_page_finalize (GObject *object)
{
    CcAppFoldersPage *self = CC_APP_FOLDERS_PAGE (object);

    g_clear_pointer (&self->rows, g_ptr_array_unref);
    g_clear_pointer (&self->app_id, g_free);
    g_clear_pointer (&self->app_name, g_free);

    G_OBJECT_CLASS (cc_app_folders_page_parent_class)->finalize (object);
}

static void
cc_app_folders_page_class_init (CcAppFoldersPageClass *klass)
{
    G_OBJECT_CLASS (klass)->finalize = cc_app_folders_page_finalize;
}

static void
cc_app_folders_page_init (CcAppFoldersPage *self)
{
    GtkWidget *view = adw_toolbar_view_new ();
    GtkWidget *page = adw_preferences_page_new ();
    GtkWidget *add = gtk_button_new_with_mnemonic (_("_Add Folder…"));

    self->rows = g_ptr_array_new ();
    self->group = ADW_PREFERENCES_GROUP (adw_preferences_group_new ());
    gtk_widget_add_css_class (add, "flat");
    g_signal_connect_swapped (add, "clicked", G_CALLBACK (on_add_clicked_cb), self);
    adw_preferences_group_set_header_suffix (self->group, add);
    adw_preferences_page_add (ADW_PREFERENCES_PAGE (page), self->group);
    adw_toolbar_view_add_top_bar (ADW_TOOLBAR_VIEW (view), adw_header_bar_new ());
    adw_toolbar_view_set_content (ADW_TOOLBAR_VIEW (view), page);
    adw_navigation_page_set_child (ADW_NAVIGATION_PAGE (self), view);
}
