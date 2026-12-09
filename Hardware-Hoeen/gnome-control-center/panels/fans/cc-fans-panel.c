/* cc-fans-panel.c
 *
 * Fans: processor, graphics card and mainboard temperatures with their history, a profile for all fans,
 * the mainboard and graphics card fans with their speed, and the other temperatures. Everything comes
 * from the Hoeen fan service (hoeen-fand) on the system bus. Each fan opens a page with its settings.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <glib/gi18n.h>
#include <json-glib/json-glib.h>
#include <math.h>
#include <string.h>

#include "cc-fan-page.h"
#include "cc-fans-panel.h"
#include "cc-fans-resources.h"
#include "cc-sparkline.h"

#define REFRESH_SECONDS 1
/* after choosing a profile, the fans are set one after the other; wait before showing "custom" */
#define PROFILE_GRACE_USEC (3 * G_USEC_PER_SEC)

typedef struct {
    char *sensor_id;
    GtkWidget *card;
    GtkLabel *value;
    GtkLabel *caption;
    CcSparkline *history;
} Tile;

struct _CcFansPanel {
    CcPanel parent_instance;

    AdwToastOverlay *toasts;
    AdwViewStack *stack;
    GtkBox *overview_box;
    AdwPreferencesGroup *profile_group;
    AdwToggleGroup *profile_toggles;
    AdwPreferencesGroup *fans_group;
    GtkFlowBox *sensors_box;

    GDBusConnection *bus;
    guint refresh_id;
    gboolean refreshing;
    gboolean updating;
    gboolean history_wanted;
    gint64 profile_set_at;
    JsonNode *state;

    Tile tiles[3];
    GPtrArray *fan_rows;
    GPtrArray *sensor_tiles;
    CcFanPage *page;
};

CC_PANEL_REGISTER (CcFansPanel, cc_fans_panel)

static void request_history (CcFansPanel *self);

enum { TILE_CPU, TILE_GPU, TILE_BOARD };

static JsonArray *
get_array (CcFansPanel *self, const char *member)
{
    JsonObject *root = self->state ? json_node_get_object (self->state) : NULL;

    return root ? json_object_get_array_member (root, member) : NULL;
}

static JsonObject *
find_fan (CcFansPanel *self, const char *id)
{
    JsonArray *fans = get_array (self, "fans");
    guint i;

    for (i = 0; fans != NULL && i < json_array_get_length (fans); i++) {
        JsonObject *fan = json_array_get_object_element (fans, i);

        if (g_strcmp0 (json_object_get_string_member_with_default (fan, "id", NULL), id) == 0)
            return fan;
    }

    return NULL;
}

static double
get_double (JsonObject *object, const char *member)
{
    JsonNode *node = object ? json_object_get_member (object, member) : NULL;

    if (node == NULL || JSON_NODE_HOLDS_NULL (node))
        return NAN;

    return json_node_get_double (node);
}

static gboolean
is_gpu (JsonObject *fan)
{
    return g_strcmp0 (json_object_get_string_member_with_default (fan, "kind", ""), "nvml") == 0;
}

/* ---------- profiles ---------- */

static const char *
profile_description (const char *profile)
{
    if (profile == NULL)
        return _("Custom: each fan has its own setting below.");
    if (g_str_equal (profile, "auto"))
        return _("The BIOS and the graphics driver control the fans.");
    if (g_str_equal (profile, "silent"))
        return _("Quiet until the processor or the graphics card get warm.");
    if (g_str_equal (profile, "balanced"))
        return _("A balance between noise and temperatures.");
    if (g_str_equal (profile, "performance"))
        return _("The fans run faster to keep temperatures low.");
    return _("All fans run at full speed.");
}

