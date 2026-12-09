/* cc-software-update-page.c
 *
 * Software Update, in the System panel as on macOS: whether Hoeen OS is up to date, an update to fetch or one that
 * waits for a restart (with Restart Now), the driver for an NVIDIA graphics card, automatic updates, going back to the
 * version before, and the packages added from .rpm files. All of it goes through Hoeen's software update service
 * (io.github.rettungsreifen.Updates: Hardware Hoeen's hoeen-updated, as root), which asks for an administrator's
 * password where needed; its status comes as JSON, anew with every change (the signal Changed).
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <config.h>
#include <stdio.h>
#include <glib/gi18n.h>
#include <json-glib/json-glib.h>

#include "cc-software-update-page.h"

#define UPDATES_NAME "io.github.rettungsreifen.Updates"
#define UPDATES_PATH "/io/github/rettungsreifen/Updates"

struct _CcSoftwareUpdatePage
{
    AdwNavigationPage parent_instance;

    GtkStack *status_stack;
    GtkImage *status_icon;
    GtkLabel *status_title;
    GtkLabel *status_detail;
    GtkLabel *status_error;
    GtkProgressBar *progress;
    GtkButton *action_button;
    AdwSwitchRow *automatic_row;
    AdwActionRow *checked_row;
    GtkButton *check_button;
    AdwPreferencesGroup *previous_group;
    AdwActionRow *previous_row;
    GtkButton *rollback_button;
    AdwPreferencesGroup *packages_group;

    GDBusConnection *bus;
    guint changed_id;
    GCancellable *cancellable;
    JsonObject *status;         /* the service's last word */
    const char *action;         /* what the button under the status does: "update" or "restart" */
    GPtrArray *package_rows;
    gboolean showing;           /* setting the switch from the status, not from a click */
    char *error;                /* a call that failed, until the next status */
};

G_DEFINE_TYPE (CcSoftwareUpdatePage, cc_software_update_page, ADW_TYPE_NAVIGATION_PAGE)

/* ---------- the status's parts ---------- */

static JsonNode *
member (JsonObject *object, const char *name)
{
    return object != NULL && json_object_has_member (object, name) ? json_object_get_member (object, name) : NULL;
}

static const char *
member_string (JsonObject *object, const char *name)
{
    JsonNode *node = member (object, name);

    return node != NULL && JSON_NODE_HOLDS_VALUE (node) && json_node_get_value_type (node) == G_TYPE_STRING
           ? json_node_get_string (node) : "";
}

static gint64
member_int (JsonObject *object, const char *name)
{
    JsonNode *node = member (object, name);

    if (node == NULL || !JSON_NODE_HOLDS_VALUE (node))
        return 0;
    if (json_node_get_value_type (node) == G_TYPE_DOUBLE)
        return (gint64) json_node_get_double (node);
    return json_node_get_value_type (node) == G_TYPE_INT64 ? json_node_get_int (node) : 0;
}

static gboolean
member_bool (JsonObject *object, const char *name)
{
    JsonNode *node = member (object, name);

    return node != NULL && JSON_NODE_HOLDS_VALUE (node) && json_node_get_value_type (node) == G_TYPE_BOOLEAN &&
           json_node_get_boolean (node);
}

static JsonObject *
member_object (JsonObject *object, const char *name)
{
    JsonNode *node = member (object, name);

    return node != NULL && JSON_NODE_HOLDS_OBJECT (node) ? json_node_get_object (node) : NULL;
}

static JsonArray *
member_array (JsonObject *object, const char *name)
{
    JsonNode *node = member (object, name);

    return node != NULL && JSON_NODE_HOLDS_ARRAY (node) ? json_node_get_array (node) : NULL;
}

static char *
format_date (gint64 timestamp, gboolean with_time)
{
    g_autoptr(GDateTime) date = NULL;

    if (timestamp <= 0)
        return g_strdup ("");
    date = g_date_time_new_from_unix_local (timestamp);
    /* Translators: a date with its time, e.g. "22.10.2026, 14:05" */
    return g_date_time_format (date, with_time ? _("%x, %H:%M") : "%x");
}

/* "Hoeen OS 45.20261022 from 22.10.2026" */
static char *
version_text (JsonObject *version)
{
    g_autofree char *date = format_date (member_int (version, "timestamp"), FALSE);

    if (*date == '\0')
        /* Translators: the system and its version */
        return g_strdup_printf (_("Hoeen OS %s"), member_string (version, "version"));
    /* Translators: the system, its version and the day it was made */
    return g_strdup_printf (_("Hoeen OS %s from %s"), member_string (version, "version"), date);
}

