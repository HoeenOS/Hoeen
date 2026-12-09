/* cc-parental-panel.c
 *
 * Parental Controls in Settings instead of an app of their own (Hoeen hides malcontent's app from the app grid): the
 * children's accounts, each opening malcontent's controls for that child (which apps, how long), and a way to the
 * Users page when there is no child yet. Children are the users malcontent sees as such (standard accounts).
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <config.h>

#include <adwaita.h>
#include <glib/gi18n.h>
#include <libmalcontent/malcontent.h>

#include "cc-parental-panel.h"
#include "cc-parental-resources.h"
#include "shell/cc-application.h"
#include "shell/cc-window.h"

/* malcontent's own controls, opened for one child with --user */
#define CONTROLS_COMMAND "malcontent-control"

struct _CcParentalPanel {
    CcPanel parent_instance;

    AdwViewStack *stack;
    AdwPreferencesGroup *children_group;
    GtkWidget *add_child_button;

    MctUserManager *user_manager;
    GPtrArray *rows;
};

CC_PANEL_REGISTER (CcParentalPanel, cc_parental_panel)

static void
open_controls (CcParentalPanel *self,
               const gchar     *username)
{
    g_autofree gchar *quoted = g_shell_quote (username);
    g_autofree gchar *command = g_strdup_printf (CONTROLS_COMMAND " --user=%s", quoted);
    g_autoptr(GAppInfo) app = NULL;
    g_autoptr(GdkAppLaunchContext) context = NULL;
    g_autoptr(GError) error = NULL;

    app = g_app_info_create_from_commandline (command, _("Parental Controls"), G_APP_INFO_CREATE_SUPPORTS_STARTUP_NOTIFICATION,
                                              &error);
    if (app != NULL) {
        context = gdk_display_get_app_launch_context (gtk_widget_get_display (GTK_WIDGET (self)));
        g_app_info_launch (app, NULL, G_APP_LAUNCH_CONTEXT (context), &error);
    }
    if (error != NULL)
        g_warning ("Parental Controls: could not open the controls for %s: %s", username, error->message);
}

static void
child_row_activated_cb (AdwActionRow    *row,
                        CcParentalPanel *self)
{
    open_controls (self, g_object_get_data (G_OBJECT (row), "username"));
}

static GtkWidget *
child_row_new (CcParentalPanel *self,
               MctUser         *user)
{
    const gchar *name = mct_user_get_display_name (user);
    const gchar *icon_path = mct_user_get_icon_path (user);
    GtkWidget *row = adw_action_row_new ();
    GtkWidget *avatar = adw_avatar_new (32, name, TRUE);

    if (icon_path != NULL && g_file_test (icon_path, G_FILE_TEST_IS_REGULAR)) {
        g_autoptr(GFile) file = g_file_new_for_path (icon_path);
        g_autoptr(GdkTexture) texture = gdk_texture_new_from_file (file, NULL);

        if (texture != NULL)
            adw_avatar_set_custom_image (ADW_AVATAR (avatar), GDK_PAINTABLE (texture));
    }

    adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), name);
    adw_action_row_set_subtitle (ADW_ACTION_ROW (row), _("Apps, Web Pages and Screen Time"));
    adw_action_row_add_prefix (ADW_ACTION_ROW (row), avatar);
    adw_action_row_add_suffix (ADW_ACTION_ROW (row), gtk_image_new_from_icon_name ("go-next-symbolic"));
    gtk_list_box_row_set_activatable (GTK_LIST_BOX_ROW (row), TRUE);
    g_object_set_data_full (G_OBJECT (row), "username", g_strdup (mct_user_get_username (user)), g_free);
    g_signal_connect (row, "activated", G_CALLBACK (child_row_activated_cb), self);

    return row;
}

static void
show_children (CcParentalPanel *self,
               MctUser        **users,
               gsize            n_users)
{
    for (guint i = 0; i < self->rows->len; i++)
        adw_preferences_group_remove (self->children_group, g_ptr_array_index (self->rows, i));
    g_ptr_array_set_size (self->rows, 0);

    for (gsize i = 0; i < n_users; i++) {
        GtkWidget *row;

        if (mct_user_get_user_type (users[i]) != MCT_USER_TYPE_CHILD)
            continue;

        row = child_row_new (self, users[i]);
        adw_preferences_group_add (self->children_group, row);
        g_ptr_array_add (self->rows, row);
    }

    adw_view_stack_set_visible_child_name (self->stack, self->rows->len > 0 ? "children" : "none");
}