static gboolean
matches_preset (JsonObject *settings, const CcFanPreset *preset)
{
    JsonArray *points = json_object_get_array_member (settings, "points");
    guint i;

    if (points == NULL || json_array_get_length (points) != G_N_ELEMENTS (preset->temps))
        return FALSE;

    for (i = 0; i < G_N_ELEMENTS (preset->temps); i++) {
        JsonArray *point = json_array_get_array_element (points, i);

        if (json_array_get_double_element (point, 0) != preset->temps[i] ||
            json_array_get_double_element (point, 1) != preset->percents[i])
            return FALSE;
    }

    return TRUE;
}

/* the profile all fans follow, or NULL if they are set one by one */
static const char *
current_profile (JsonArray *fans)
{
    const char *candidates[] = { "auto", "full", "silent", "balanced", "performance" };
    guint c, i;

    for (c = 0; c < G_N_ELEMENTS (candidates); c++) {
        gboolean all = fans != NULL && json_array_get_length (fans) > 0;

        for (i = 0; all && i < json_array_get_length (fans); i++) {
            JsonObject *settings = json_object_get_object_member (json_array_get_object_element (fans, i), "settings");
            const char *mode = json_object_get_string_member_with_default (settings, "mode", "auto");

            if (g_str_equal (candidates[c], "auto"))
                all = g_str_equal (mode, "auto");
            else if (g_str_equal (candidates[c], "full"))
                all = g_str_equal (mode, "fixed") && json_object_get_int_member_with_default (settings, "percent", 0) == 100;
            else
                all = g_str_equal (mode, "curve") && matches_preset (settings, &cc_fan_presets[c - 2]);
        }
        if (all)
            return candidates[c];
    }

    return NULL;
}

static void
set_fan_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(CcFansPanel) self = user_data;
    g_autoptr(GVariant) reply = NULL;
    g_autoptr(GError) error = NULL;

    reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, &error);
    if (reply == NULL) {
        g_autofree char *message = NULL;

        g_dbus_error_strip_remote_error (error);
        message = g_strdup_printf (_("Could not change the fan: %s"), error->message);
        adw_toast_overlay_add_toast (self->toasts, adw_toast_new (message));
    }
}

static void
profile_changed_cb (CcFansPanel *self)
{
    const char *profile = adw_toggle_group_get_active_name (self->profile_toggles);
    JsonArray *fans = get_array (self, "fans");
    guint i, p;

    if (self->updating || profile == NULL || fans == NULL || self->bus == NULL)
        return;

    self->profile_set_at = g_get_monotonic_time ();
    adw_preferences_group_set_description (self->profile_group, profile_description (profile));

    for (i = 0; i < json_array_get_length (fans); i++) {
        JsonObject *fan = json_array_get_object_element (fans, i);
        g_autoptr(JsonBuilder) builder = json_builder_new ();
        g_autoptr(JsonNode) root = NULL;
        g_autofree char *json = NULL;

        json_builder_begin_object (builder);
        json_builder_set_member_name (builder, "mode");
        if (g_str_equal (profile, "auto")) {
            json_builder_add_string_value (builder, "auto");
        } else if (g_str_equal (profile, "full")) {
            json_builder_add_string_value (builder, "fixed");
            json_builder_set_member_name (builder, "percent");
            json_builder_add_int_value (builder, 100);
        } else {
            json_builder_add_string_value (builder, "curve");
            json_builder_set_member_name (builder, "sensor");
            json_builder_add_string_value (builder, is_gpu (fan) ? "gpu" : "cpu");
            for (p = 0; p < G_N_ELEMENTS (cc_fan_presets); p++) {
                if (g_str_equal (profile, cc_fan_presets[p].name))
                    cc_fans_add_preset (builder, &cc_fan_presets[p]);
            }
        }
        json_builder_end_object (builder);
        root = json_builder_get_root (builder);
        json = json_to_string (root, FALSE);

        g_dbus_connection_call (self->bus, CC_FANS_BUS_NAME, CC_FANS_OBJECT_PATH, CC_FANS_INTERFACE, "SetFan",
                                g_variant_new ("(ss)", json_object_get_string_member (fan, "id"), json), NULL,
                                G_DBUS_CALL_FLAGS_ALLOW_INTERACTIVE_AUTHORIZATION, -1, NULL,
                                set_fan_cb, g_object_ref (self));
    }
}

