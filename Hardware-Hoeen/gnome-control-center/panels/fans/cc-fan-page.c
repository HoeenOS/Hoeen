/* cc-fan-page.c
 *
 * The settings of one fan: a live view of its speed, its mode (automatic, fixed speed or a curve),
 * the curve with presets, and its name.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <glib/gi18n.h>
#include <math.h>
#include <string.h>

#include "cc-fan-curve.h"
#include "cc-fan-page.h"
#include "cc-sparkline.h"

/* after a change made here, values coming back from the service are ignored for a moment */
#define EDIT_GRACE_USEC (2500 * G_TIME_SPAN_MILLISECOND)
#define SPEED_DELAY_MSEC 300

const CcFanPreset cc_fan_presets[3] = {
    { "silent", N_("Silent"), { 40, 60, 75, 85 }, { 20, 35, 60, 100 } },
    { "balanced", N_("Balanced"), { 35, 55, 70, 82 }, { 30, 45, 70, 100 } },
    { "performance", N_("Performance"), { 30, 50, 65, 75 }, { 45, 60, 85, 100 } },
};

static const char *const modes[] = { "auto", "fixed", "curve" };

struct _CcFanPage {
    AdwNavigationPage parent_instance;

    GDBusConnection *bus;
    char *fan_id;
    gboolean is_gpu;

    AdwToastOverlay *toasts;
    GtkLabel *speed_label;
    GtkLabel *detail_label;
    CcSparkline *history;
    AdwToggleGroup *mode_toggles;
    AdwActionRow *speed_row;
    GtkScale *speed_scale;
    AdwComboRow *sensor_row;
    AdwPreferencesGroup *curve_group;
    CcFanCurve *curve;
    AdwEntryRow *name_row;

    GStrv sensor_ids;
    gboolean loaded;
    gboolean updating;
    gint64 edited_at;
    guint speed_timeout_id;
};

G_DEFINE_FINAL_TYPE (CcFanPage, cc_fan_page, ADW_TYPE_NAVIGATION_PAGE)

/* names the service uses as they are */
static const char *const plain_labels[] G_GNUC_UNUSED = {
    N_("Processor"), N_("Graphics Card"), N_("CPU Fan"), N_("Memory"), N_("SSD"),
    N_("Chipset"), N_("CPU Socket"), N_("PCIe Slot"), N_("Voltage Regulators"),
};

char *
cc_fans_translate_label (const char *label)
{
    /* the service names things in English; numbered names keep their number */
    static const struct {
        const char *prefix;
        const char *format;
    } numbered[] = {
        { "Motherboard ", N_("Motherboard %s") },
        { "Memory ", N_("Memory %s") },
        { "System Fan ", N_("System Fan %s") },
        { "System ", N_("System %s") },
    };
    guint i;

    if (label == NULL)
        return g_strdup ("");

    for (i = 0; i < G_N_ELEMENTS (numbered); i++) {
        if (g_str_has_prefix (label, numbered[i].prefix))
            return g_strdup_printf (_(numbered[i].format), label + strlen (numbered[i].prefix));
    }

    return g_strdup (_(label));
}

char *
cc_fans_get_fan_name (JsonObject *fan)
{
    JsonObject *settings = json_object_get_object_member (fan, "settings");
    const char *name = settings ? json_object_get_string_member_with_default (settings, "name", NULL) : NULL;

    if (name != NULL && *name != '\0')
        return g_strdup (name);

    return cc_fans_translate_label (json_object_get_string_member_with_default (fan, "default_name", ""));
}

JsonObject *
cc_fans_find_sensor (JsonArray *sensors, const char *id)
{
    guint i;

    for (i = 0; sensors != NULL && id != NULL && i < json_array_get_length (sensors); i++) {
        JsonObject *sensor = json_array_get_object_element (sensors, i);

        if (g_strcmp0 (json_object_get_string_member_with_default (sensor, "id", NULL), id) == 0)
            return sensor;
    }

    return NULL;
}

void
cc_fans_add_preset (JsonBuilder *builder, const CcFanPreset *preset)
{
    guint i;

    json_builder_set_member_name (builder, "points");
    json_builder_begin_array (builder);
    for (i = 0; i < G_N_ELEMENTS (preset->temps); i++) {
        json_builder_begin_array (builder);
        json_builder_add_int_value (builder, (gint64) preset->temps[i]);
        json_builder_add_int_value (builder, (gint64) preset->percents[i]);
        json_builder_end_array (builder);
    }
    json_builder_end_array (builder);
}

