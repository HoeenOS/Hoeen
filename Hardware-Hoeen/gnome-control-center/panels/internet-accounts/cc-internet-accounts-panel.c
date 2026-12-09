/* cc-internet-accounts-panel.c
 *
 * Internet Accounts in Hoeen's way, instead of GNOME's Online Accounts (Hoeen has none): the accounts whose calendars,
 * contacts and reminders sync with Calendar, Contacts and Reminders, and the kinds of account to add. An account is an
 * evolution-data-server collection, as Evolution's own account assistant makes it (EDS finds its calendars, address
 * books and task lists itself); Hardware Hoeen's hoeen-accounts sets one up (Google's and Microsoft's sign-in in EDS's
 * window, the others with a user name and an app password). Here an account is shown, signed in again when it asks
 * for that, or removed (with what it synced to this computer).
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <config.h>

#include <adwaita.h>
#include <glib/gi18n.h>
#include <libedataserver/libedataserver.h>

#include "cc-internet-accounts-panel.h"
#include "cc-internet-accounts-resources.h"

#define ACCOUNTS_HELPER "/usr/lib/hardware-hoeen/hoeen-accounts"

struct _CcInternetAccountsPanel {
    CcPanel parent_instance;

    AdwPreferencesGroup *accounts_group;
    GtkWidget *no_accounts_row;

    ESourceRegistry *registry;
    GPtrArray *rows;
};

CC_PANEL_REGISTER (CcInternetAccountsPanel, cc_internet_accounts_panel)

/* the providers' colours, as their own logos have them, on the letter avatars (in place of the avatars' own
 * gradients: "background" sets the image too); the colour is on the avatar's inner node */
static const gchar *const ACCOUNT_CSS =
    ".hoeen-account-google > avatar { background: #4285f4; color: white; font-weight: 800; }\n"
    ".hoeen-account-microsoft > avatar { background: #0078d4; color: white; font-weight: 800; }\n"
    ".hoeen-account-nextcloud > avatar { background: #0082c9; color: white; font-weight: 800; }\n"
    ".hoeen-account-icloud > avatar { background: #3693f3; color: white; font-weight: 800; }\n"
    ".hoeen-account-caldav > avatar { background: #8e8e93; color: white; font-weight: 800; }\n";

/* what kind an account is: its collection backend (and for CalDAV/CardDAV its server) */
static const gchar *
account_kind (ESource *source)
{
    ESourceCollection *collection = e_source_get_extension (source, E_SOURCE_EXTENSION_COLLECTION);
    const gchar *backend = e_source_backend_get_backend_name (E_SOURCE_BACKEND (collection));
    const gchar *url;

    if (g_strcmp0 (backend, "google") == 0)
        return "google";
    if (g_strcmp0 (backend, "microsoft365") == 0 || g_strcmp0 (backend, "outlook") == 0)
        return "microsoft";
    if (g_strcmp0 (backend, "webdav") != 0)
        return NULL;
    url = e_source_collection_get_calendar_url (collection);
    if (url != NULL && strstr (url, "icloud.com") != NULL)
        return "icloud";
    if (url != NULL && strstr (url, "/remote.php/") != NULL)
        return "nextcloud";
    return "caldav";
}

static const gchar *
kind_title (const gchar *kind)
{
    if (g_strcmp0 (kind, "google") == 0)
        return _("Google");
    if (g_strcmp0 (kind, "microsoft") == 0)
        return _("Microsoft");
    if (g_strcmp0 (kind, "nextcloud") == 0)
        return _("Nextcloud");
    if (g_strcmp0 (kind, "icloud") == 0)
        return _("iCloud");
    return _("Calendar and Contacts Server");
}

static const gchar *
kind_letter (const gchar *kind)
{
    if (g_strcmp0 (kind, "google") == 0)
        return "G";
    if (g_strcmp0 (kind, "microsoft") == 0)
        return "M";
    if (g_strcmp0 (kind, "nextcloud") == 0)
        return "N";
    if (g_strcmp0 (kind, "icloud") == 0)
        return "i";
    return "@";
}

