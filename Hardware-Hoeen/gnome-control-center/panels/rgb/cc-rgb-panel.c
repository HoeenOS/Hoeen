/* cc-rgb-panel.c
 *
 * RGB Lighting: every lit device the RGB server knows (OpenRGB's server without its app, package hoeen-rgb),
 * through the Hoeen RGB service (hoeen-rgbd) on the session bus. Lighting on and off, one color, effect and
 * brightness for all devices, a page per device, and the server's profiles (OpenRGB's). The list follows devices
 * that come and go (DevicesChanged).
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <glib/gi18n.h>
#include <json-glib/json-glib.h>
#include <math.h>

#include "cc-color-palette.h"
#include "cc-rgb-device-page.h"
#include "cc-rgb-panel.h"
#include "cc-rgb-resources.h"

#define BRIGHTNESS_DELAY_MSEC 250

struct _CcRgbPanel {
    CcPanel parent_instance;

    AdwToastOverlay *toasts;
    AdwViewStack *stack;
    AdwSwitchRow *lighting_row;
    GtkListBoxRow *palette_row;
    CcColorPalette *all_palette;
    AdwActionRow *effect_row;
    AdwToggleGroup *effect_toggles;
    AdwActionRow *brightness_row;
    GtkScale *brightness_scale;
    AdwPreferencesGroup *devices_group;
    AdwPreferencesGroup *profile_group;
    AdwComboRow *profile_row;
    AdwStatusPage *unavailable_page;

    GDBusConnection *bus;
    JsonNode *state;
    GPtrArray *device_rows;
    GStrv profiles;
    gboolean updating;
    gboolean refreshing;
    guint brightness_timeout_id;
    guint devices_changed_id;
    CcRgbDevicePage *page;
};

CC_PANEL_REGISTER (CcRgbPanel, cc_rgb_panel)

static void refresh (CcRgbPanel *self);

static JsonArray *
get_devices (CcRgbPanel *self)
{
    JsonObject *root = self->state ? json_node_get_object (self->state) : NULL;

    return root ? json_object_get_array_member (root, "devices") : NULL;
}

static JsonObject *
find_device (CcRgbPanel *self, gint64 index)
{
    JsonArray *devices = get_devices (self);
    guint i;

    for (i = 0; devices != NULL && i < json_array_get_length (devices); i++) {
        JsonObject *device = json_array_get_object_element (devices, i);

        if (json_object_get_int_member (device, "index") == index)
            return device;
    }

    return NULL;
}

static JsonObject *
active_mode (JsonObject *device)
{
    JsonArray *modes = json_object_get_array_member (device, "modes");
    gint64 active = json_object_get_int_member_with_default (device, "active_mode", -1);

    if (modes == NULL || active < 0 || active >= json_array_get_length (modes))
        return NULL;

    return json_array_get_object_element (modes, active);
}

/* two identical memory sticks get a number each */
static char *
device_title (CcRgbPanel *self, JsonObject *device)
{
    JsonArray *devices = get_devices (self);
    const char *name = json_object_get_string_member_with_default (device, "name", "");
    guint i, same = 0, position = 0;

    for (i = 0; devices != NULL && i < json_array_get_length (devices); i++) {
        JsonObject *other = json_array_get_object_element (devices, i);

        if (g_strcmp0 (json_object_get_string_member_with_default (other, "name", ""), name) == 0) {
            same++;
            if (other == device)
                position = same;
        }
    }

    return same > 1 ? g_strdup_printf ("%s %u", name, position) : g_strdup (name);
}

/* ---------- calls ---------- */

static void
call_done_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(CcRgbPanel) self = user_data;
    g_autoptr(GVariant) reply = NULL;
    g_autoptr(GError) error = NULL;

    reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, &error);
    if (reply == NULL) {
        g_autofree char *message = NULL;

        g_dbus_error_strip_remote_error (error);
        message = g_strdup_printf (_("Could not change the lighting: %s"), error->message);
        adw_toast_overlay_add_toast (self->toasts, adw_toast_new (message));
    }

    refresh (self);
}

static void
call (CcRgbPanel *self, const char *method, GVariant *parameters)
{
    if (self->bus != NULL)
        cc_rgb_call (self->bus, method, parameters, call_done_cb, g_object_ref (self));
}