static double
get_double (JsonObject *object, const char *member)
{
    JsonNode *node = object ? json_object_get_member (object, member) : NULL;

    if (node == NULL || JSON_NODE_HOLDS_NULL (node))
        return NAN;

    return json_node_get_double (node);
}

/* ---------- talking to the service ---------- */

static void
set_fan_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(CcFanPage) self = user_data;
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

static JsonBuilder *
begin_settings (void)
{
    JsonBuilder *builder = json_builder_new ();

    json_builder_begin_object (builder);
    return builder;
}

static void
send_settings (CcFanPage *self, JsonBuilder *builder)
{
    g_autoptr(JsonNode) root = NULL;
    g_autofree char *json = NULL;

    json_builder_end_object (builder);
    root = json_builder_get_root (builder);
    json = json_to_string (root, FALSE);

    self->edited_at = g_get_monotonic_time ();
    g_dbus_connection_call (self->bus, CC_FANS_BUS_NAME, CC_FANS_OBJECT_PATH, CC_FANS_INTERFACE, "SetFan",
                            g_variant_new ("(ss)", self->fan_id, json), NULL,
                            G_DBUS_CALL_FLAGS_ALLOW_INTERACTIVE_AUTHORIZATION, -1, NULL,
                            set_fan_cb, g_object_ref (self));
}

/* ---------- controls ---------- */

static guint
selected_mode (CcFanPage *self)
{
    const char *name = adw_toggle_group_get_active_name (self->mode_toggles);
    guint i;

    for (i = 0; name != NULL && i < G_N_ELEMENTS (modes); i++) {
        if (g_str_equal (name, modes[i]))
            return i;
    }

    return 0;
}

static void
update_visibility (CcFanPage *self)
{
    guint mode = selected_mode (self);

    gtk_widget_set_visible (GTK_WIDGET (self->speed_row), mode == 1);
    gtk_widget_set_visible (GTK_WIDGET (self->sensor_row), mode == 2);
    gtk_widget_set_visible (GTK_WIDGET (self->curve_group), mode == 2);
}

static void
mode_changed_cb (CcFanPage *self)
{
    g_autoptr(JsonBuilder) builder = NULL;

    update_visibility (self);
    if (self->updating)
        return;

    builder = begin_settings ();
    json_builder_set_member_name (builder, "mode");
    json_builder_add_string_value (builder, modes[selected_mode (self)]);
    send_settings (self, builder);
}

static gboolean
send_speed_cb (gpointer user_data)
{
    CcFanPage *self = user_data;
    g_autoptr(JsonBuilder) builder = begin_settings ();

    self->speed_timeout_id = 0;
    json_builder_set_member_name (builder, "percent");
    json_builder_add_int_value (builder, (gint64) round (gtk_range_get_value (GTK_RANGE (self->speed_scale))));
    send_settings (self, builder);
    return G_SOURCE_REMOVE;
}

static void
speed_changed_cb (CcFanPage *self)
{
    if (self->updating)
        return;

    self->edited_at = g_get_monotonic_time ();
    g_clear_handle_id (&self->speed_timeout_id, g_source_remove);
    self->speed_timeout_id = g_timeout_add (SPEED_DELAY_MSEC, send_speed_cb, self);
}

static void
sensor_changed_cb (CcFanPage *self)
{
    g_autoptr(JsonBuilder) builder = NULL;
    guint selected = adw_combo_row_get_selected (self->sensor_row);

    if (self->updating || self->sensor_ids == NULL || selected >= g_strv_length (self->sensor_ids))
        return;

    builder = begin_settings ();
    json_builder_set_member_name (builder, "sensor");
    json_builder_add_string_value (builder, self->sensor_ids[selected]);
    send_settings (self, builder);
}

static void
curve_changed_cb (CcFanPage *self)
{
    g_autoptr(JsonBuilder) builder = begin_settings ();
    double temps[CC_FAN_CURVE_MAX_POINTS], percents[CC_FAN_CURVE_MAX_POINTS];
    guint i, n = cc_fan_curve_get_points (self->curve, temps, percents);

    json_builder_set_member_name (builder, "points");
    json_builder_begin_array (builder);
    for (i = 0; i < n; i++) {
        json_builder_begin_array (builder);
        json_builder_add_int_value (builder, (gint64) temps[i]);
        json_builder_add_int_value (builder, (gint64) percents[i]);
        json_builder_end_array (builder);
    }
    json_builder_end_array (builder);
    send_settings (self, builder);
}