/* ---------- overview tiles ---------- */

static void
build_tile (CcFansPanel *self, Tile *tile, const char *title, double range_max)
{
    GtkWidget *header = gtk_box_new (GTK_ORIENTATION_VERTICAL, 2);
    GtkWidget *title_label = gtk_label_new (title);

    tile->card = gtk_box_new (GTK_ORIENTATION_VERTICAL, 6);
    gtk_widget_add_css_class (tile->card, "card");

    gtk_widget_add_css_class (title_label, "caption-heading");
    gtk_widget_add_css_class (title_label, "dim-label");
    gtk_label_set_xalign (GTK_LABEL (title_label), 0);

    tile->value = GTK_LABEL (gtk_label_new ("—"));
    gtk_widget_add_css_class (GTK_WIDGET (tile->value), "title-1");
    gtk_widget_add_css_class (GTK_WIDGET (tile->value), "numeric");
    gtk_label_set_xalign (tile->value, 0);

    tile->caption = GTK_LABEL (gtk_label_new (NULL));
    gtk_widget_add_css_class (GTK_WIDGET (tile->caption), "caption");
    gtk_widget_add_css_class (GTK_WIDGET (tile->caption), "dim-label");
    gtk_label_set_xalign (tile->caption, 0);
    gtk_label_set_ellipsize (tile->caption, PANGO_ELLIPSIZE_END);

    gtk_widget_set_margin_top (header, 14);
    gtk_widget_set_margin_start (header, 16);
    gtk_widget_set_margin_end (header, 16);
    gtk_box_append (GTK_BOX (header), title_label);
    gtk_box_append (GTK_BOX (header), GTK_WIDGET (tile->value));
    gtk_box_append (GTK_BOX (header), GTK_WIDGET (tile->caption));

    tile->history = cc_sparkline_new ();
    cc_sparkline_set_range (tile->history, 30, range_max);
    gtk_widget_set_margin_start (GTK_WIDGET (tile->history), 16);
    gtk_widget_set_margin_end (GTK_WIDGET (tile->history), 16);
    gtk_widget_set_margin_bottom (GTK_WIDGET (tile->history), 14);

    gtk_box_append (GTK_BOX (tile->card), header);
    gtk_box_append (GTK_BOX (tile->card), GTK_WIDGET (tile->history));
    gtk_box_append (self->overview_box, tile->card);
}

static void
set_tile (Tile *tile, JsonObject *sensor, const char *caption)
{
    double temp = get_double (sensor, "temp");
    g_autofree char *text = isnan (temp) ? g_strdup ("—") : g_strdup_printf ("%.0f °C", temp);

    g_free (tile->sensor_id);
    tile->sensor_id = sensor ? g_strdup (json_object_get_string_member (sensor, "id")) : NULL;

    gtk_widget_set_visible (tile->card, sensor != NULL);
    gtk_label_set_text (tile->value, text);
    gtk_label_set_text (tile->caption, caption ? caption : "");
    cc_sparkline_add_value (tile->history, temp);
}

static gboolean
is_board_sensor (const char *id)
{
    return id != NULL && strchr (id, '/') != NULL && !g_str_has_prefix (id, "jc42") && !g_str_has_prefix (id, "nvme");
}

