/* cc-storage-page.c
 *
 * Storage, in the System panel as on macOS: how full the disk is and what fills it (a bar in the colours of the
 * categories: apps, Windows apps, documents, pictures, music, videos, downloads, the trash, the system and the
 * rest), recommendations (empty the trash, remove parts of apps no app needs anymore) and the largest files in your
 * folders, to show in Files or move to the trash. Measured by Hardware Hoeen's hoeen-storage, which takes a while for
 * a full home folder: its last result shows meanwhile.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <config.h>
#include <string.h>
#include <glib/gi18n.h>
#include <json-glib/json-glib.h>

#include "cc-storage-page.h"

#define STORAGE_HELPER "/usr/lib/hardware-hoeen/hoeen-storage"

typedef struct
{
    const char *id;
    const char *name;
    const char *colour;
} Category;

/* in the bar's order; the macOS system colours */
static const Category categories[] = {
    { "apps", N_("Apps"), "#0a84ff" },
    { "windows", N_("Windows Apps"), "#64d2ff" },
    { "documents", N_("Documents"), "#ff9f0a" },
    { "pictures", N_("Pictures"), "#ffd60a" },
    { "music", N_("Music"), "#ff375f" },
    { "videos", N_("Videos"), "#bf5af2" },
    { "downloads", N_("Downloads"), "#30d158" },
    { "trash", N_("Trash"), "#ac8e68" },
    { "system", N_("System and Other"), "#8e8e93" },
};

struct _CcStoragePage
{
    AdwNavigationPage parent_instance;

    AdwSpinner *measuring_spinner;
    GtkLabel *usage_label;
    GtkDrawingArea *bar;
    GtkFlowBox *legend;
    AdwActionRow *trash_row;
    GtkButton *trash_button;
    AdwActionRow *unused_row;
    GtkButton *unused_button;
    AdwPreferencesGroup *large_group;

    GCancellable *cancellable;
    JsonObject *result;          /* hoeen-storage's last word */
    GPtrArray *large_rows;
    gboolean measuring;
};

G_DEFINE_TYPE (CcStoragePage, cc_storage_page, ADW_TYPE_NAVIGATION_PAGE)

static void measure (CcStoragePage *self);

static gint64
size_of (JsonObject *object, const char *name)
{
    JsonNode *node;

    if (object == NULL || !json_object_has_member (object, name))
        return 0;
    node = json_object_get_member (object, name);
    if (!JSON_NODE_HOLDS_VALUE (node))
        return 0;
    return json_node_get_value_type (node) == G_TYPE_DOUBLE ? (gint64) json_node_get_double (node)
                                                             : json_node_get_int (node);
}

static JsonObject *
object_of (JsonObject *object, const char *name)
{
    JsonNode *node = object != NULL && json_object_has_member (object, name) ? json_object_get_member (object, name)
                                                                             : NULL;

    return node != NULL && JSON_NODE_HOLDS_OBJECT (node) ? json_node_get_object (node) : NULL;
}

/* ---------- the helper ---------- */

typedef void (*HelperDone) (CcStoragePage *self, JsonObject *result);

typedef struct
{
    CcStoragePage *self;
    HelperDone done;
} HelperCall;

static void
on_helper_done_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autofree HelperCall *call = user_data;
    g_autoptr(GError) error = NULL;
    g_autofree char *out = NULL;
    g_autoptr(JsonParser) parser = NULL;
    JsonNode *root;

    if (!g_subprocess_communicate_utf8_finish (G_SUBPROCESS (source), result, &out, NULL, &error) &&
        g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED))
        return;
    parser = json_parser_new ();
    if (out == NULL || !json_parser_load_from_data (parser, out, -1, NULL) ||
        (root = json_parser_get_root (parser)) == NULL || !JSON_NODE_HOLDS_OBJECT (root)) {
        call->done (call->self, NULL);
        return;
    }
    call->done (call->self, json_node_get_object (root));
}