static void
run_helper (CcInternetAccountsPanel *self,
            const gchar             *option,
            const gchar             *value)
{
    g_autofree gchar *quoted = g_shell_quote (value);
    g_autofree gchar *command = g_strdup_printf (ACCOUNTS_HELPER " %s %s", option, quoted);
    g_autoptr(GAppInfo) app = NULL;
    g_autoptr(GdkAppLaunchContext) context = NULL;
    g_autoptr(GError) error = NULL;

    app = g_app_info_create_from_commandline (command, _("Internet Accounts"),
                                              G_APP_INFO_CREATE_SUPPORTS_STARTUP_NOTIFICATION, &error);
    if (app != NULL) {
        context = gdk_display_get_app_launch_context (gtk_widget_get_display (GTK_WIDGET (self)));
        g_app_info_launch (app, NULL, G_APP_LAUNCH_CONTEXT (context), &error);
    }
    if (error != NULL)
        g_warning ("Internet Accounts: could not start %s: %s", ACCOUNTS_HELPER, error->message);
}

static void add_google_cb (CcInternetAccountsPanel *self) { run_helper (self, "--add", "google"); }
static void add_microsoft_cb (CcInternetAccountsPanel *self) { run_helper (self, "--add", "microsoft"); }
static void add_nextcloud_cb (CcInternetAccountsPanel *self) { run_helper (self, "--add", "nextcloud"); }
static void add_icloud_cb (CcInternetAccountsPanel *self) { run_helper (self, "--add", "icloud"); }
static void add_caldav_cb (CcInternetAccountsPanel *self) { run_helper (self, "--add", "caldav"); }

/* what an account syncs, from the calendars, address books and task lists EDS made for it */
static gchar *
account_contents (CcInternetAccountsPanel *self,
                  ESource                 *account)
{
    const gchar *uid = e_source_get_uid (account);
    gboolean calendars = FALSE, contacts = FALSE, reminders = FALSE;
    g_autoptr(GPtrArray) parts = g_ptr_array_new ();
    GList *sources, *link;

    sources = e_source_registry_list_sources (self->registry, NULL);
    for (link = sources; link != NULL; link = link->next) {
        ESource *source = link->data;

        if (g_strcmp0 (e_source_get_parent (source), uid) != 0)
            continue;
        calendars |= e_source_has_extension (source, E_SOURCE_EXTENSION_CALENDAR);
        contacts |= e_source_has_extension (source, E_SOURCE_EXTENSION_ADDRESS_BOOK);
        reminders |= e_source_has_extension (source, E_SOURCE_EXTENSION_TASK_LIST);
    }
    g_list_free_full (sources, g_object_unref);

    if (calendars)
        g_ptr_array_add (parts, (gpointer) _("Calendars"));
    if (contacts)
        g_ptr_array_add (parts, (gpointer) _("Contacts"));
    if (reminders)
        g_ptr_array_add (parts, (gpointer) _("Reminders"));
    if (parts->len == 0)
        return NULL;
    g_ptr_array_add (parts, NULL);
    return g_strjoinv (", ", (gchar **) parts->pdata);
}

static void
removed_cb (GObject      *source,
            GAsyncResult *result,
            gpointer      user_data)
{
    g_autoptr(GError) error = NULL;

    if (!e_source_remove_finish (E_SOURCE (source), result, &error))
        g_warning ("Internet Accounts: could not remove %s: %s", e_source_get_display_name (E_SOURCE (source)),
                   error->message);
}

static void
remove_response_cb (AdwAlertDialog *dialog,
                    const gchar    *response,
                    ESource        *source)
{
    if (g_strcmp0 (response, "remove") != 0)
        return;
    /* its password or sign-in token out of the keyring too */
    e_source_delete_password (source, NULL, NULL, NULL);
    e_source_remove (source, NULL, removed_cb, NULL);
}