static void
update_overview (CcFansPanel *self)
{
    JsonArray *sensors = get_array (self, "sensors");
    JsonObject *board = NULL;
    g_autofree char *board_label = NULL;
    guint i;

    set_tile (&self->tiles[TILE_CPU], cc_fans_find_sensor (sensors, "cpu"), NULL);
    set_tile (&self->tiles[TILE_GPU], cc_fans_find_sensor (sensors, "gpu"), NULL);

    /* the mainboard shows its voltage regulators, or else its warmest sensor */
    for (i = 0; sensors != NULL && i < json_array_get_length (sensors); i++) {
        JsonObject *sensor = json_array_get_object_element (sensors, i);
        const char *id = json_object_get_string_member_with_default (sensor, "id", NULL);
        const char *label = json_object_get_string_member_with_default (sensor, "label", "");

        if (!is_board_sensor (id))
            continue;
        if (g_str_equal (label, "Voltage Regulators")) {
            board = sensor;
            break;
        }
        if (board == NULL || get_double (sensor, "temp") > get_double (board, "temp"))
            board = sensor;
    }
    if (board != NULL)
        board_label = cc_fans_translate_label (json_object_get_string_member_with_default (board, "label", ""));
    set_tile (&self->tiles[TILE_BOARD], board, board_label);
}

/* ---------- fans ---------- */

static char *
fan_mode_text (JsonObject *fan, JsonArray *sensors)
{
    JsonObject *settings = json_object_get_object_member (fan, "settings");
    const char *mode = json_object_get_string_member_with_default (settings, "mode", "auto");

    if (json_object_get_string_member_with_default (fan, "error", NULL) != NULL)
        return g_strdup (_("Control failed"));

    if (g_str_equal (mode, "fixed"))
        return g_strdup_printf (_("Fixed at %d %%"), (int) json_object_get_int_member_with_default (settings, "percent", 0));

    if (g_str_equal (mode, "curve")) {
        JsonObject *sensor = cc_fans_find_sensor (sensors, json_object_get_string_member_with_default (settings, "sensor", NULL));
        g_autofree char *label = cc_fans_translate_label (sensor ? json_object_get_string_member_with_default (sensor, "label", "") : "");

        return g_strdup_printf (_("Curve following %s"), label);
    }

    return g_strdup (is_gpu (fan) ? _("Controlled by the graphics driver") : _("Controlled by the BIOS"));
}

static void
fan_row_activated_cb (AdwActionRow *row, CcFansPanel *self)
{
    JsonObject *fan = find_fan (self, g_object_get_data (G_OBJECT (row), "fan-id"));
    CcFanPage *page;

    if (fan == NULL || self->bus == NULL)
        return;

    page = cc_fan_page_new (self->bus, fan, get_array (self, "sensors"));
    g_set_weak_pointer (&self->page, page);
    cc_panel_push_subpage (CC_PANEL (self), ADW_NAVIGATION_PAGE (page));
    request_history (self);
}

static gboolean
same_fan_ids (GPtrArray *rows, JsonArray *items)
{
    guint i;

    if (items == NULL || rows->len != json_array_get_length (items))
        return FALSE;

    for (i = 0; i < rows->len; i++) {
        if (g_strcmp0 (g_object_get_data (G_OBJECT (rows->pdata[i]), "fan-id"),
                       json_object_get_string_member_with_default (json_array_get_object_element (items, i), "id", NULL)) != 0)
            return FALSE;
    }

    return TRUE;
}