static void
run_helper (CcStoragePage *self, const char *option, HelperDone done)
{
    const char *helper = g_getenv ("HOEEN_STORAGE_HELPER") ? g_getenv ("HOEEN_STORAGE_HELPER") : STORAGE_HELPER;
    g_autoptr(GSubprocess) process = NULL;
    HelperCall *call;

    process = g_subprocess_new (G_SUBPROCESS_FLAGS_STDOUT_PIPE | G_SUBPROCESS_FLAGS_STDERR_SILENCE, NULL, helper,
                                option, NULL);
    if (process == NULL) {
        done (self, NULL);
        return;
    }
    call = g_new0 (HelperCall, 1);
    call->self = self;
    call->done = done;
    g_subprocess_communicate_utf8_async (process, NULL, self->cancellable, on_helper_done_cb, call);
}

/* ---------- what is shown ---------- */

static void
draw_bar (GtkDrawingArea *area, cairo_t *cr, int width, int height, gpointer user_data)
{
    CcStoragePage *self = CC_STORAGE_PAGE (user_data);
    JsonObject *disk = object_of (self->result, "disk");
    JsonObject *sizes = object_of (self->result, "sizes");
    gint64 total = size_of (disk, "total");
    double radius = height / 2.0;
    double x = 0;
    GdkRGBA colour;
    gsize i;

    cairo_new_sub_path (cr);
    cairo_arc (cr, width - radius, radius, radius, -G_PI / 2, G_PI / 2);
    cairo_arc (cr, radius, radius, radius, G_PI / 2, 3 * G_PI / 2);
    cairo_close_path (cr);
    cairo_clip (cr);

    gtk_widget_get_color (GTK_WIDGET (area), &colour);
    cairo_set_source_rgba (cr, colour.red, colour.green, colour.blue, 0.12);
    cairo_paint (cr);

    for (i = 0; total > 0 && i < G_N_ELEMENTS (categories); i++) {
        double part = (double) width * size_of (sizes, categories[i].id) / total;

        if (part <= 0)
            continue;
        gdk_rgba_parse (&colour, categories[i].colour);
        gdk_cairo_set_source_rgba (cr, &colour);
        cairo_rectangle (cr, x, 0, part, height);
        cairo_fill (cr);
        x += part;
        /* a thin gap between the parts */
        cairo_set_source_rgba (cr, 0, 0, 0, 0.25);
        cairo_rectangle (cr, x - 1, 0, 1, height);
        cairo_fill (cr);
    }
}

static void
draw_dot (GtkDrawingArea *area, cairo_t *cr, int width, int height, gpointer user_data)
{
    GdkRGBA colour;

    gdk_rgba_parse (&colour, user_data);
    gdk_cairo_set_source_rgba (cr, &colour);
    cairo_arc (cr, width / 2.0, height / 2.0, MIN (width, height) / 2.0, 0, 2 * G_PI);
    cairo_fill (cr);
}

static void
on_show_clicked_cb (GtkButton *button, CcStoragePage *self)
{
    const char *path = g_object_get_data (G_OBJECT (button), "path");
    g_autoptr(GFile) file = g_file_new_for_path (path);
    g_autofree char *uri = g_file_get_uri (file);
    const char *uris[] = { uri, NULL };
    g_autoptr(GDBusConnection) session = g_bus_get_sync (G_BUS_TYPE_SESSION, NULL, NULL);

    if (session != NULL)
        g_dbus_connection_call (session, "org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                                "org.freedesktop.FileManager1", "ShowItems", g_variant_new ("(^ass)", uris, ""), NULL,
                                G_DBUS_CALL_FLAGS_NONE, -1, NULL, NULL, NULL);
}

static void
on_trashed_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(GError) error = NULL;

    if (!g_file_trash_finish (G_FILE (source), result, &error) &&
        g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED))
        return;
    measure (CC_STORAGE_PAGE (user_data));
}