/* ---------- talking to the service ---------- */

static void render (CcSoftwareUpdatePage *self);

static void
set_status (CcSoftwareUpdatePage *self, const char *json)
{
    g_autoptr(JsonParser) parser = json_parser_new ();
    JsonNode *root;

    if (!json_parser_load_from_data (parser, json, -1, NULL))
        return;
    root = json_parser_get_root (parser);
    if (root == NULL || !JSON_NODE_HOLDS_OBJECT (root))
        return;
    g_clear_pointer (&self->status, json_object_unref);
    self->status = json_object_ref (json_node_get_object (root));
    g_clear_pointer (&self->error, g_free);
    render (self);
}

static void
on_status_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    CcSoftwareUpdatePage *self;
    g_autoptr(GError) error = NULL;
    g_autoptr(GVariant) reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, &error);
    const char *json;

    if (g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED))
        return;
    self = CC_SOFTWARE_UPDATE_PAGE (user_data);
    if (error != NULL) {
        g_dbus_error_strip_remote_error (error);
        g_free (self->error);
        self->error = g_strdup (error->message);
        render (self);
        return;
    }
    g_variant_get (reply, "(&s)", &json);
    set_status (self, json);
}

static void
fetch_status (CcSoftwareUpdatePage *self)
{
    if (self->bus == NULL)
        return;
    g_dbus_connection_call (self->bus, UPDATES_NAME, UPDATES_PATH, UPDATES_NAME, "GetStatus", NULL,
                            G_VARIANT_TYPE ("(s)"), G_DBUS_CALL_FLAGS_NONE, -1, self->cancellable, on_status_cb, self);
}

static void
on_changed_cb (GDBusConnection *bus, const char *sender, const char *path, const char *interface,
               const char *signal, GVariant *parameters, gpointer user_data)
{
    const char *json;

    g_variant_get (parameters, "(&s)", &json);
    set_status (CC_SOFTWARE_UPDATE_PAGE (user_data), json);
}

static void
on_called_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    CcSoftwareUpdatePage *self;
    g_autoptr(GError) error = NULL;
    g_autoptr(GVariant) reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, &error);
    g_autofree char *remote = NULL;

    if (error == NULL || g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED))
        return;
    self = CC_SOFTWARE_UPDATE_PAGE (user_data);
    remote = g_dbus_error_get_remote_error (error);
    if (remote != NULL && g_str_has_suffix (remote, ".NotAuthorized")) {
        /* the password dialog was cancelled: as it was */
        fetch_status (self);
        return;
    }
    g_dbus_error_strip_remote_error (error);
    g_free (self->error);
    self->error = g_strdup (error->message);
    render (self);
}

/* methods that change the system: the service asks polkit (a password dialog where needed) */
static void
call_service (CcSoftwareUpdatePage *self, const char *method, GVariant *parameters)
{
    if (self->bus == NULL)
        return;
    g_dbus_connection_call (self->bus, UPDATES_NAME, UPDATES_PATH, UPDATES_NAME, method, parameters, NULL,
                            G_DBUS_CALL_FLAGS_ALLOW_INTERACTIVE_AUTHORIZATION, 30 * 60 * 1000, self->cancellable,
                            on_called_cb, self);
}

static void
restart (CcSoftwareUpdatePage *self)
{
    g_autoptr(GDBusConnection) session = g_bus_get_sync (G_BUS_TYPE_SESSION, NULL, NULL);

    /* GNOME's own restart: it asks open apps to close first */
    if (session != NULL)
        g_dbus_connection_call (session, "org.gnome.SessionManager", "/org/gnome/SessionManager",
                                "org.gnome.SessionManager", "Reboot", NULL, NULL, G_DBUS_CALL_FLAGS_NONE, -1, NULL,
                                NULL, NULL);
}

/* ---------- what is shown ---------- */

static void
show_progress (CcSoftwareUpdatePage *self, const char *progress)
{
    int done = 0, all = 0;

    if (progress != NULL && sscanf (progress, "%d/%d", &done, &all) == 2 && all > 0) {
        gtk_progress_bar_set_fraction (self->progress, (double) done / all);
        gtk_widget_set_visible (GTK_WIDGET (self->progress), TRUE);
    } else {
        gtk_widget_set_visible (GTK_WIDGET (self->progress), FALSE);
    }
}

static void
on_remove_response_cb (AdwAlertDialog *dialog, const char *response, CcSoftwareUpdatePage *self)
{
    const char *id = g_object_get_data (G_OBJECT (dialog), "id");

    if (g_strcmp0 (response, "remove") == 0)
        call_service (self, "RemovePackage", g_variant_new ("(s)", id));
}