static void
update_fans (CcFansPanel *self)
{
    JsonObject *root = json_node_get_object (self->state);
    JsonArray *fans = get_array (self, "fans");
    JsonArray *sensors = get_array (self, "sensors");
    JsonObject *emergency = json_object_get_object_member (root, "emergency");
    guint i;

    if (emergency != NULL) {
        g_autofree char *description = g_strdup_printf (
            _("Fans with a fixed speed or a curve run at full speed when the processor reaches %d °C or the graphics card %d °C."),
            (int) json_object_get_int_member_with_default (emergency, "cpu", 90),
            (int) json_object_get_int_member_with_default (emergency, "gpu", 88));
        adw_preferences_group_set_description (self->fans_group, description);
    }

    if (!same_fan_ids (self->fan_rows, fans)) {
        for (i = 0; i < self->fan_rows->len; i++)
            adw_preferences_group_remove (self->fans_group, self->fan_rows->pdata[i]);
        g_ptr_array_set_size (self->fan_rows, 0);

        for (i = 0; fans != NULL && i < json_array_get_length (fans); i++) {
            JsonObject *fan = json_array_get_object_element (fans, i);
            AdwActionRow *row = ADW_ACTION_ROW (adw_action_row_new ());
            GtkWidget *speed = gtk_label_new (NULL);
            GtkWidget *level = gtk_level_bar_new_for_interval (0, 1);

            g_object_set_data_full (G_OBJECT (row), "fan-id", g_strdup (json_object_get_string_member (fan, "id")), g_free);
            g_object_set_data (G_OBJECT (row), "speed", speed);
            g_object_set_data (G_OBJECT (row), "level", level);

            adw_action_row_add_prefix (row, gtk_image_new_from_icon_name (
                is_gpu (fan) ? "video-display-symbolic" : "org.gnome.Settings-fans-symbolic"));

            gtk_widget_add_css_class (speed, "numeric");
            gtk_widget_add_css_class (speed, "dim-label");
            gtk_label_set_xalign (GTK_LABEL (speed), 1);
            gtk_label_set_width_chars (GTK_LABEL (speed), 9);
            adw_action_row_add_suffix (row, speed);

            gtk_level_bar_remove_offset_value (GTK_LEVEL_BAR (level), GTK_LEVEL_BAR_OFFSET_LOW);
            gtk_level_bar_remove_offset_value (GTK_LEVEL_BAR (level), GTK_LEVEL_BAR_OFFSET_HIGH);
            gtk_level_bar_remove_offset_value (GTK_LEVEL_BAR (level), GTK_LEVEL_BAR_OFFSET_FULL);
            gtk_widget_set_size_request (level, 72, -1);
            gtk_widget_set_valign (level, GTK_ALIGN_CENTER);
            adw_action_row_add_suffix (row, level);

            adw_action_row_add_suffix (row, gtk_image_new_from_icon_name ("go-next-symbolic"));
            gtk_list_box_row_set_activatable (GTK_LIST_BOX_ROW (row), TRUE);
            g_signal_connect (row, "activated", G_CALLBACK (fan_row_activated_cb), self);
            adw_preferences_group_add (self->fans_group, GTK_WIDGET (row));
            g_ptr_array_add (self->fan_rows, row);
        }
    }

    for (i = 0; i < self->fan_rows->len; i++) {
        JsonObject *fan = json_array_get_object_element (fans, i);
        AdwActionRow *row = self->fan_rows->pdata[i];
        g_autofree char *name = cc_fans_get_fan_name (fan);
        g_autofree char *mode = fan_mode_text (fan, sensors);
        g_autofree char *speed = NULL;
        double rpm = get_double (fan, "rpm");
        double percent = get_double (fan, "percent");

        if (!isnan (rpm))
            speed = rpm > 0 ? g_strdup_printf (_("%.0f RPM"), rpm) : g_strdup (_("Stopped"));
        else if (!isnan (percent))
            speed = g_strdup_printf ("%.0f %%", percent);

        adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), name);
        adw_action_row_set_subtitle (row, mode);
        gtk_label_set_text (g_object_get_data (G_OBJECT (row), "speed"), speed ? speed : "");
        gtk_level_bar_set_value (g_object_get_data (G_OBJECT (row), "level"), isnan (percent) ? 0 : CLAMP (percent / 100, 0, 1));

        if (self->page != NULL && g_strcmp0 (cc_fan_page_get_fan_id (self->page), json_object_get_string_member (fan, "id")) == 0)
            cc_fan_page_update (self->page, fan, sensors);
    }

    /* the profile the fans follow, unless one was just chosen and is still being applied */
    if (g_get_monotonic_time () - self->profile_set_at > PROFILE_GRACE_USEC) {
        const char *profile = current_profile (fans);

        self->updating = TRUE;
        if (profile != NULL)
            adw_toggle_group_set_active_name (self->profile_toggles, profile);
        else
            adw_toggle_group_set_active (self->profile_toggles, GTK_INVALID_LIST_POSITION);
        self->updating = FALSE;
        adw_preferences_group_set_description (self->profile_group, profile_description (profile));
    }
}