static void
preset_clicked_cb (GtkButton *button, CcFanPage *self)
{
    const CcFanPreset *preset = g_object_get_data (G_OBJECT (button), "preset");
    g_autoptr(JsonBuilder) builder = begin_settings ();

    cc_fan_curve_set_points (self->curve, preset->temps, preset->percents, G_N_ELEMENTS (preset->temps));
    cc_fans_add_preset (builder, preset);
    send_settings (self, builder);
}

static void
name_applied_cb (CcFanPage *self)
{
    g_autoptr(JsonBuilder) builder = begin_settings ();

    json_builder_set_member_name (builder, "name");
    json_builder_add_string_value (builder, gtk_editable_get_text (GTK_EDITABLE (self->name_row)));
    send_settings (self, builder);
}

/* ---------- filling in values from the service ---------- */

static void
update_sensor_model (CcFanPage *self, JsonArray *sensors)
{
    g_autoptr(GStrvBuilder) ids = g_strv_builder_new ();
    g_autoptr(GtkStringList) labels = gtk_string_list_new (NULL);
    g_auto(GStrv) new_ids = NULL;
    guint i;

    for (i = 0; sensors != NULL && i < json_array_get_length (sensors); i++) {
        JsonObject *sensor = json_array_get_object_element (sensors, i);
        g_autofree char *label = cc_fans_translate_label (json_object_get_string_member_with_default (sensor, "label", ""));

        g_strv_builder_add (ids, json_object_get_string_member_with_default (sensor, "id", ""));
        gtk_string_list_append (labels, label);
    }

    new_ids = g_strv_builder_end (ids);
    if (self->sensor_ids != NULL && g_strv_equal ((const char * const *) self->sensor_ids, (const char * const *) new_ids))
        return;

    g_strfreev (self->sensor_ids);
    self->sensor_ids = g_steal_pointer (&new_ids);
    adw_combo_row_set_model (self->sensor_row, G_LIST_MODEL (labels));
}

void
cc_fan_page_update (CcFanPage *self, JsonObject *fan, JsonArray *sensors)
{
    JsonObject *settings = json_object_get_object_member (fan, "settings");
    const char *mode = json_object_get_string_member_with_default (settings, "mode", "auto");
    const char *sensor_id = json_object_get_string_member_with_default (settings, "sensor", NULL);
    JsonObject *sensor = cc_fans_find_sensor (sensors, sensor_id);
    g_autofree char *name = cc_fans_get_fan_name (fan);
    g_autofree char *sensor_label = NULL;
    g_autofree char *speed = NULL;
    g_autofree char *detail = NULL;
    double rpm = get_double (fan, "rpm");
    double percent = get_double (fan, "percent");
    double temp = get_double (sensor, "temp");
    double min_percent = get_double (fan, "min_percent");
    gboolean settled = !self->loaded || g_get_monotonic_time () - self->edited_at > EDIT_GRACE_USEC;
    guint i;

    g_return_if_fail (CC_IS_FAN_PAGE (self));

    adw_navigation_page_set_title (ADW_NAVIGATION_PAGE (self), name);

    /* a new list selects its first sensor, which is not a choice made here */
    self->updating = TRUE;
    update_sensor_model (self, sensors);
    self->updating = FALSE;

    if (settled && !cc_fan_curve_is_dragging (self->curve) && self->speed_timeout_id == 0) {
        JsonArray *points = json_object_get_array_member (settings, "points");
        double temps[CC_FAN_CURVE_MAX_POINTS], percents[CC_FAN_CURVE_MAX_POINTS];
        guint n = points ? MIN (json_array_get_length (points), CC_FAN_CURVE_MAX_POINTS) : 0;

        self->updating = TRUE;

        if (!self->loaded)
            gtk_editable_set_text (GTK_EDITABLE (self->name_row), name);

        adw_toggle_group_set_active_name (self->mode_toggles, mode);

        /* the graphics driver does not go below its minimum */
        if (!isnan (min_percent)) {
            gtk_range_set_range (GTK_RANGE (self->speed_scale), MAX (min_percent, 0), 100);
            cc_fan_curve_set_min_percent (self->curve, min_percent);
        }
        gtk_range_set_value (GTK_RANGE (self->speed_scale),
                             (double) json_object_get_int_member_with_default (settings, "percent", 50));

        for (i = 0; self->sensor_ids != NULL && self->sensor_ids[i] != NULL; i++) {
            if (g_strcmp0 (self->sensor_ids[i], sensor_id) == 0)
                adw_combo_row_set_selected (self->sensor_row, i);
        }

        for (i = 0; i < n; i++) {
            JsonArray *point = json_array_get_array_element (points, i);

            temps[i] = json_array_get_double_element (point, 0);
            percents[i] = json_array_get_double_element (point, 1);
        }
        cc_fan_curve_set_points (self->curve, temps, percents, n);

        self->updating = FALSE;
        self->loaded = TRUE;
        update_visibility (self);
    }

    /* live values */
    if (!isnan (rpm))
        speed = rpm > 0 ? g_strdup_printf (_("%.0f RPM"), rpm) : g_strdup (_("Stopped"));
    else if (!isnan (percent))
        speed = g_strdup_printf ("%.0f %%", percent);
    else
        speed = g_strdup ("—");
    gtk_label_set_text (self->speed_label, speed);

    sensor_label = sensor ? cc_fans_translate_label (json_object_get_string_member_with_default (sensor, "label", "")) : NULL;
    if (!isnan (rpm) && !isnan (percent) && sensor_label && !isnan (temp))
        detail = g_strdup_printf (_("%.0f %% power · %s %.0f °C"), percent, sensor_label, temp);
    else if (!isnan (rpm) && !isnan (percent))
        detail = g_strdup_printf (_("%.0f %% power"), percent);
    else if (sensor_label && !isnan (temp))
        detail = g_strdup_printf ("%s %.0f °C", sensor_label, temp);
    gtk_label_set_text (self->detail_label, detail ? detail : "");

    cc_sparkline_add_value (self->history, !isnan (rpm) ? rpm : percent);
    cc_fan_curve_set_current (self->curve, temp, percent);
}