static void
on_remove_clicked_cb (GtkButton *button, CcSoftwareUpdatePage *self)
{
    const char *name = g_object_get_data (G_OBJECT (button), "name");
    g_autofree char *heading = g_strdup_printf (_("Remove “%s”?"), name);
    AdwDialog *dialog = adw_alert_dialog_new (heading, _("It is gone after the computer restarts."));

    adw_alert_dialog_add_responses (ADW_ALERT_DIALOG (dialog), "cancel", _("_Cancel"), "remove", _("_Remove"), NULL);
    adw_alert_dialog_set_response_appearance (ADW_ALERT_DIALOG (dialog), "remove", ADW_RESPONSE_DESTRUCTIVE);
    adw_alert_dialog_set_close_response (ADW_ALERT_DIALOG (dialog), "cancel");
    g_object_set_data_full (G_OBJECT (dialog), "id", g_strdup (g_object_get_data (G_OBJECT (button), "id")), g_free);
    g_signal_connect (dialog, "response", G_CALLBACK (on_remove_response_cb), self);
    adw_dialog_present (dialog, GTK_WIDGET (self));
}

static void
show_packages (CcSoftwareUpdatePage *self, JsonArray *packages, gboolean busy)
{
    guint i;

    for (i = 0; i < self->package_rows->len; i++)
        adw_preferences_group_remove (self->packages_group, g_ptr_array_index (self->package_rows, i));
    g_ptr_array_set_size (self->package_rows, 0);

    for (i = 0; packages != NULL && i < json_array_get_length (packages); i++) {
        JsonObject *package = json_array_get_object_element (packages, i);
        GtkWidget *row = adw_action_row_new ();
        GtkWidget *remove = gtk_button_new_with_label (_("Remove"));

        adw_preferences_row_set_use_markup (ADW_PREFERENCES_ROW (row), FALSE);
        adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), member_string (package, "name"));
        if (g_strcmp0 (member_string (package, "id"), member_string (package, "name")) != 0)
            adw_action_row_set_subtitle (ADW_ACTION_ROW (row), member_string (package, "id"));
        gtk_widget_set_valign (remove, GTK_ALIGN_CENTER);
        gtk_widget_set_sensitive (remove, !busy);
        g_object_set_data_full (G_OBJECT (remove), "id", g_strdup (member_string (package, "id")), g_free);
        g_object_set_data_full (G_OBJECT (remove), "name", g_strdup (member_string (package, "name")), g_free);
        g_signal_connect (remove, "clicked", G_CALLBACK (on_remove_clicked_cb), self);
        adw_action_row_add_suffix (ADW_ACTION_ROW (row), remove);
        adw_preferences_group_add (self->packages_group, row);
        g_ptr_array_add (self->package_rows, row);
    }
    gtk_widget_set_visible (GTK_WIDGET (self->packages_group), self->package_rows->len > 0);
}