/* ---------- other temperatures ---------- */

static void
update_sensors (CcFansPanel *self)
{
    JsonArray *sensors = get_array (self, "sensors");
    g_autoptr(GPtrArray) shown = g_ptr_array_new ();
    gboolean same;
    guint i;

    /* processor and graphics card are in the overview */
    for (i = 0; sensors != NULL && i < json_array_get_length (sensors); i++) {
        JsonObject *sensor = json_array_get_object_element (sensors, i);
        const char *id = json_object_get_string_member_with_default (sensor, "id", "");

        if (!g_str_equal (id, "cpu") && !g_str_equal (id, "gpu"))
            g_ptr_array_add (shown, sensor);
    }

    same = shown->len == self->sensor_tiles->len;
    for (i = 0; same && i < shown->len; i++)
        same = g_strcmp0 (g_object_get_data (self->sensor_tiles->pdata[i], "sensor-id"),
                          json_object_get_string_member (shown->pdata[i], "id")) == 0;

    if (!same) {
        gtk_flow_box_remove_all (self->sensors_box);
        g_ptr_array_set_size (self->sensor_tiles, 0);
        for (i = 0; i < shown->len; i++) {
            JsonObject *sensor = shown->pdata[i];
            g_autofree char *title = cc_fans_translate_label (json_object_get_string_member_with_default (sensor, "label", ""));
            GtkWidget *card = gtk_box_new (GTK_ORIENTATION_VERTICAL, 2);
            GtkWidget *title_label = gtk_label_new (title);
            GtkWidget *value = gtk_label_new ("—");

            gtk_widget_add_css_class (card, "card");
            gtk_widget_add_css_class (title_label, "caption");
            gtk_widget_add_css_class (title_label, "dim-label");
            gtk_label_set_xalign (GTK_LABEL (title_label), 0);
            gtk_label_set_ellipsize (GTK_LABEL (title_label), PANGO_ELLIPSIZE_END);
            gtk_widget_add_css_class (value, "title-3");
            gtk_widget_add_css_class (value, "numeric");
            gtk_label_set_xalign (GTK_LABEL (value), 0);
            gtk_widget_set_margin_top (title_label, 10);
            gtk_widget_set_margin_start (title_label, 14);
            gtk_widget_set_margin_end (title_label, 14);
            gtk_widget_set_margin_start (value, 14);
            gtk_widget_set_margin_end (value, 14);
            gtk_widget_set_margin_bottom (value, 10);
            gtk_box_append (GTK_BOX (card), title_label);
            gtk_box_append (GTK_BOX (card), value);

            g_object_set_data_full (G_OBJECT (card), "sensor-id", g_strdup (json_object_get_string_member (sensor, "id")), g_free);
            g_object_set_data (G_OBJECT (card), "value", value);
            gtk_flow_box_append (self->sensors_box, card);
            gtk_widget_set_focusable (gtk_widget_get_parent (card), FALSE);
            g_ptr_array_add (self->sensor_tiles, card);
        }
    }

    for (i = 0; i < shown->len; i++) {
        double temp = get_double (shown->pdata[i], "temp");
        g_autofree char *text = isnan (temp) ? g_strdup ("—") : g_strdup_printf ("%.0f °C", temp);

        gtk_label_set_text (g_object_get_data (self->sensor_tiles->pdata[i], "value"), text);
    }
}

/* ---------- history ---------- */