static void
set_all (CcRgbPanel *self, const char *json)
{
    call (self, "SetAll", g_variant_new ("(s)", json));
}

/* ---------- all devices ---------- */

static void
lighting_changed_cb (CcRgbPanel *self)
{
    gboolean on = adw_switch_row_get_active (self->lighting_row);

    gtk_widget_set_sensitive (GTK_WIDGET (self->palette_row), on);
    gtk_widget_set_sensitive (GTK_WIDGET (self->effect_row), on);
    gtk_widget_set_sensitive (GTK_WIDGET (self->brightness_row), on);
    if (!self->updating)
        set_all (self, on ? "{\"on\": true}" : "{\"off\": true}");
}

static void
all_color_cb (CcColorPalette *palette, const GdkRGBA *rgba, CcRgbPanel *self)
{
    g_autofree char *color = cc_rgb_format_color (rgba);
    g_autofree char *json = g_strdup_printf ("{\"color\": \"%s\"}", color);

    set_all (self, json);
}

static void
effect_changed_cb (CcRgbPanel *self)
{
    const char *effect = adw_toggle_group_get_active_name (self->effect_toggles);
    g_autofree char *json = NULL;

    if (self->updating || effect == NULL)
        return;

    json = g_strdup_printf ("{\"effect\": \"%s\"}", effect);
    set_all (self, json);
}

static gboolean
send_brightness_cb (gpointer user_data)
{
    CcRgbPanel *self = user_data;
    g_autofree char *json = g_strdup_printf ("{\"brightness\": %d}",
                                             (int) round (gtk_range_get_value (GTK_RANGE (self->brightness_scale))));

    self->brightness_timeout_id = 0;
    set_all (self, json);
    return G_SOURCE_REMOVE;
}

static void
brightness_changed_cb (CcRgbPanel *self)
{
    if (self->updating)
        return;

    g_clear_handle_id (&self->brightness_timeout_id, g_source_remove);
    self->brightness_timeout_id = g_timeout_add (BRIGHTNESS_DELAY_MSEC, send_brightness_cb, self);
}

static void
profile_changed_cb (CcRgbPanel *self)
{
    guint selected = adw_combo_row_get_selected (self->profile_row);

    if (self->updating || selected == 0 || self->profiles == NULL || selected > g_strv_length (self->profiles))
        return;

    call (self, "LoadProfile", g_variant_new ("(s)", self->profiles[selected - 1]));
}

static void
retry_cb (CcRgbPanel *self)
{
    adw_view_stack_set_visible_child_name (self->stack, "loading");
    refresh (self);
}

/* ---------- devices ---------- */

static void
page_applied_cb (CcRgbPanel *self)
{
    refresh (self);
}

static void
device_row_activated_cb (AdwActionRow *row, CcRgbPanel *self)
{
    guint index = GPOINTER_TO_UINT (g_object_get_data (G_OBJECT (row), "device-index"));
    JsonObject *device = find_device (self, index);
    g_autofree char *title = NULL;
    CcRgbDevicePage *page;

    if (device == NULL || self->bus == NULL)
        return;

    title = device_title (self, device);
    page = cc_rgb_device_page_new (self->bus, device, title);
    g_signal_connect_object (page, "applied", G_CALLBACK (page_applied_cb), self, G_CONNECT_SWAPPED);
    g_set_weak_pointer (&self->page, page);
    cc_panel_push_subpage (CC_PANEL (self), ADW_NAVIGATION_PAGE (page));
}

static gboolean
rows_match (CcRgbPanel *self, JsonArray *devices)
{
    guint i;

    if (self->device_rows->len != json_array_get_length (devices))
        return FALSE;

    for (i = 0; i < self->device_rows->len; i++) {
        if (GPOINTER_TO_UINT (g_object_get_data (self->device_rows->pdata[i], "device-index")) !=
            json_object_get_int_member (json_array_get_object_element (devices, i), "index"))
            return FALSE;
    }

    return TRUE;
}