static void
on_trash_file_clicked_cb (GtkButton *button, CcStoragePage *self)
{
    g_autoptr(GFile) file = g_file_new_for_path (g_object_get_data (G_OBJECT (button), "path"));

    gtk_widget_set_sensitive (GTK_WIDGET (button), FALSE);
    g_file_trash_async (file, G_PRIORITY_DEFAULT, self->cancellable, on_trashed_cb, self);
}

static GtkWidget *
large_file_row (CcStoragePage *self, JsonObject *item)
{
    const char *path = json_object_get_string_member_with_default (item, "path", "");
    g_autofree char *name = g_path_get_basename (path);
    g_autofree char *folder = g_path_get_dirname (path);
    g_autofree char *size = g_format_size (size_of (item, "size"));
    g_autofree char *where = NULL;
    g_autofree char *subtitle = NULL;
    const char *home = g_get_home_dir ();
    GtkWidget *row = adw_action_row_new ();
    GtkWidget *show = gtk_button_new_from_icon_name ("folder-open-symbolic");
    GtkWidget *trash = gtk_button_new_from_icon_name ("user-trash-symbolic");

    where = g_str_has_prefix (folder, home) ? g_strconcat ("~", folder + strlen (home), NULL) : g_strdup (folder);
    subtitle = g_strdup_printf ("%s · %s", size, where);
    adw_preferences_row_set_use_markup (ADW_PREFERENCES_ROW (row), FALSE);
    adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), name);
    adw_action_row_set_subtitle (ADW_ACTION_ROW (row), subtitle);
    adw_action_row_set_title_lines (ADW_ACTION_ROW (row), 1);

    gtk_widget_set_tooltip_text (show, _("Show in Files"));
    gtk_widget_set_tooltip_text (trash, _("Move to Trash"));
    for (GtkWidget *button = show; button != NULL; button = button == show ? trash : NULL) {
        gtk_widget_set_valign (button, GTK_ALIGN_CENTER);
        gtk_widget_add_css_class (button, "flat");
        g_object_set_data_full (G_OBJECT (button), "path", g_strdup (path), g_free);
        adw_action_row_add_suffix (ADW_ACTION_ROW (row), button);
    }
    g_signal_connect (show, "clicked", G_CALLBACK (on_show_clicked_cb), self);
    g_signal_connect (trash, "clicked", G_CALLBACK (on_trash_file_clicked_cb), self);
    return row;
}