static void
get_history_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(CcFansPanel) self = user_data;
    g_autoptr(GVariant) reply = NULL;
    g_autoptr(JsonParser) parser = json_parser_new ();
    JsonObject *root, *sensors, *fans;
    const char *json;
    guint i;

    reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, NULL);
    if (reply == NULL)
        return;

    g_variant_get (reply, "(&s)", &json);
    if (!json_parser_load_from_data (parser, json, -1, NULL) || !JSON_NODE_HOLDS_OBJECT (json_parser_get_root (parser)))
        return;
    root = json_node_get_object (json_parser_get_root (parser));
    sensors = json_object_get_object_member (root, "sensors");
    fans = json_object_get_object_member (root, "fans");

    for (i = 0; sensors != NULL && i < G_N_ELEMENTS (self->tiles); i++) {
        if (self->tiles[i].sensor_id != NULL && json_object_has_member (sensors, self->tiles[i].sensor_id))
            cc_fans_set_sparkline (self->tiles[i].history, json_object_get_array_member (sensors, self->tiles[i].sensor_id));
    }

    if (fans != NULL && self->page != NULL && json_object_has_member (fans, cc_fan_page_get_fan_id (self->page)))
        cc_fan_page_set_history (self->page, json_object_get_array_member (fans, cc_fan_page_get_fan_id (self->page)));
}

static void
request_history (CcFansPanel *self)
{
    if (self->bus == NULL)
        return;

    g_dbus_connection_call (self->bus, CC_FANS_BUS_NAME, CC_FANS_OBJECT_PATH, CC_FANS_INTERFACE, "GetHistory",
                            NULL, G_VARIANT_TYPE ("(s)"), G_DBUS_CALL_FLAGS_NONE, -1, NULL,
                            get_history_cb, g_object_ref (self));
}

/* ---------- refreshing ---------- */

static void
get_state_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(GVariant) reply = NULL;
    g_autoptr(GError) error = NULL;
    g_autoptr(JsonParser) parser = NULL;
    CcFansPanel *self;
    const char *json;

    reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, &error);
    if (g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED))
        return;

    self = CC_FANS_PANEL (user_data);
    self->refreshing = FALSE;

    if (reply == NULL) {
        g_debug ("Fan service unavailable: %s", error->message);
        adw_view_stack_set_visible_child_name (self->stack, "unavailable");
        return;
    }

    g_variant_get (reply, "(&s)", &json);
    parser = json_parser_new ();
    if (!json_parser_load_from_data (parser, json, -1, &error) || !JSON_NODE_HOLDS_OBJECT (json_parser_get_root (parser))) {
        g_warning ("Invalid state from the fan service: %s", error ? error->message : "not an object");
        return;
    }

    g_clear_pointer (&self->state, json_node_unref);
    self->state = json_node_ref (json_parser_get_root (parser));

    update_overview (self);
    update_fans (self);
    update_sensors (self);
    adw_view_stack_set_visible_child_name (self->stack, "fans");
}

static gboolean
refresh_cb (gpointer user_data)
{
    CcFansPanel *self = user_data;

    if (self->bus == NULL || self->refreshing)
        return G_SOURCE_CONTINUE;

    self->refreshing = TRUE;
    g_dbus_connection_call (self->bus, CC_FANS_BUS_NAME, CC_FANS_OBJECT_PATH, CC_FANS_INTERFACE, "GetState",
                            NULL, G_VARIANT_TYPE ("(s)"), G_DBUS_CALL_FLAGS_NONE, -1,
                            cc_panel_get_cancellable (CC_PANEL (self)), get_state_cb, self);

    /* the charts start full: once the overview knows its sensors, take the service's history */
    if (self->history_wanted && self->tiles[TILE_CPU].sensor_id != NULL) {
        self->history_wanted = FALSE;
        request_history (self);
    }
    return G_SOURCE_CONTINUE;
}

static void
start_refresh (CcFansPanel *self)
{
    if (self->refresh_id != 0 || self->bus == NULL || !gtk_widget_get_mapped (GTK_WIDGET (self)))
        return;

    self->history_wanted = TRUE;
    refresh_cb (self);
    self->refresh_id = g_timeout_add_seconds (REFRESH_SECONDS, refresh_cb, self);
}