static void
remove_clicked_cb (GtkButton               *button,
                   CcInternetAccountsPanel *self)
{
    ESource *source = g_object_get_data (G_OBJECT (button), "source");
    AdwDialog *dialog;
    g_autofree gchar *heading = g_strdup_printf (_("Remove “%s”?"), e_source_get_display_name (source));

    dialog = adw_alert_dialog_new (heading, _("Its calendars, contacts and reminders leave this computer. They stay "
                                              "in the account itself."));
    adw_alert_dialog_add_responses (ADW_ALERT_DIALOG (dialog),
                                    "cancel", _("_Cancel"),
                                    "remove", _("_Remove"),
                                    NULL);
    adw_alert_dialog_set_response_appearance (ADW_ALERT_DIALOG (dialog), "remove", ADW_RESPONSE_DESTRUCTIVE);
    adw_alert_dialog_set_default_response (ADW_ALERT_DIALOG (dialog), "cancel");
    g_signal_connect_data (dialog, "response", G_CALLBACK (remove_response_cb), g_object_ref (source),
                           (GClosureNotify) g_object_unref, 0);
    adw_dialog_present (dialog, GTK_WIDGET (self));
}

static void
sign_in_clicked_cb (GtkButton               *button,
                    CcInternetAccountsPanel *self)
{
    ESource *source = g_object_get_data (G_OBJECT (button), "source");

    run_helper (self, "--sign-in", e_source_get_uid (source));
}

static GtkWidget *
account_row_new (CcInternetAccountsPanel *self,
                 ESource                 *source,
                 const gchar             *kind)
{
    GtkWidget *row = adw_action_row_new ();
    GtkWidget *avatar = adw_avatar_new (32, kind_letter (kind), TRUE);
    GtkWidget *remove = gtk_button_new_from_icon_name ("user-trash-symbolic");
    g_autofree gchar *css_class = g_strdup_printf ("hoeen-account-%s", kind);
    g_autofree gchar *contents = account_contents (self, source);
    g_autofree gchar *subtitle = NULL;
    gboolean wants_sign_in = e_source_get_connection_status (source) == E_SOURCE_CONNECTION_STATUS_AWAITING_CREDENTIALS;

    gtk_widget_add_css_class (avatar, css_class);
    adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), e_source_get_display_name (source));
    if (wants_sign_in)
        subtitle = g_strdup_printf ("%s · %s", kind_title (kind), _("Wants you to sign in again"));
    else if (contents != NULL)
        subtitle = g_strdup_printf ("%s · %s", kind_title (kind), contents);
    else
        subtitle = g_strdup (kind_title (kind));
    adw_action_row_set_subtitle (ADW_ACTION_ROW (row), subtitle);
    adw_action_row_add_prefix (ADW_ACTION_ROW (row), avatar);

    if (wants_sign_in) {
        GtkWidget *sign_in = gtk_button_new_with_mnemonic (_("_Sign In…"));

        gtk_widget_set_valign (sign_in, GTK_ALIGN_CENTER);
        g_object_set_data_full (G_OBJECT (sign_in), "source", g_object_ref (source), g_object_unref);
        g_signal_connect (sign_in, "clicked", G_CALLBACK (sign_in_clicked_cb), self);
        adw_action_row_add_suffix (ADW_ACTION_ROW (row), sign_in);
    }

    gtk_widget_set_valign (remove, GTK_ALIGN_CENTER);
    gtk_widget_add_css_class (remove, "flat");
    gtk_widget_set_tooltip_text (remove, _("Remove"));
    g_object_set_data_full (G_OBJECT (remove), "source", g_object_ref (source), g_object_unref);
    g_signal_connect (remove, "clicked", G_CALLBACK (remove_clicked_cb), self);
    adw_action_row_add_suffix (ADW_ACTION_ROW (row), remove);
    return row;
}

static gint
by_name (gconstpointer a,
         gconstpointer b)
{
    return g_utf8_collate (e_source_get_display_name (E_SOURCE (a)), e_source_get_display_name (E_SOURCE (b)));
}