/* ---------- building the page ---------- */

static char *
format_percent (GtkScale *scale, double value, gpointer user_data)
{
    return g_strdup_printf ("%.0f %%", value);
}

/* the name field would take the focus and show its text selected */
static void
page_shown_cb (CcFanPage *self)
{
    gtk_widget_grab_focus (GTK_WIDGET (self->mode_toggles));
}

static GtkWidget *
build_hero (CcFanPage *self)
{
    GtkWidget *card = gtk_box_new (GTK_ORIENTATION_HORIZONTAL, 18);
    GtkWidget *text = gtk_box_new (GTK_ORIENTATION_VERTICAL, 2);

    gtk_widget_add_css_class (card, "card");
    gtk_widget_set_size_request (card, -1, 96);

    self->speed_label = GTK_LABEL (gtk_label_new ("—"));
    gtk_widget_add_css_class (GTK_WIDGET (self->speed_label), "title-1");
    gtk_widget_add_css_class (GTK_WIDGET (self->speed_label), "numeric");
    gtk_label_set_xalign (self->speed_label, 0);

    self->detail_label = GTK_LABEL (gtk_label_new (NULL));
    gtk_widget_add_css_class (GTK_WIDGET (self->detail_label), "dim-label");
    gtk_label_set_xalign (self->detail_label, 0);

    gtk_widget_set_valign (text, GTK_ALIGN_CENTER);
    gtk_widget_set_margin_start (text, 18);
    gtk_box_append (GTK_BOX (text), GTK_WIDGET (self->speed_label));
    gtk_box_append (GTK_BOX (text), GTK_WIDGET (self->detail_label));

    self->history = cc_sparkline_new ();
    cc_sparkline_set_range (self->history, 0, self->is_gpu ? 100 : 600);
    gtk_widget_set_hexpand (GTK_WIDGET (self->history), TRUE);
    gtk_widget_set_margin_top (GTK_WIDGET (self->history), 14);
    gtk_widget_set_margin_bottom (GTK_WIDGET (self->history), 14);
    gtk_widget_set_margin_end (GTK_WIDGET (self->history), 18);

    gtk_box_append (GTK_BOX (card), text);
    gtk_box_append (GTK_BOX (card), GTK_WIDGET (self->history));
    return card;
}