static void
update_devices (CcRgbPanel *self, JsonArray *devices)
{
    guint i;

    if (!rows_match (self, devices)) {
        /* a device came or went (a Bluetooth keyboard connected ...): an open device page may now point at
         * another device */
        if (self->page != NULL)
            gtk_widget_activate_action (GTK_WIDGET (self->page), "navigation.pop", NULL);

        for (i = 0; i < self->device_rows->len; i++)
            adw_preferences_group_remove (self->devices_group, self->device_rows->pdata[i]);
        g_ptr_array_set_size (self->device_rows, 0);

        for (i = 0; i < json_array_get_length (devices); i++) {
            JsonObject *device = json_array_get_object_element (devices, i);
            AdwActionRow *row = ADW_ACTION_ROW (adw_action_row_new ());
            CcColorSwatch *swatch = cc_color_swatch_new (16);
            GtkWidget *icon = gtk_image_new_from_icon_name (
                cc_rgb_device_icon (json_object_get_string_member_with_default (device, "type", NULL)));

            g_object_set_data (G_OBJECT (row), "device-index", GUINT_TO_POINTER ((guint) json_object_get_int_member (device, "index")));
            g_object_set_data (G_OBJECT (row), "swatch", swatch);
            gtk_widget_add_css_class (icon, "dim-label");
            adw_action_row_add_prefix (row, icon);
            gtk_widget_set_valign (GTK_WIDGET (swatch), GTK_ALIGN_CENTER);
            adw_action_row_add_suffix (row, GTK_WIDGET (swatch));
            adw_action_row_add_suffix (row, gtk_image_new_from_icon_name ("go-next-symbolic"));
            gtk_list_box_row_set_activatable (GTK_LIST_BOX_ROW (row), TRUE);
            g_signal_connect (row, "activated", G_CALLBACK (device_row_activated_cb), self);
            adw_preferences_group_add (self->devices_group, GTK_WIDGET (row));
            g_ptr_array_add (self->device_rows, row);
        }
    }

    for (i = 0; i < self->device_rows->len; i++) {
        JsonObject *device = json_array_get_object_element (devices, i);
        AdwActionRow *row = self->device_rows->pdata[i];
        CcColorSwatch *swatch = g_object_get_data (G_OBJECT (row), "swatch");
        JsonObject *mode = active_mode (device);
        g_autofree char *title = device_title (self, device);
        g_autofree char *subtitle = NULL;
        GdkRGBA rgba;
        gboolean has_color = mode != NULL && (json_object_get_int_member_with_default (mode, "flags", 0) & CC_RGB_HAS_COLOR) &&
                             cc_rgb_parse_color (json_object_get_string_member_with_default (device, "color", NULL), &rgba);

        subtitle = g_strdup_printf ("%s · %s",
                                    cc_rgb_device_type_label (json_object_get_string_member_with_default (device, "type", NULL)),
                                    mode ? _(json_object_get_string_member (mode, "name")) : "—");
        adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), title);
        adw_action_row_set_subtitle (row, subtitle);
        gtk_widget_set_visible (GTK_WIDGET (swatch), has_color);
        if (has_color)
            cc_color_swatch_set_rgba (swatch, &rgba);

        if (self->page != NULL && cc_rgb_device_page_get_index (self->page) == json_object_get_int_member (device, "index"))
            cc_rgb_device_page_update (self->page, device);
    }
}

/* what all devices share: their color, effect and brightness */
static void
update_all_devices (CcRgbPanel *self, JsonObject *root, JsonArray *devices)
{
    const char *color = NULL, *effect = NULL;
    gboolean same_color = TRUE, same_effect = TRUE;
    double brightness_sum = 0;
    guint i, brightness_count = 0;
    GdkRGBA rgba;

    for (i = 0; i < json_array_get_length (devices); i++) {
        JsonObject *device = json_array_get_object_element (devices, i);
        const char *device_color = json_object_get_string_member_with_default (device, "color", NULL);
        const char *device_effect = json_object_get_string_member_with_default (device, "effect", NULL);
        JsonNode *brightness = json_object_get_member (device, "brightness");

        if (i == 0) {
            color = device_color;
            effect = device_effect;
        }
        same_color &= g_strcmp0 (color, device_color) == 0;
        same_effect &= g_strcmp0 (effect, device_effect) == 0;
        if (brightness != NULL && !JSON_NODE_HOLDS_NULL (brightness)) {
            brightness_sum += json_node_get_double (brightness);
            brightness_count++;
        }
    }

    adw_switch_row_set_active (self->lighting_row, !json_object_get_boolean_member_with_default (root, "off", FALSE));
    lighting_changed_cb (self);

    cc_color_palette_set_selected (self->all_palette, same_color && cc_rgb_parse_color (color, &rgba) ? &rgba : NULL);

    /* the effect last chosen for all devices, even where devices call it differently */
    if (json_object_get_string_member_with_default (root, "effect", NULL) != NULL)
        adw_toggle_group_set_active_name (self->effect_toggles, json_object_get_string_member (root, "effect"));
    else if (same_effect && effect != NULL)
        adw_toggle_group_set_active_name (self->effect_toggles, effect);
    else
        adw_toggle_group_set_active (self->effect_toggles, GTK_INVALID_LIST_POSITION);

    gtk_widget_set_visible (GTK_WIDGET (self->brightness_row), brightness_count > 0);
    if (brightness_count > 0 && self->brightness_timeout_id == 0)
        gtk_range_set_value (GTK_RANGE (self->brightness_scale), brightness_sum / brightness_count);
}