static void
stop_refresh (CcFansPanel *self)
{
    g_clear_handle_id (&self->refresh_id, g_source_remove);
}

static void
bus_ready_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(GError) error = NULL;
    GDBusConnection *bus = g_bus_get_finish (result, &error);
    CcFansPanel *self;

    if (bus == NULL) {
        if (!g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED)) {
            g_warning ("Could not connect to the system bus: %s", error->message);
            adw_view_stack_set_visible_child_name (CC_FANS_PANEL (user_data)->stack, "unavailable");
        }
        return;
    }

    self = CC_FANS_PANEL (user_data);
    self->bus = bus;
    start_refresh (self);
}

static void
cc_fans_panel_map (GtkWidget *widget)
{
    GTK_WIDGET_CLASS (cc_fans_panel_parent_class)->map (widget);
    start_refresh (CC_FANS_PANEL (widget));
}

static void
cc_fans_panel_unmap (GtkWidget *widget)
{
    stop_refresh (CC_FANS_PANEL (widget));
    GTK_WIDGET_CLASS (cc_fans_panel_parent_class)->unmap (widget);
}

static void
cc_fans_panel_dispose (GObject *object)
{
    CcFansPanel *self = CC_FANS_PANEL (object);

    stop_refresh (self);
    g_clear_weak_pointer (&self->page);
    g_clear_object (&self->bus);
    g_clear_pointer (&self->state, json_node_unref);
    g_clear_pointer (&self->fan_rows, g_ptr_array_unref);
    g_clear_pointer (&self->sensor_tiles, g_ptr_array_unref);
    for (guint i = 0; i < G_N_ELEMENTS (self->tiles); i++)
        g_clear_pointer (&self->tiles[i].sensor_id, g_free);

    G_OBJECT_CLASS (cc_fans_panel_parent_class)->dispose (object);
}

static void
cc_fans_panel_class_init (CcFansPanelClass *klass)
{
    GObjectClass *object_class = G_OBJECT_CLASS (klass);
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    object_class->dispose = cc_fans_panel_dispose;
    widget_class->map = cc_fans_panel_map;
    widget_class->unmap = cc_fans_panel_unmap;

    gtk_widget_class_set_template_from_resource (widget_class, "/org/gnome/control-center/fans/cc-fans-panel.ui");
    gtk_widget_class_bind_template_child (widget_class, CcFansPanel, toasts);
    gtk_widget_class_bind_template_child (widget_class, CcFansPanel, stack);
    gtk_widget_class_bind_template_child (widget_class, CcFansPanel, overview_box);
    gtk_widget_class_bind_template_child (widget_class, CcFansPanel, profile_group);
    gtk_widget_class_bind_template_child (widget_class, CcFansPanel, profile_toggles);
    gtk_widget_class_bind_template_child (widget_class, CcFansPanel, fans_group);
    gtk_widget_class_bind_template_child (widget_class, CcFansPanel, sensors_box);
    gtk_widget_class_bind_template_callback (widget_class, profile_changed_cb);
}

static void
cc_fans_panel_init (CcFansPanel *self)
{
    g_resources_register (cc_fans_get_resource ());

    self->updating = TRUE;
    gtk_widget_init_template (GTK_WIDGET (self));
    adw_toggle_group_set_active (self->profile_toggles, GTK_INVALID_LIST_POSITION);
    self->updating = FALSE;

    build_tile (self, &self->tiles[TILE_CPU], _("Processor"), 60);
    build_tile (self, &self->tiles[TILE_GPU], _("Graphics Card"), 60);
    build_tile (self, &self->tiles[TILE_BOARD], _("Mainboard"), 50);

    self->fan_rows = g_ptr_array_new ();
    self->sensor_tiles = g_ptr_array_new ();

    g_bus_get (G_BUS_TYPE_SYSTEM, cc_panel_get_cancellable (CC_PANEL (self)), bus_ready_cb, self);
}