static void
render (CcSoftwareUpdatePage *self)
{
    JsonObject *status = self->status;
    JsonObject *current = member_object (status, "current");
    JsonObject *next = member_object (status, "next");
    JsonObject *previous = member_object (status, "previous");
    JsonObject *available = member_object (status, "available");
    JsonObject *nvidia = member_object (status, "nvidia");
    const char *busy = member_string (status, "busy");
    const char *progress = member_string (status, "progress");
    const char *failed = self->error != NULL ? self->error : member_string (status, "error");
    const char *icon = "emblem-ok-symbolic";
    const char *button = NULL;
    g_autofree char *title = NULL;
    g_autofree char *detail = NULL;
    gint64 checked = member_int (status, "checked");

    self->action = NULL;
    gtk_widget_set_visible (GTK_WIDGET (self->progress), FALSE);

    if (status == NULL) {
        title = g_strdup (_("Software Update"));
        detail = g_strdup ("");
    } else if (*busy != '\0') {
        if (g_str_equal (busy, "checking")) {
            title = g_strdup (_("Looking for Updates…"));
            detail = g_strdup ("");
        } else if (g_str_equal (busy, "downloading")) {
            title = g_strdup (_("Downloading the Update…"));
            detail = g_strdup (_("This can take a while. You can go on working meanwhile."));
            show_progress (self, progress);
        } else if (g_str_equal (busy, "rolling-back")) {
            title = g_strdup (_("Going Back…"));
            detail = g_strdup ("");
        } else if (g_str_equal (busy, "installing")) {
            title = g_strdup_printf (_("Installing “%s”…"), progress);
            detail = g_strdup ("");
        } else {
            title = g_strdup_printf (_("Removing “%s”…"), progress);
            detail = g_strdup ("");
        }
    } else if (next != NULL) {
        const char *kind = member_string (next, "kind");

        icon = "system-reboot-symbolic";
        button = _("Restart Now");
        self->action = "restart";
        if (g_str_equal (kind, "nvidia")) {
            title = g_strdup (_("NVIDIA Driver Ready"));
            detail = g_strdup (_("The driver for your NVIDIA graphics card is set up when the computer restarts."));
            if (g_str_equal (member_string (status, "key"), "pending")) {
                g_autofree char *more = g_strconcat (detail, "\n\n",
                    _("At the start, a blue screen asks about the driver's key: choose “Enroll MOK”, “Continue” and "
                      "“Yes”, then type the password “hoeen”."), NULL);
                g_free (detail);
                detail = g_steal_pointer (&more);
            }
        } else if (g_str_equal (kind, "rollback")) {
            g_autofree char *version = version_text (next);

            icon = "edit-undo-symbolic";
            title = g_strdup (_("Going Back at the Next Start"));
            detail = g_strdup_printf (_("The computer then starts with %s."), version);
        } else if (g_str_equal (kind, "packages")) {
            title = g_strdup (_("Restart to Finish"));
            detail = g_strdup (_("The added or removed packages are there when the computer restarts."));
        } else {
            title = g_strdup (_("Update Ready"));
            detail = g_strdup_printf (_("Hoeen OS %s is installed when the computer restarts."),
                                      member_string (next, "version"));
        }
    } else if (available != NULL) {
        icon = "software-update-available-symbolic";
        title = g_strdup (_("Update Available"));
        detail = version_text (available);
        button = _("Update Now");
        self->action = "update";
    } else if (member_bool (nvidia, "card") && !member_bool (nvidia, "running") && member_bool (nvidia, "available")) {
        icon = "video-display-symbolic";
        title = g_strdup (_("Driver for Your Graphics Card"));
        detail = g_strdup (_("Your computer has an NVIDIA graphics card. With NVIDIA's driver, Hoeen OS uses it at "
                             "full speed."));
        button = _("Install Driver");
        self->action = "update";
    } else {
        title = g_strdup (_("Hoeen OS Is Up to Date"));
        detail = version_text (current);
    }

    gtk_stack_set_visible_child_name (self->status_stack, *busy != '\0' ? "spinner" : "icon");
    gtk_image_set_from_icon_name (self->status_icon, icon);
    gtk_label_set_label (self->status_title, title);
    gtk_label_set_label (self->status_detail, detail);
    gtk_widget_set_visible (GTK_WIDGET (self->status_detail), *detail != '\0');
    gtk_widget_set_visible (GTK_WIDGET (self->action_button), button != NULL);
    if (button != NULL)
        gtk_button_set_label (self->action_button, button);

    if (g_str_equal (failed, "offline")) {
        gtk_label_set_label (self->status_error, _("There is no connection to the update server. Is the computer "
                                                   "online?"));
    } else if (g_str_equal (failed, "space")) {
        gtk_label_set_label (self->status_error, _("There is not enough free space on the disk for the update."));
    } else if (*failed != '\0') {
        g_autofree char *text = g_strdup_printf (_("That did not work: %s"), failed);
        gtk_label_set_label (self->status_error, text);
    }
    gtk_widget_set_visible (GTK_WIDGET (self->status_error), *failed != '\0');

    self->showing = TRUE;
    adw_switch_row_set_active (self->automatic_row, member_bool (status, "automatic"));
    self->showing = FALSE;
    gtk_widget_set_sensitive (GTK_WIDGET (self->automatic_row), status != NULL && *busy == '\0');

    if (checked > 0) {
        g_autofree char *when = format_date (checked, TRUE);
        adw_action_row_set_subtitle (self->checked_row, when);
    } else {
        adw_action_row_set_subtitle (self->checked_row, _("Not yet"));
    }
    gtk_widget_set_sensitive (GTK_WIDGET (self->check_button), status != NULL && *busy == '\0');

    gtk_widget_set_visible (GTK_WIDGET (self->previous_group), previous != NULL);
    if (previous != NULL) {
        g_autofree char *version = version_text (previous);
        adw_preferences_row_set_title (ADW_PREFERENCES_ROW (self->previous_row), _("Version Before"));
        adw_action_row_set_subtitle (self->previous_row, version);
    }
    gtk_widget_set_sensitive (GTK_WIDGET (self->rollback_button), *busy == '\0' && next == NULL);

    show_packages (self, member_array (status, "packages"), *busy != '\0');
}

/* ---------- what is asked ---------- */