static void
reload (CcInternetAccountsPanel *self)
{
    GList *sources, *link;

    for (guint i = 0; i < self->rows->len; i++)
        adw_preferences_group_remove (self->accounts_group, g_ptr_array_index (self->rows, i));
    g_ptr_array_set_size (self->rows, 0);

    sources = g_list_sort (e_source_registry_list_sources (self->registry, E_SOURCE_EXTENSION_COLLECTION), by_name);
    for (link = sources; link != NULL; link = link->next) {
        ESource *source = link->data;
        const gchar *kind = account_kind (source);
        GtkWidget *row;

        if (kind == NULL || !e_source_get_enabled (source))
            continue;
        row = account_row_new (self, source, kind);
        adw_preferences_group_add (self->accounts_group, row);
        g_ptr_array_add (self->rows, row);
    }
    g_list_free_full (sources, g_object_unref);

    gtk_widget_set_visible (self->no_accounts_row, self->rows->len == 0);
}

static void
source_changed_cb (CcInternetAccountsPanel *self)
{
    reload (self);
}

static void
registry_ready_cb (GObject      *source,
                   GAsyncResult *result,
                   gpointer      user_data)
{
    g_autoptr(GError) error = NULL;
    ESourceRegistry *registry = e_source_registry_new_finish (result, &error);
    CcInternetAccountsPanel *self;

    if (registry == NULL) {
        if (!g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED))
            g_warning ("Internet Accounts: no evolution-data-server: %s", error->message);
        return;
    }
    self = CC_INTERNET_ACCOUNTS_PANEL (user_data);
    self->registry = registry;
    g_signal_connect_object (registry, "source-added", G_CALLBACK (source_changed_cb), self, G_CONNECT_SWAPPED);
    g_signal_connect_object (registry, "source-removed", G_CALLBACK (source_changed_cb), self, G_CONNECT_SWAPPED);
    g_signal_connect_object (registry, "source-changed", G_CALLBACK (source_changed_cb), self, G_CONNECT_SWAPPED);
    g_signal_connect_object (registry, "source-enabled", G_CALLBACK (source_changed_cb), self, G_CONNECT_SWAPPED);
    g_signal_connect_object (registry, "source-disabled", G_CALLBACK (source_changed_cb), self, G_CONNECT_SWAPPED);
    reload (self);
}

static void
cc_internet_accounts_panel_dispose (GObject *object)
{
    CcInternetAccountsPanel *self = CC_INTERNET_ACCOUNTS_PANEL (object);

    g_clear_object (&self->registry);
    g_clear_pointer (&self->rows, g_ptr_array_unref);

    G_OBJECT_CLASS (cc_internet_accounts_panel_parent_class)->dispose (object);
}

static void
cc_internet_accounts_panel_class_init (CcInternetAccountsPanelClass *klass)
{
    GObjectClass *object_class = G_OBJECT_CLASS (klass);
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    object_class->dispose = cc_internet_accounts_panel_dispose;

    gtk_widget_class_set_template_from_resource (widget_class,
                                                 "/org/gnome/control-center/internet-accounts/"
                                                 "cc-internet-accounts-panel.ui");
    gtk_widget_class_bind_template_child (widget_class, CcInternetAccountsPanel, accounts_group);
    gtk_widget_class_bind_template_child (widget_class, CcInternetAccountsPanel, no_accounts_row);
    gtk_widget_class_bind_template_callback (widget_class, add_google_cb);
    gtk_widget_class_bind_template_callback (widget_class, add_microsoft_cb);
    gtk_widget_class_bind_template_callback (widget_class, add_nextcloud_cb);
    gtk_widget_class_bind_template_callback (widget_class, add_icloud_cb);
    gtk_widget_class_bind_template_callback (widget_class, add_caldav_cb);
}

static void
cc_internet_accounts_panel_init (CcInternetAccountsPanel *self)
{
    g_autoptr(GtkCssProvider) provider = gtk_css_provider_new ();

    g_resources_register (cc_internet_accounts_get_resource ());
    gtk_widget_init_template (GTK_WIDGET (self));

    gtk_css_provider_load_from_string (provider, ACCOUNT_CSS);
    /* above the theme's avatar colours (MacTahoe's stylesheet is the user's) */
    gtk_style_context_add_provider_for_display (gdk_display_get_default (), GTK_STYLE_PROVIDER (provider),
                                                GTK_STYLE_PROVIDER_PRIORITY_USER + 1);

    self->rows = g_ptr_array_new ();
    e_source_registry_new (cc_panel_get_cancellable (CC_PANEL (self)), registry_ready_cb, self);
}