static void
render (CcStoragePage *self)
{
    JsonObject *disk = object_of (self->result, "disk");
    JsonObject *sizes = object_of (self->result, "sizes");
    JsonNode *large = self->result != NULL && json_object_has_member (self->result, "large")
                      ? json_object_get_member (self->result, "large") : NULL;
    gint64 total = size_of (disk, "total");
    gint64 trash = size_of (sizes, "trash");
    GtkWidget *child;
    gsize i;

    gtk_widget_set_visible (GTK_WIDGET (self->measuring_spinner), self->measuring);

    if (total > 0) {
        g_autofree char *used = g_format_size (size_of (disk, "used"));
        g_autofree char *all = g_format_size (total);
        g_autofree char *available = g_format_size (size_of (disk, "free"));
        /* Translators: how full the disk is, e.g. "312 GB of 512 GB used · 200 GB available" */
        g_autofree char *text = g_strdup_printf (_("%s of %s used · %s available"), used, all, available);
        gtk_label_set_label (self->usage_label, text);
    } else {
        gtk_label_set_label (self->usage_label, self->measuring ? _("Measuring…") : "");
    }
    gtk_widget_queue_draw (GTK_WIDGET (self->bar));

    while ((child = gtk_widget_get_first_child (GTK_WIDGET (self->legend))) != NULL)
        gtk_flow_box_remove (self->legend, child);
    for (i = 0; total > 0 && i < G_N_ELEMENTS (categories); i++) {
        gint64 size = size_of (sizes, categories[i].id);
        g_autofree char *amount = NULL;
        GtkWidget *item, *dot, *name, *value;

        if (size <= 0)
            continue;
        amount = g_format_size (size);
        item = gtk_box_new (GTK_ORIENTATION_HORIZONTAL, 6);
        dot = gtk_drawing_area_new ();
        gtk_drawing_area_set_content_width (GTK_DRAWING_AREA (dot), 10);
        gtk_drawing_area_set_content_height (GTK_DRAWING_AREA (dot), 10);
        gtk_widget_set_valign (dot, GTK_ALIGN_CENTER);
        gtk_drawing_area_set_draw_func (GTK_DRAWING_AREA (dot), draw_dot, (gpointer) categories[i].colour, NULL);
        name = gtk_label_new (_(categories[i].name));
        value = gtk_label_new (amount);
        gtk_widget_add_css_class (value, "dim-label");
        gtk_box_append (GTK_BOX (item), dot);
        gtk_box_append (GTK_BOX (item), name);
        gtk_box_append (GTK_BOX (item), value);
        gtk_flow_box_append (self->legend, item);
    }

    if (trash > 0) {
        g_autofree char *amount = g_format_size (trash);
        g_autofree char *text = g_strdup_printf (_("%s in the trash"), amount);
        adw_action_row_set_subtitle (self->trash_row, text);
    } else {
        adw_action_row_set_subtitle (self->trash_row, self->result != NULL ? _("The trash is empty") : "");
    }
    gtk_widget_set_sensitive (GTK_WIDGET (self->trash_button), trash > 0);

    for (i = 0; i < self->large_rows->len; i++)
        adw_preferences_group_remove (self->large_group, g_ptr_array_index (self->large_rows, i));
    g_ptr_array_set_size (self->large_rows, 0);
    if (large != NULL && JSON_NODE_HOLDS_ARRAY (large)) {
        JsonArray *items = json_node_get_array (large);

        for (i = 0; i < json_array_get_length (items); i++) {
            GtkWidget *row = large_file_row (self, json_array_get_object_element (items, i));
            adw_preferences_group_add (self->large_group, row);
            g_ptr_array_add (self->large_rows, row);
        }
    }
    gtk_widget_set_visible (GTK_WIDGET (self->large_group), self->large_rows->len > 0);
}

static void
take_result (CcStoragePage *self, JsonObject *result)
{
    if (result == NULL)
        return;
    g_clear_pointer (&self->result, json_object_unref);
    self->result = json_object_ref (result);
}

static void
on_cached_cb (CcStoragePage *self, JsonObject *result)
{
    if (self->result == NULL)
        take_result (self, result);
    render (self);
}

static void
on_measured_cb (CcStoragePage *self, JsonObject *result)
{
    self->measuring = FALSE;
    take_result (self, result);
    render (self);
}

static void
measure (CcStoragePage *self)
{
    if (self->measuring)
        return;
    self->measuring = TRUE;
    render (self);
    run_helper (self, NULL, on_measured_cb);
}

/* ---------- the recommendations ---------- */

static void
on_trash_emptied_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(GError) error = NULL;

    if (!g_subprocess_wait_finish (G_SUBPROCESS (source), result, &error) &&
        g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED))
        return;
    measure (CC_STORAGE_PAGE (user_data));
}

static void
on_empty_response_cb (AdwAlertDialog *dialog, const char *response, CcStoragePage *self)
{
    g_autoptr(GSubprocess) process = NULL;

    if (g_strcmp0 (response, "empty") != 0)
        return;
    process = g_subprocess_new (G_SUBPROCESS_FLAGS_NONE, NULL, "gio", "trash", "--empty", NULL);
    if (process != NULL)
        g_subprocess_wait_async (process, self->cancellable, on_trash_emptied_cb, self);
}