static void
update_profiles (CcRgbPanel *self, JsonObject *root)
{
    JsonArray *profiles = json_object_get_array_member (root, "profiles");
    const char *active = json_object_get_string_member_with_default (root, "profile", NULL);
    g_autoptr(GStrvBuilder) builder = g_strv_builder_new ();
    g_auto(GStrv) names = NULL;
    guint i, selected = 0;

    for (i = 0; profiles != NULL && i < json_array_get_length (profiles); i++)
        g_strv_builder_add (builder, json_array_get_string_element (profiles, i));
    names = g_strv_builder_end (builder);

    if (self->profiles == NULL || !g_strv_equal ((const char * const *) self->profiles, (const char * const *) names)) {
        g_autoptr(GtkStringList) labels = gtk_string_list_new (NULL);

        gtk_string_list_append (labels, _("Custom"));
        for (i = 0; names[i] != NULL; i++)
            gtk_string_list_append (labels, names[i]);
        adw_combo_row_set_model (self->profile_row, G_LIST_MODEL (labels));
        g_strfreev (self->profiles);
        self->profiles = g_steal_pointer (&names);
    }

    for (i = 0; active != NULL && self->profiles[i] != NULL; i++) {
        if (g_str_equal (self->profiles[i], active))
            selected = i + 1;
    }
    adw_combo_row_set_selected (self->profile_row, selected);
    gtk_widget_set_visible (GTK_WIDGET (self->profile_group), self->profiles[0] != NULL);
}

static void
get_state_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(GVariant) reply = NULL;
    g_autoptr(GError) error = NULL;
    g_autoptr(JsonParser) parser = json_parser_new ();
    g_autoptr(CcRgbPanel) self = user_data;
    JsonObject *root;
    JsonArray *devices;
    const char *json;

    self->refreshing = FALSE;
    reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, &error);
    if (reply == NULL) {
        g_dbus_error_strip_remote_error (error);
        adw_status_page_set_description (self->unavailable_page, error->message);
        adw_view_stack_set_visible_child_name (self->stack, "unavailable");
        return;
    }

    g_variant_get (reply, "(&s)", &json);
    if (!json_parser_load_from_data (parser, json, -1, NULL) || !JSON_NODE_HOLDS_OBJECT (json_parser_get_root (parser)))
        return;

    g_clear_pointer (&self->state, json_node_unref);
    self->state = json_node_ref (json_parser_get_root (parser));
    root = json_node_get_object (self->state);
    devices = json_object_get_array_member (root, "devices");

    if (!json_object_get_boolean_member_with_default (root, "connected", FALSE)) {
        adw_status_page_set_description (self->unavailable_page, _("The RGB server is not running."));
        adw_view_stack_set_visible_child_name (self->stack, "unavailable");
        return;
    }
    if (devices == NULL || json_array_get_length (devices) == 0) {
        adw_status_page_set_description (self->unavailable_page, _("No device with RGB lighting was found."));
        adw_view_stack_set_visible_child_name (self->stack, "unavailable");
        return;
    }

    self->updating = TRUE;
    update_all_devices (self, root, devices);
    update_devices (self, devices);
    update_profiles (self, root);
    self->updating = FALSE;
    adw_view_stack_set_visible_child_name (self->stack, "devices");
}