static void
on_action_clicked_cb (CcSoftwareUpdatePage *self)
{
    if (g_strcmp0 (self->action, "restart") == 0)
        restart (self);
    else if (g_strcmp0 (self->action, "update") == 0)
        call_service (self, "Update", NULL);
}

static void
on_check_clicked_cb (CcSoftwareUpdatePage *self)
{
    call_service (self, "Check", NULL);
}

static void
on_automatic_changed_cb (CcSoftwareUpdatePage *self)
{
    if (self->showing || self->status == NULL)
        return;
    call_service (self, "SetAutomatic", g_variant_new ("(b)", adw_switch_row_get_active (self->automatic_row)));
}

static void
on_rollback_response_cb (AdwAlertDialog *dialog, const char *response, CcSoftwareUpdatePage *self)
{
    if (g_strcmp0 (response, "go-back") == 0)
        call_service (self, "Rollback", NULL);
}

static void
on_rollback_clicked_cb (CcSoftwareUpdatePage *self)
{
    g_autofree char *version = version_text (member_object (self->status, "previous"));
    g_autofree char *body = g_strdup_printf (_("After a restart the computer starts with %s. What you saved stays, "
                                               "and the update can be installed again later."), version);
    AdwDialog *dialog = adw_alert_dialog_new (_("Go Back to the Version Before?"), body);

    adw_alert_dialog_add_responses (ADW_ALERT_DIALOG (dialog), "cancel", _("_Cancel"), "go-back", _("_Go Back"), NULL);
    adw_alert_dialog_set_response_appearance (ADW_ALERT_DIALOG (dialog), "go-back", ADW_RESPONSE_DESTRUCTIVE);
    adw_alert_dialog_set_close_response (ADW_ALERT_DIALOG (dialog), "cancel");
    g_signal_connect (dialog, "response", G_CALLBACK (on_rollback_response_cb), self);
    adw_dialog_present (dialog, GTK_WIDGET (self));
}

/* ---------- the page ---------- */

static void
cc_software_update_page_dispose (GObject *object)
{
    CcSoftwareUpdatePage *self = CC_SOFTWARE_UPDATE_PAGE (object);

    g_cancellable_cancel (self->cancellable);
    if (self->changed_id != 0 && self->bus != NULL)
        g_dbus_connection_signal_unsubscribe (self->bus, self->changed_id);
    self->changed_id = 0;
    g_clear_object (&self->cancellable);
    g_clear_object (&self->bus);
    g_clear_pointer (&self->status, json_object_unref);
    g_clear_pointer (&self->package_rows, g_ptr_array_unref);
    g_clear_pointer (&self->error, g_free);

    G_OBJECT_CLASS (cc_software_update_page_parent_class)->dispose (object);
}

static void
cc_software_update_page_class_init (CcSoftwareUpdatePageClass *klass)
{
    GObjectClass *object_class = G_OBJECT_CLASS (klass);
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    object_class->dispose = cc_software_update_page_dispose;

    gtk_widget_class_set_template_from_resource (widget_class,
                                                 "/org/gnome/control-center/system/software-update/cc-software-update-page.ui");
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, status_stack);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, status_icon);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, status_title);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, status_detail);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, status_error);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, progress);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, action_button);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, automatic_row);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, checked_row);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, check_button);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, previous_group);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, previous_row);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, rollback_button);
    gtk_widget_class_bind_template_child (widget_class, CcSoftwareUpdatePage, packages_group);
    gtk_widget_class_bind_template_callback (widget_class, on_action_clicked_cb);
    gtk_widget_class_bind_template_callback (widget_class, on_check_clicked_cb);
    gtk_widget_class_bind_template_callback (widget_class, on_automatic_changed_cb);
    gtk_widget_class_bind_template_callback (widget_class, on_rollback_clicked_cb);
}

static void
cc_software_update_page_init (CcSoftwareUpdatePage *self)
{
    gtk_widget_init_template (GTK_WIDGET (self));

    self->cancellable = g_cancellable_new ();
    self->package_rows = g_ptr_array_new ();
    self->bus = g_bus_get_sync (G_BUS_TYPE_SYSTEM, NULL, NULL);
    if (self->bus != NULL)
        self->changed_id = g_dbus_connection_signal_subscribe (self->bus, UPDATES_NAME, UPDATES_NAME, "Changed",
                                                               UPDATES_PATH, NULL, G_DBUS_SIGNAL_FLAGS_NONE,
                                                               on_changed_cb, self, NULL);
    render (self);
    /* every time the page is shown: the service's status (it starts the service when it isn't running) */
    g_signal_connect_swapped (self, "showing", G_CALLBACK (fetch_status), self);
    fetch_status (self);
}