static void
on_empty_trash_clicked_cb (CcStoragePage *self)
{
    AdwDialog *dialog = adw_alert_dialog_new (_("Empty the Trash?"),
                                              _("All items in the trash are deleted for good. This cannot be undone."));

    adw_alert_dialog_add_responses (ADW_ALERT_DIALOG (dialog), "cancel", _("_Cancel"), "empty", _("_Empty Trash"),
                                    NULL);
    adw_alert_dialog_set_response_appearance (ADW_ALERT_DIALOG (dialog), "empty", ADW_RESPONSE_DESTRUCTIVE);
    adw_alert_dialog_set_close_response (ADW_ALERT_DIALOG (dialog), "cancel");
    g_signal_connect (dialog, "response", G_CALLBACK (on_empty_response_cb), self);
    adw_dialog_present (dialog, GTK_WIDGET (self));
}

static void
on_unused_removed_cb (CcStoragePage *self, JsonObject *result)
{
    gint64 freed = size_of (result, "freed");

    gtk_widget_set_sensitive (GTK_WIDGET (self->unused_button), TRUE);
    if (freed > 0) {
        g_autofree char *amount = g_format_size (freed);
        g_autofree char *text = g_strdup_printf (_("Removed: %s freed"), amount);
        adw_action_row_set_subtitle (self->unused_row, text);
    } else {
        adw_action_row_set_subtitle (self->unused_row, _("There was nothing to remove"));
    }
    measure (self);
}

static void
on_remove_unused_clicked_cb (CcStoragePage *self)
{
    gtk_widget_set_sensitive (GTK_WIDGET (self->unused_button), FALSE);
    adw_action_row_set_subtitle (self->unused_row, _("Removing…"));
    run_helper (self, "--remove-unused", on_unused_removed_cb);
}

/* ---------- the page ---------- */

static void
cc_storage_page_dispose (GObject *object)
{
    CcStoragePage *self = CC_STORAGE_PAGE (object);

    g_cancellable_cancel (self->cancellable);
    g_clear_object (&self->cancellable);
    g_clear_pointer (&self->result, json_object_unref);
    g_clear_pointer (&self->large_rows, g_ptr_array_unref);

    G_OBJECT_CLASS (cc_storage_page_parent_class)->dispose (object);
}

static void
cc_storage_page_class_init (CcStoragePageClass *klass)
{
    GObjectClass *object_class = G_OBJECT_CLASS (klass);
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    object_class->dispose = cc_storage_page_dispose;

    gtk_widget_class_set_template_from_resource (widget_class,
                                                 "/org/gnome/control-center/system/storage/cc-storage-page.ui");
    gtk_widget_class_bind_template_child (widget_class, CcStoragePage, measuring_spinner);
    gtk_widget_class_bind_template_child (widget_class, CcStoragePage, usage_label);
    gtk_widget_class_bind_template_child (widget_class, CcStoragePage, bar);
    gtk_widget_class_bind_template_child (widget_class, CcStoragePage, legend);
    gtk_widget_class_bind_template_child (widget_class, CcStoragePage, trash_row);
    gtk_widget_class_bind_template_child (widget_class, CcStoragePage, trash_button);
    gtk_widget_class_bind_template_child (widget_class, CcStoragePage, unused_row);
    gtk_widget_class_bind_template_child (widget_class, CcStoragePage, unused_button);
    gtk_widget_class_bind_template_child (widget_class, CcStoragePage, large_group);
    gtk_widget_class_bind_template_callback (widget_class, on_empty_trash_clicked_cb);
    gtk_widget_class_bind_template_callback (widget_class, on_remove_unused_clicked_cb);
}

static void
cc_storage_page_init (CcStoragePage *self)
{
    gtk_widget_init_template (GTK_WIDGET (self));

    self->cancellable = g_cancellable_new ();
    self->large_rows = g_ptr_array_new ();
    gtk_drawing_area_set_draw_func (self->bar, draw_bar, self, NULL);
    /* the last result at once, then measured anew every time the page is shown */
    run_helper (self, "--cached", on_cached_cb);
    g_signal_connect_swapped (self, "showing", G_CALLBACK (measure), self);
}