static void
all_users_cb (GObject      *source,
              GAsyncResult *result,
              gpointer      user_data)
{
    CcParentalPanel *self = user_data;
    g_autoptr(GError) error = NULL;
    MctUser **users;
    gsize n_users = 0;

    users = mct_user_manager_get_all_users_finish (MCT_USER_MANAGER (source), result, &n_users, &error);
    if (users == NULL) {
        if (!g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED)) {
            g_warning ("Parental Controls: could not list the users: %s", error->message);
            adw_view_stack_set_visible_child_name (CC_PARENTAL_PANEL (user_data)->stack, "none");
        }
        return;
    }

    show_children (self, users, n_users);
    mct_user_array_free (users);
}

static void
reload_users (CcParentalPanel *self)
{
    mct_user_manager_get_all_users_async (self->user_manager, cc_panel_get_cancellable (CC_PANEL (self)),
                                          all_users_cb, self);
}

static void
loaded_cb (GObject      *source,
           GAsyncResult *result,
           gpointer      user_data)
{
    g_autoptr(GError) error = NULL;

    if (!mct_user_manager_load_finish (MCT_USER_MANAGER (source), result, &error)) {
        if (!g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED)) {
            g_warning ("Parental Controls: could not load the users: %s", error->message);
            adw_view_stack_set_visible_child_name (CC_PARENTAL_PANEL (user_data)->stack, "none");
        }
        return;
    }

    reload_users (CC_PARENTAL_PANEL (user_data));
}

/* a child's account is made on the Users page (an account type of its own there) */
static void
add_child_clicked_cb (CcParentalPanel *self)
{
    g_autoptr(GError) error = NULL;
    CcWindow *window = CC_WINDOW (gtk_widget_get_root (GTK_WIDGET (self)));

    if (!cc_window_set_active_panel_from_id (window, "users", NULL, &error))
        g_warning ("Parental Controls: could not open the Users page: %s", error->message);
}

static const gchar *
cc_parental_panel_get_help_uri (CcPanel *panel)
{
    return "help:gnome-help/user-admin-explain";
}

static void
cc_parental_panel_dispose (GObject *object)
{
    CcParentalPanel *self = CC_PARENTAL_PANEL (object);

    g_clear_object (&self->user_manager);
    g_clear_pointer (&self->rows, g_ptr_array_unref);

    G_OBJECT_CLASS (cc_parental_panel_parent_class)->dispose (object);
}

static void
cc_parental_panel_class_init (CcParentalPanelClass *klass)
{
    GObjectClass *object_class = G_OBJECT_CLASS (klass);
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);
    CcPanelClass *panel_class = CC_PANEL_CLASS (klass);

    object_class->dispose = cc_parental_panel_dispose;
    panel_class->get_help_uri = cc_parental_panel_get_help_uri;

    gtk_widget_class_set_template_from_resource (widget_class, "/org/gnome/control-center/parental/cc-parental-panel.ui");
    gtk_widget_class_bind_template_child (widget_class, CcParentalPanel, stack);
    gtk_widget_class_bind_template_child (widget_class, CcParentalPanel, children_group);
    gtk_widget_class_bind_template_child (widget_class, CcParentalPanel, add_child_button);
    gtk_widget_class_bind_template_callback (widget_class, add_child_clicked_cb);
}

static void
cc_parental_panel_init (CcParentalPanel *self)
{
    g_autoptr(GDBusConnection) bus = NULL;
    g_autoptr(GError) error = NULL;

    g_resources_register (cc_parental_get_resource ());
    gtk_widget_init_template (GTK_WIDGET (self));

    self->rows = g_ptr_array_new ();

    bus = g_bus_get_sync (G_BUS_TYPE_SYSTEM, NULL, &error);
    if (bus == NULL) {
        g_warning ("Parental Controls: no system bus: %s", error->message);
        adw_view_stack_set_visible_child_name (self->stack, "none");
        return;
    }

    self->user_manager = mct_user_manager_new (bus);
    g_signal_connect_object (self->user_manager, "user-added", G_CALLBACK (reload_users), self, G_CONNECT_SWAPPED);
    g_signal_connect_object (self->user_manager, "user-removed", G_CALLBACK (reload_users), self, G_CONNECT_SWAPPED);
    mct_user_manager_load_async (self->user_manager, cc_panel_get_cancellable (CC_PANEL (self)), loaded_cb, self);
}

/* only there with malcontent's controls installed */
void
cc_parental_panel_static_init_func (void)
{
    g_autofree gchar *controls = g_find_program_in_path (CONTROLS_COMMAND);
    CcApplication *application = CC_APPLICATION (g_application_get_default ());

    cc_shell_model_set_panel_visibility (cc_application_get_model (application), "parental",
                                         controls ? CC_PANEL_VISIBLE : CC_PANEL_HIDDEN);
}