static GtkWidget *
build_mode_toggles (CcFanPage *self)
{
    const char *labels[] = {
        self->is_gpu ? C_("fan mode", "Driver") : C_("fan mode", "BIOS"),
        C_("fan mode", "Fixed"),
        C_("fan mode", "Curve"),
    };
    const char *tooltips[] = {
        self->is_gpu ? _("The graphics driver controls the fans") : _("The BIOS controls the fan"),
        _("A fixed speed"),
        _("The speed follows a temperature"),
    };
    guint i;

    self->mode_toggles = ADW_TOGGLE_GROUP (adw_toggle_group_new ());
    adw_toggle_group_set_homogeneous (self->mode_toggles, TRUE);
    gtk_widget_set_valign (GTK_WIDGET (self->mode_toggles), GTK_ALIGN_CENTER);
    for (i = 0; i < G_N_ELEMENTS (modes); i++) {
        AdwToggle *toggle = adw_toggle_new ();

        adw_toggle_set_name (toggle, modes[i]);
        adw_toggle_set_label (toggle, labels[i]);
        adw_toggle_set_tooltip (toggle, tooltips[i]);
        adw_toggle_group_add (self->mode_toggles, toggle);
    }
    g_signal_connect_swapped (self->mode_toggles, "notify::active-name", G_CALLBACK (mode_changed_cb), self);
    return GTK_WIDGET (self->mode_toggles);
}

static GtkWidget *
build_presets (CcFanPage *self)
{
    GtkWidget *box = gtk_box_new (GTK_ORIENTATION_HORIZONTAL, 0);
    guint i;

    gtk_widget_add_css_class (box, "linked");
    gtk_widget_set_valign (box, GTK_ALIGN_CENTER);
    for (i = 0; i < G_N_ELEMENTS (cc_fan_presets); i++) {
        GtkWidget *button = gtk_button_new_with_label (_(cc_fan_presets[i].label));

        gtk_widget_set_tooltip_text (button, _("Use this curve"));
        g_object_set_data (G_OBJECT (button), "preset", (gpointer) &cc_fan_presets[i]);
        g_signal_connect (button, "clicked", G_CALLBACK (preset_clicked_cb), self);
        gtk_box_append (GTK_BOX (box), button);
    }
    return box;
}

static void
cc_fan_page_dispose (GObject *object)
{
    CcFanPage *self = CC_FAN_PAGE (object);

    g_clear_handle_id (&self->speed_timeout_id, g_source_remove);
    g_clear_object (&self->bus);

    G_OBJECT_CLASS (cc_fan_page_parent_class)->dispose (object);
}

static void
cc_fan_page_finalize (GObject *object)
{
    CcFanPage *self = CC_FAN_PAGE (object);

    g_free (self->fan_id);
    g_strfreev (self->sensor_ids);

    G_OBJECT_CLASS (cc_fan_page_parent_class)->finalize (object);
}

static void
cc_fan_page_class_init (CcFanPageClass *klass)
{
    GObjectClass *object_class = G_OBJECT_CLASS (klass);

    object_class->dispose = cc_fan_page_dispose;
    object_class->finalize = cc_fan_page_finalize;
}

static void
cc_fan_page_init (CcFanPage *self)
{
}