static void
refresh (CcRgbPanel *self)
{
    if (self->bus == NULL || self->refreshing)
        return;

    self->refreshing = TRUE;
    cc_rgb_call (self->bus, "GetState", NULL, get_state_cb, g_object_ref (self));
}

static void
devices_changed_cb (GDBusConnection *bus, const char *sender, const char *path, const char *interface,
                    const char *signal, GVariant *parameters, gpointer user_data)
{
    refresh (CC_RGB_PANEL (user_data));
}

static void
bus_ready_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(GError) error = NULL;
    GDBusConnection *bus = g_bus_get_finish (result, &error);
    CcRgbPanel *self;

    if (bus == NULL) {
        if (!g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED))
            g_warning ("Could not connect to the session bus: %s", error->message);
        return;
    }

    self = CC_RGB_PANEL (user_data);
    self->bus = bus;
    self->devices_changed_id = g_dbus_connection_signal_subscribe (bus, CC_RGB_BUS_NAME, CC_RGB_INTERFACE, "DevicesChanged",
                                                                   CC_RGB_OBJECT_PATH, NULL, G_DBUS_SIGNAL_FLAGS_NONE,
                                                                   devices_changed_cb, self, NULL);
    refresh (self);
}

static char *
format_percent (GtkScale *scale, double value, gpointer user_data)
{
    return g_strdup_printf ("%.0f %%", value);
}

static void
cc_rgb_panel_dispose (GObject *object)
{
    CcRgbPanel *self = CC_RGB_PANEL (object);

    g_clear_handle_id (&self->brightness_timeout_id, g_source_remove);
    g_clear_weak_pointer (&self->page);
    if (self->bus != NULL && self->devices_changed_id != 0)
        g_dbus_connection_signal_unsubscribe (self->bus, self->devices_changed_id);
    self->devices_changed_id = 0;
    g_clear_object (&self->bus);
    g_clear_pointer (&self->state, json_node_unref);
    g_clear_pointer (&self->device_rows, g_ptr_array_unref);
    g_clear_pointer (&self->profiles, g_strfreev);

    G_OBJECT_CLASS (cc_rgb_panel_parent_class)->dispose (object);
}

static void
cc_rgb_panel_class_init (CcRgbPanelClass *klass)
{
    GObjectClass *object_class = G_OBJECT_CLASS (klass);
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    object_class->dispose = cc_rgb_panel_dispose;

    g_type_ensure (CC_TYPE_COLOR_PALETTE);

    gtk_widget_class_set_template_from_resource (widget_class, "/org/gnome/control-center/rgb/cc-rgb-panel.ui");
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, toasts);
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, stack);
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, lighting_row);
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, palette_row);
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, all_palette);
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, effect_row);
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, effect_toggles);
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, brightness_row);
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, brightness_scale);
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, devices_group);
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, profile_group);
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, profile_row);
    gtk_widget_class_bind_template_child (widget_class, CcRgbPanel, unavailable_page);
    gtk_widget_class_bind_template_callback (widget_class, lighting_changed_cb);
    gtk_widget_class_bind_template_callback (widget_class, all_color_cb);
    gtk_widget_class_bind_template_callback (widget_class, effect_changed_cb);
    gtk_widget_class_bind_template_callback (widget_class, brightness_changed_cb);
    gtk_widget_class_bind_template_callback (widget_class, profile_changed_cb);
    gtk_widget_class_bind_template_callback (widget_class, retry_cb);
}

static void
cc_rgb_panel_init (CcRgbPanel *self)
{
    g_resources_register (cc_rgb_get_resource ());

    /* the template sets values before there is anything to change */
    self->updating = TRUE;
    gtk_widget_init_template (GTK_WIDGET (self));
    adw_toggle_group_set_active (self->effect_toggles, GTK_INVALID_LIST_POSITION);
    gtk_scale_set_format_value_func (self->brightness_scale, format_percent, NULL, NULL);
    self->updating = FALSE;

    self->device_rows = g_ptr_array_new ();
    g_bus_get (G_BUS_TYPE_SESSION, cc_panel_get_cancellable (CC_PANEL (self)), bus_ready_cb, self);
}