CcFanPage *
cc_fan_page_new (GDBusConnection *bus, JsonObject *fan, JsonArray *sensors)
{
    CcFanPage *self = g_object_new (CC_TYPE_FAN_PAGE, "tag", "fan", NULL);
    AdwToolbarView *toolbar = ADW_TOOLBAR_VIEW (adw_toolbar_view_new ());
    AdwPreferencesPage *page = ADW_PREFERENCES_PAGE (adw_preferences_page_new ());
    AdwPreferencesGroup *group;
    GtkAdjustment *adjustment;

    self->bus = g_object_ref (bus);
    self->fan_id = g_strdup (json_object_get_string_member (fan, "id"));
    self->is_gpu = g_strcmp0 (json_object_get_string_member_with_default (fan, "kind", ""), "nvml") == 0;

    adw_toolbar_view_add_top_bar (toolbar, adw_header_bar_new ());
    self->toasts = ADW_TOAST_OVERLAY (adw_toast_overlay_new ());
    adw_toast_overlay_set_child (self->toasts, GTK_WIDGET (page));
    adw_toolbar_view_set_content (toolbar, GTK_WIDGET (self->toasts));
    adw_navigation_page_set_child (ADW_NAVIGATION_PAGE (self), GTK_WIDGET (toolbar));
    g_signal_connect (self, "shown", G_CALLBACK (page_shown_cb), NULL);

    /* speed now and over the last two minutes */
    group = ADW_PREFERENCES_GROUP (adw_preferences_group_new ());
    adw_preferences_group_add (group, build_hero (self));
    adw_preferences_page_add (page, group);

    /* how the fan is controlled */
    group = ADW_PREFERENCES_GROUP (adw_preferences_group_new ());
    adw_preferences_group_set_title (group, C_("fans", "Control"));
    adw_preferences_group_set_header_suffix (group, build_mode_toggles (self));

    self->speed_row = ADW_ACTION_ROW (adw_action_row_new ());
    adw_preferences_row_set_title (ADW_PREFERENCES_ROW (self->speed_row), C_("fans", "Speed"));
    adjustment = gtk_adjustment_new (50, 0, 100, 1, 10, 0);
    self->speed_scale = GTK_SCALE (gtk_scale_new (GTK_ORIENTATION_HORIZONTAL, adjustment));
    gtk_scale_set_draw_value (self->speed_scale, TRUE);
    gtk_scale_set_value_pos (self->speed_scale, GTK_POS_LEFT);
    gtk_scale_set_digits (self->speed_scale, 0);
    gtk_scale_set_format_value_func (self->speed_scale, format_percent, NULL, NULL);
    gtk_widget_set_hexpand (GTK_WIDGET (self->speed_scale), TRUE);
    gtk_widget_set_size_request (GTK_WIDGET (self->speed_scale), 240, -1);
    g_signal_connect_swapped (self->speed_scale, "value-changed", G_CALLBACK (speed_changed_cb), self);
    adw_action_row_add_suffix (self->speed_row, GTK_WIDGET (self->speed_scale));
    adw_preferences_group_add (group, GTK_WIDGET (self->speed_row));

    self->sensor_row = ADW_COMBO_ROW (adw_combo_row_new ());
    adw_preferences_row_set_title (ADW_PREFERENCES_ROW (self->sensor_row), _("Follows"));
    g_signal_connect_swapped (self->sensor_row, "notify::selected", G_CALLBACK (sensor_changed_cb), self);
    adw_preferences_group_add (group, GTK_WIDGET (self->sensor_row));
    adw_preferences_page_add (page, group);

    /* the curve */
    self->curve_group = ADW_PREFERENCES_GROUP (adw_preferences_group_new ());
    adw_preferences_group_set_title (self->curve_group, _("Curve"));
    adw_preferences_group_set_description (self->curve_group,
                                           _("Drag a point to move it, double-click to add one, right-click to remove one."));
    adw_preferences_group_set_header_suffix (self->curve_group, build_presets (self));
    self->curve = cc_fan_curve_new ();
    gtk_widget_add_css_class (GTK_WIDGET (self->curve), "card");
    gtk_widget_set_margin_top (GTK_WIDGET (self->curve), 6);
    g_signal_connect_swapped (self->curve, "changed", G_CALLBACK (curve_changed_cb), self);
    adw_preferences_group_add (self->curve_group, GTK_WIDGET (self->curve));
    adw_preferences_page_add (page, self->curve_group);

    /* name */
    group = ADW_PREFERENCES_GROUP (adw_preferences_group_new ());
    self->name_row = ADW_ENTRY_ROW (adw_entry_row_new ());
    adw_preferences_row_set_title (ADW_PREFERENCES_ROW (self->name_row), _("Name"));
    adw_entry_row_set_show_apply_button (self->name_row, TRUE);
    g_signal_connect_swapped (self->name_row, "apply", G_CALLBACK (name_applied_cb), self);
    adw_preferences_group_add (group, GTK_WIDGET (self->name_row));
    adw_preferences_page_add (page, group);

    cc_fan_page_update (self, fan, sensors);
    return self;
}

void
cc_fans_set_sparkline (gpointer sparkline, JsonArray *values)
{
    g_autofree double *numbers = NULL;
    guint i, n = values ? json_array_get_length (values) : 0;

    numbers = g_new (double, MAX (n, 1));
    for (i = 0; i < n; i++)
        numbers[i] = json_array_get_double_element (values, i);
    cc_sparkline_set_values (CC_SPARKLINE (sparkline), numbers, n);
}

/* speeds of the last two minutes, kept by the fan service */
void
cc_fan_page_set_history (CcFanPage *self, JsonArray *values)
{
    g_return_if_fail (CC_IS_FAN_PAGE (self));

    if (values != NULL)
        cc_fans_set_sparkline (self->history, values);
}

const char *
cc_fan_page_get_fan_id (CcFanPage *self)
{
    g_return_val_if_fail (CC_IS_FAN_PAGE (self), NULL);

    return self->fan_id;
}
