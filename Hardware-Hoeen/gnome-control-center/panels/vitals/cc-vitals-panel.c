/* cc-vitals-panel.c
 *
 * The settings of the Vitals Hoeen extension (sensors in the top bar, the gaming overlay), here instead of the
 * extension's own preferences window. They are the extension's schema (org.gnome.shell.extensions.vitals), which it
 * ships in its own folder, so that is where it is loaded from.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <config.h>

#include <adwaita.h>
#include <glib/gi18n.h>
#include <math.h>
#include <string.h>

#include "cc-vitals-panel.h"
#include "cc-vitals-resources.h"
#include "shell/cc-application.h"

#define VITALS_UUID "Vitals-Hoeen@rettungsreifen"
#define VITALS_SCHEMA "org.gnome.shell.extensions.vitals"

typedef enum {
    OPTION_SWITCH,
    OPTION_COMBO,
    OPTION_SPIN,
    OPTION_ENTRY,
} OptionKind;

typedef struct {
    const gchar *key;
    OptionKind kind;
    const gchar *title;
    const gchar *subtitle;
    const gchar *const *choices; /* combo: the labels, the setting is the index */
    gint lower, upper;           /* spin */
    const gchar *depends_on;     /* a switch the option only matters with */
} VitalsOption;

typedef struct {
    const gchar *name; /* show-<name>, <name>-colors */
    const gchar *title;
    const gchar *description;
    const gchar *icon; /* in the extension's icons/gnome */
    gboolean colors;   /* has warning colors */
    const gchar *unit; /* of their thresholds; "temp" is the temperature unit setting */
    guint digits;      /* of their thresholds */
    const VitalsOption *options;
} VitalsGroup;

static const gchar *const measurement_choices[] = { N_("Binary (GiB)"), N_("Decimal (GB)"), NULL };
static const gchar *const speed_format_choices[] = { N_("Bytes"), N_("Bits"), NULL };
static const gchar *const speed_unit_choices[] = { N_("Automatic"), "Kbps / KiB/s", "Mbps / MiB/s", NULL };
static const gchar *const provider_choices[] = { "Core Coding", "MyIP.com", "ipify", NULL };
static const gchar *const battery_choices[] = { "BAT0", "BAT1", "BAT2", "BATT", "CMB0", "CMB1", "CMB2", "macsmc-battery", NULL };

static const VitalsOption no_options[] = { { NULL } };

static const VitalsOption memory_options[] = {
    { "memory-measurement", OPTION_COMBO, N_("Measurement"), NULL, measurement_choices },
    { NULL },
};

static const VitalsOption processor_options[] = {
    { "include-static-info", OPTION_SWITCH, N_("Static Information"), N_("Model, cores and kernel in the menu") },
    { NULL },
};

static const VitalsOption network_options[] = {
    { "network-speed-format", OPTION_COMBO, N_("Speed In"), NULL, speed_format_choices },
    { "network-speed-unit", OPTION_COMBO, N_("Speed Unit"), NULL, speed_unit_choices },
    { "include-public-ip", OPTION_SWITCH, N_("Public IP Address"), N_("Asked from a web service") },
    { "network-public-ip-provider", OPTION_COMBO, N_("Web Service"), NULL, provider_choices, 0, 0, "include-public-ip" },
    { "network-public-ip-interval", OPTION_SPIN, N_("Asked Every"), N_("Minutes"), NULL, 15, 1440, "include-public-ip" },
    { "network-public-ip-show-flag", OPTION_SWITCH, N_("Country Flag"), N_("The flag of the address's country"),
      NULL, 0, 0, "include-public-ip" },
    { NULL },
};

static const VitalsOption storage_options[] = {
    { "storage-path", OPTION_ENTRY, N_("Path"), NULL },
    { "storage-measurement", OPTION_COMBO, N_("Measurement"), NULL, measurement_choices },
    { NULL },
};

static const VitalsOption battery_options[] = {
    { "battery-slot", OPTION_COMBO, N_("Battery"), NULL, battery_choices },
    { NULL },
};

static const VitalsOption gpu_options[] = {
    { "include-static-gpu-info", OPTION_SWITCH, N_("Static Information"), N_("Model, driver and limits in the menu") },
    { NULL },
};

/* in the order of Vitals' menu */
static const VitalsGroup groups[] = {
    { "temperature", N_("Temperature"), N_("Processor, graphics card, mainboard, drives and memory"),
      "temperature-symbolic.svg", TRUE, "temp", 0, no_options },
    { "voltage", N_("Voltage"), N_("The mainboard's voltages"), "voltage-symbolic.svg", FALSE, NULL, 0, no_options },
    { "fan", N_("Fans"), N_("Speeds of the mainboard's fans"), "fan-symbolic.svg", TRUE, "RPM", 0, no_options },
    { "memory", N_("Memory"), N_("Usage, cache and swap"), "memory-symbolic.svg", TRUE, "%", 0, memory_options },
    { "processor", N_("Processor"), N_("Usage and frequency, also per core"), "cpu-symbolic.svg", TRUE, "%", 0,
      processor_options },
    { "system", N_("System"), N_("Load, processes and uptime"), "system-symbolic.svg", TRUE, "", 1, no_options },
    { "network", N_("Network"), N_("Download and upload speed, addresses"), "network-symbolic.svg", FALSE, NULL, 0,
      network_options },
    { "storage", N_("Storage"), N_("Free and used space of a drive"), "storage-symbolic.svg", FALSE, NULL, 0,
      storage_options },
    { "battery", N_("Battery"), N_("The computer's battery and those of wireless devices"), "battery-symbolic.svg", TRUE, "%", 0, battery_options },
    { "gpu", N_("Graphics Card"), N_("Usage, memory, temperature and power"), "gpu-symbolic.svg", TRUE, "%", 0,
      gpu_options },
};

/* a new warning color: Adwaita's destructive red, like Vitals' own preferences */
static const GdkRGBA default_warning_color = { 224 / 255.0, 27 / 255.0, 36 / 255.0, 1.0 };

struct _CcVitalsPanel {
    CcPanel parent_instance;

    AdwViewStack *stack;
    AdwPreferencesGroup *sensors_group;
    AdwComboRow *position_row;
    AdwSwitchRow *show_in_panel_row;
    AdwSwitchRow *menu_centered_row;
    AdwSwitchRow *fixed_widths_row;
    AdwSwitchRow *hide_icons_row;
    AdwComboRow *icon_style_row;
    AdwSpinRow *update_time_row;
    AdwComboRow *unit_row;
    AdwSwitchRow *precision_row;
    AdwSwitchRow *alphabetize_row;
    AdwSwitchRow *hide_zeros_row;
    AdwSwitchRow *game_overlay_row;
    AdwSwitchRow *game_overlay_fullscreen_row;
    AdwSwitchRow *game_quit_on_close_row;
    AdwEntryRow *monitor_cmd_row;

    GSettings *settings;
    gchar *extension_dir;
    /* group name → the sensors it took off the top bar when it was turned off (GStrv) */
    GHashTable *removed_hot_sensors;
};

CC_PANEL_REGISTER (CcVitalsPanel, cc_vitals_panel)

/* ---- the extension and its settings ---- */

static gchar *
find_extension_dir (void)
{
    const gchar *const *system_dirs = g_get_system_data_dirs ();

    for (gint i = -1; i < 0 || system_dirs[i]; i++) {
        const gchar *data_dir = i < 0 ? g_get_user_data_dir () : system_dirs[i];
        g_autofree gchar *dir = g_build_filename (data_dir, "gnome-shell", "extensions", VITALS_UUID, NULL);
        g_autofree gchar *compiled = g_build_filename (dir, "schemas", "gschemas.compiled", NULL);

        if (g_file_test (compiled, G_FILE_TEST_EXISTS))
            return g_steal_pointer (&dir);
    }

    return NULL;
}

static GSettings *
vitals_settings_new (const gchar *extension_dir)
{
    g_autofree gchar *schemas_dir = g_build_filename (extension_dir, "schemas", NULL);
    g_autoptr(GSettingsSchemaSource) source = NULL;
    g_autoptr(GSettingsSchema) schema = NULL;
    g_autoptr(GError) error = NULL;

    source = g_settings_schema_source_new_from_directory (schemas_dir, g_settings_schema_source_get_default (), FALSE,
                                                          &error);
    if (source == NULL) {
        g_warning ("Could not load the schema of Vitals Hoeen: %s", error->message);
        return NULL;
    }

    schema = g_settings_schema_source_lookup (source, VITALS_SCHEMA, FALSE);
    if (schema == NULL)
        return NULL;

    return g_settings_new_full (schema, NULL, NULL);
}

/* ---- binding rows to settings ---- */

static gboolean
get_index_mapping (GValue *value, GVariant *variant, gpointer user_data)
{
    g_value_set_uint (value, MAX (g_variant_get_int32 (variant), 0));
    return TRUE;
}

static GVariant *
set_index_mapping (const GValue *value, const GVariantType *expected_type, gpointer user_data)
{
    return g_variant_new_int32 (g_value_get_uint (value));
}

static gboolean
get_number_mapping (GValue *value, GVariant *variant, gpointer user_data)
{
    g_value_set_double (value, g_variant_get_int32 (variant));
    return TRUE;
}

static GVariant *
set_number_mapping (const GValue *value, const GVariantType *expected_type, gpointer user_data)
{
    return g_variant_new_int32 ((gint32) round (g_value_get_double (value)));
}

/* the setting is the index of the choice */
static void
bind_combo (GSettings *settings, const gchar *key, AdwComboRow *row)
{
    g_settings_bind_with_mapping (settings, key, row, "selected", G_SETTINGS_BIND_DEFAULT, get_index_mapping,
                                  set_index_mapping, NULL, NULL);
}

static void
bind_spin (GSettings *settings, const gchar *key, AdwSpinRow *row)
{
    g_settings_bind_with_mapping (settings, key, row, "value", G_SETTINGS_BIND_DEFAULT, get_number_mapping,
                                  set_number_mapping, NULL, NULL);
}

/* text is written when it is applied, not with every key */
static void
entry_apply_cb (AdwEntryRow *row, GSettings *settings)
{
    const gchar *key = g_object_get_data (G_OBJECT (row), "key");

    g_settings_set_string (settings, key, gtk_editable_get_text (GTK_EDITABLE (row)));
}

static void
bind_entry (GSettings *settings, const gchar *key, AdwEntryRow *row)
{
    g_autofree gchar *text = g_settings_get_string (settings, key);

    g_object_set_data_full (G_OBJECT (row), "key", g_strdup (key), g_free);
    gtk_editable_set_text (GTK_EDITABLE (row), text);
    adw_entry_row_set_show_apply_button (row, TRUE);
    g_signal_connect_object (row, "apply", G_CALLBACK (entry_apply_cb), settings, 0);
}

static void
monitor_cmd_apply_cb (CcVitalsPanel *self)
{
    g_settings_set_string (self->settings, "monitor-cmd", gtk_editable_get_text (GTK_EDITABLE (self->monitor_cmd_row)));
}

/* ---- sensor groups on and off ---- */

/* Like the extension's own preferences: a group that is turned off takes its sensors off the top bar, and gives them
 * back when it is turned on again while this panel is open. */
static void
remove_hot_sensors (CcVitalsPanel *self, const gchar *group)
{
    g_auto(GStrv) hot = g_settings_get_strv (self->settings, "hot-sensors");
    g_autoptr(GStrvBuilder) kept = g_strv_builder_new ();
    g_autoptr(GStrvBuilder) removed = g_strv_builder_new ();
    g_auto(GStrv) kept_sensors = NULL;
    guint n_kept = 0, n_removed = 0;

    for (guint i = 0; hot[i]; i++) {
        if (!g_str_equal (hot[i], "_default_icon_") && strstr (hot[i], group)) {
            g_strv_builder_add (removed, hot[i]);
            n_removed++;
        } else {
            g_strv_builder_add (kept, hot[i]);
            n_kept++;
        }
    }

    if (n_removed == 0)
        return;

    /* an empty top bar shows Vitals' icon */
    if (n_kept == 0)
        g_strv_builder_add (kept, "_default_icon_");

    g_hash_table_insert (self->removed_hot_sensors, g_strdup (group), g_strv_builder_end (removed));
    kept_sensors = g_strv_builder_end (kept);
    g_settings_set_strv (self->settings, "hot-sensors", (const gchar *const *) kept_sensors);
}

static void
restore_hot_sensors (CcVitalsPanel *self, const gchar *group)
{
    GStrv removed = g_hash_table_lookup (self->removed_hot_sensors, group);
    g_auto(GStrv) hot = NULL;
    g_auto(GStrv) sensors = NULL;
    g_autoptr(GStrvBuilder) builder = NULL;

    if (removed == NULL)
        return;

    hot = g_settings_get_strv (self->settings, "hot-sensors");
    builder = g_strv_builder_new ();
    for (guint i = 0; hot[i]; i++) {
        if (!g_str_equal (hot[i], "_default_icon_"))
            g_strv_builder_add (builder, hot[i]);
    }
    for (guint i = 0; removed[i]; i++) {
        if (!g_strv_contains ((const gchar *const *) hot, removed[i]))
            g_strv_builder_add (builder, removed[i]);
    }

    sensors = g_strv_builder_end (builder);
    g_settings_set_strv (self->settings, "hot-sensors", (const gchar *const *) sensors);
    g_hash_table_remove (self->removed_hot_sensors, group);
}

static void
group_toggle_notify_cb (GObject *toggle, GParamSpec *pspec, CcVitalsPanel *self)
{
    const VitalsGroup *group = g_object_get_data (toggle, "group");
    g_autofree gchar *key = g_strconcat ("show-", group->name, NULL);
    gboolean active;

    g_object_get (toggle, "active", &active, NULL);
    if (active == g_settings_get_boolean (self->settings, key))
        return;

    /* the top bar first, so the extension redraws it without the group's sensors */
    if (active)
        restore_hot_sensors (self, group->name);
    else
        remove_hot_sensors (self, group->name);
    g_settings_set_boolean (self->settings, key, active);
}

static void
group_setting_changed_cb (GSettings *settings, const gchar *key, GObject *toggle)
{
    gboolean active = g_settings_get_boolean (settings, key);
    gboolean shown;

    g_object_get (toggle, "active", &shown, NULL);
    if (active != shown)
        g_object_set (toggle, "active", active, NULL);
}

/* a switch (GtkSwitch or AdwSwitchRow) that turns the group on and off */
static void
bind_group_toggle (CcVitalsPanel *self, const VitalsGroup *group, GObject *toggle)
{
    g_autofree gchar *key = g_strconcat ("show-", group->name, NULL);
    g_autofree gchar *signal = g_strconcat ("changed::", key, NULL);

    g_object_set_data (toggle, "group", (gpointer) group);
    g_object_set (toggle, "active", g_settings_get_boolean (self->settings, key), NULL);
    g_signal_connect_object (toggle, "notify::active", G_CALLBACK (group_toggle_notify_cb), self, 0);
    g_signal_connect_object (self->settings, signal, G_CALLBACK (group_setting_changed_cb), toggle, 0);
}

static GtkWidget *
group_icon (CcVitalsPanel *self, const VitalsGroup *group)
{
    g_autofree gchar *path = g_build_filename (self->extension_dir, "icons", "gnome", group->icon, NULL);
    g_autoptr(GFile) file = g_file_new_for_path (path);
    g_autoptr(GIcon) icon = g_file_icon_new (file);

    return gtk_image_new_from_gicon (icon);
}

/* ---- warning colors ---- */

/* The thresholds of a group, its colors from that value on: "threshold red green blue" (0…1, or 0…255 from older
 * versions), "… sensor:<key>" for a single sensor. Those of single sensors are kept as they are. */
typedef struct {
    GSettings *settings;
    const VitalsGroup *group;
    gchar *key;
    gchar *unit;
    AdwPreferencesGroup *preferences_group;
    GtkWidget *placeholder;
    GPtrArray *rows;
} ColorEditor;

static void
color_editor_free (ColorEditor *editor)
{
    g_clear_object (&editor->settings);
    g_free (editor->key);
    g_free (editor->unit);
    g_ptr_array_unref (editor->rows);
    g_free (editor);
}

static gdouble
row_threshold (GtkWidget *row)
{
    return gtk_spin_button_get_value (g_object_get_data (G_OBJECT (row), "spin"));
}

static gint
compare_rows (gconstpointer a, gconstpointer b)
{
    gdouble difference = row_threshold (*(GtkWidget **) a) - row_threshold (*(GtkWidget **) b);

    return difference < 0 ? -1 : difference > 0 ? 1 : 0;
}

static gchar *
format_threshold (ColorEditor *editor, gdouble value)
{
    return g_strdup_printf ("%.*f", editor->group->digits, value);
}

/* "80 °C", or just "1.5" for the system load, which has no unit */
static gchar *
with_unit (ColorEditor *editor, const gchar *value)
{
    return *editor->unit ? g_strdup_printf ("%s %s", value, editor->unit) : g_strdup (value);
}

/* each row's band: "60 – 79 °C", the last "80 °C and above" */
static void
color_editor_refresh_titles (ColorEditor *editor)
{
    g_autoptr(GPtrArray) sorted = g_ptr_array_copy (editor->rows, NULL, NULL);

    g_ptr_array_sort (sorted, compare_rows);
    for (guint i = 0; i < sorted->len; i++) {
        GtkWidget *row = sorted->pdata[i];
        g_autofree gchar *low = format_threshold (editor, row_threshold (row));
        g_autofree gchar *title = NULL;

        if (i + 1 < sorted->len) {
            gdouble next = row_threshold (sorted->pdata[i + 1]);
            g_autofree gchar *high = format_threshold (editor, editor->group->digits ? next : next - 1);
            g_autofree gchar *range = g_strcmp0 (low, high) == 0 || next <= row_threshold (row)
                ? g_strdup (low)
                : g_strdup_printf ("%s – %s", low, high);

            title = with_unit (editor, range);
        } else {
            g_autofree gchar *value = with_unit (editor, low);

            /* Translators: a range of values with no upper end, "80 °C and above" */
            title = g_strdup_printf (_("%s and above"), value);
        }
        adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), title);
    }
}

static void
color_editor_save (ColorEditor *editor)
{
    g_auto(GStrv) current = g_settings_get_strv (editor->settings, editor->key);
    g_autoptr(GPtrArray) sorted = g_ptr_array_copy (editor->rows, NULL, NULL);
    g_autoptr(GStrvBuilder) builder = g_strv_builder_new ();
    g_auto(GStrv) entries = NULL;

    g_ptr_array_sort (sorted, compare_rows);
    for (guint i = 0; i < sorted->len; i++) {
        GtkWidget *row = sorted->pdata[i];
        GtkColorDialogButton *button = g_object_get_data (G_OBJECT (row), "color");
        const GdkRGBA *rgba = gtk_color_dialog_button_get_rgba (button);
        gchar threshold[G_ASCII_DTOSTR_BUF_SIZE], red[G_ASCII_DTOSTR_BUF_SIZE];
        gchar green[G_ASCII_DTOSTR_BUF_SIZE], blue[G_ASCII_DTOSTR_BUF_SIZE];

        g_strv_builder_take (builder, g_strdup_printf ("%s %s %s %s",
                                                       g_ascii_dtostr (threshold, sizeof threshold, row_threshold (row)),
                                                       g_ascii_formatd (red, sizeof red, "%.4f", rgba->red),
                                                       g_ascii_formatd (green, sizeof green, "%.4f", rgba->green),
                                                       g_ascii_formatd (blue, sizeof blue, "%.4f", rgba->blue)));
    }

    /* the colors of single sensors stay */
    for (guint i = 0; current[i]; i++) {
        if (strstr (current[i], " sensor:"))
            g_strv_builder_add (builder, current[i]);
    }

    entries = g_strv_builder_end (builder);
    g_settings_set_strv (editor->settings, editor->key, (const gchar *const *) entries);
}

static void
color_row_changed_cb (ColorEditor *editor)
{
    gtk_widget_set_visible (editor->placeholder, editor->rows->len == 0);
    color_editor_refresh_titles (editor);
    color_editor_save (editor);
}

static void
color_row_remove_cb (GtkWidget *button, ColorEditor *editor)
{
    GtkWidget *row = g_object_get_data (G_OBJECT (button), "row");

    g_ptr_array_remove (editor->rows, row);
    adw_preferences_group_remove (editor->preferences_group, row);
    color_row_changed_cb (editor);
}

static void
color_editor_add_row (ColorEditor *editor, gdouble threshold, const GdkRGBA *rgba)
{
    GtkWidget *row = adw_action_row_new ();
    GtkWidget *spin = gtk_spin_button_new_with_range (-1000, 100000, editor->group->digits ? 0.1 : 1);
    g_autoptr(GtkColorDialog) dialog = gtk_color_dialog_new ();
    GtkWidget *color = gtk_color_dialog_button_new (g_object_ref (dialog));
    GtkWidget *remove = gtk_button_new_from_icon_name ("user-trash-symbolic");

    gtk_color_dialog_set_with_alpha (dialog, FALSE);
    gtk_color_dialog_button_set_rgba (GTK_COLOR_DIALOG_BUTTON (color), rgba);
    gtk_widget_set_valign (color, GTK_ALIGN_CENTER);
    gtk_widget_set_tooltip_text (color, _("Color"));

    gtk_spin_button_set_digits (GTK_SPIN_BUTTON (spin), editor->group->digits);
    gtk_spin_button_set_value (GTK_SPIN_BUTTON (spin), threshold);
    gtk_widget_set_valign (spin, GTK_ALIGN_CENTER);
    gtk_widget_set_tooltip_text (spin, _("From this value on"));

    gtk_widget_add_css_class (remove, "flat");
    gtk_widget_set_valign (remove, GTK_ALIGN_CENTER);
    gtk_widget_set_tooltip_text (remove, _("Remove Color"));

    adw_preferences_row_set_use_markup (ADW_PREFERENCES_ROW (row), FALSE);
    adw_action_row_add_suffix (ADW_ACTION_ROW (row), spin);
    adw_action_row_add_suffix (ADW_ACTION_ROW (row), color);
    adw_action_row_add_suffix (ADW_ACTION_ROW (row), remove);
    g_object_set_data (G_OBJECT (row), "spin", spin);
    g_object_set_data (G_OBJECT (row), "color", color);
    g_object_set_data (G_OBJECT (remove), "row", row);

    g_signal_connect_swapped (spin, "value-changed", G_CALLBACK (color_row_changed_cb), editor);
    g_signal_connect_swapped (color, "notify::rgba", G_CALLBACK (color_row_changed_cb), editor);
    g_signal_connect (remove, "clicked", G_CALLBACK (color_row_remove_cb), editor);

    g_ptr_array_add (editor->rows, row);
    adw_preferences_group_add (editor->preferences_group, row);
}

/* a new color 10 (or 1) above the highest threshold, or at a usual warning level */
static void
color_add_clicked_cb (ColorEditor *editor)
{
    gdouble threshold = editor->group->digits ? 1 : 80;

    for (guint i = 0; i < editor->rows->len; i++)
        threshold = MAX (threshold, row_threshold (editor->rows->pdata[i]) + (editor->group->digits ? 1 : 10));

    color_editor_add_row (editor, threshold, &default_warning_color);
    color_row_changed_cb (editor);
}

static gboolean
parse_color_entry (const gchar *entry, gdouble *threshold, GdkRGBA *rgba)
{
    g_auto(GStrv) parts = g_strsplit (entry, " ", -1);
    gdouble values[4];

    if (g_strv_length (parts) != 4)
        return FALSE;

    for (guint i = 0; i < 4; i++) {
        gchar *end = NULL;

        values[i] = g_ascii_strtod (parts[i], &end);
        if (end == parts[i] || *end != '\0')
            return FALSE;
        /* older versions wrote the color 0…255 */
        if (i > 0 && values[i] > 1)
            values[i] /= 255.0;
    }

    *threshold = values[0];
    *rgba = (GdkRGBA) { values[1], values[2], values[3], 1.0 };

    return TRUE;
}

static void
add_color_editor (CcVitalsPanel *self, AdwPreferencesPage *page, const VitalsGroup *group, GObject *toggle)
{
    ColorEditor *editor = g_new0 (ColorEditor, 1);
    GtkWidget *add = gtk_button_new_from_icon_name ("list-add-symbolic");
    g_auto(GStrv) entries = NULL;
    guint n_single = 0;

    editor->settings = g_object_ref (self->settings);
    editor->group = group;
    editor->key = g_strconcat (group->name, "-colors", NULL);
    editor->unit = g_str_equal (group->unit, "temp")
        ? g_strdup (g_settings_get_int (self->settings, "unit") == 1 ? "°F" : "°C")
        : g_strdup (group->unit);
    editor->rows = g_ptr_array_new ();
    editor->preferences_group = ADW_PREFERENCES_GROUP (adw_preferences_group_new ());
    g_object_set_data_full (G_OBJECT (editor->preferences_group), "editor", editor, (GDestroyNotify) color_editor_free);

    adw_preferences_group_set_title (editor->preferences_group, _("Warning Colors"));
    gtk_widget_add_css_class (add, "flat");
    gtk_widget_set_tooltip_text (add, _("Add Color"));
    g_signal_connect_swapped (add, "clicked", G_CALLBACK (color_add_clicked_cb), editor);
    adw_preferences_group_set_header_suffix (editor->preferences_group, add);

    editor->placeholder = adw_action_row_new ();
    adw_preferences_row_set_title (ADW_PREFERENCES_ROW (editor->placeholder), _("No warning colors; + adds one"));
    gtk_widget_add_css_class (editor->placeholder, "dim-label");
    adw_preferences_group_add (editor->preferences_group, editor->placeholder);

    entries = g_settings_get_strv (self->settings, editor->key);
    for (guint i = 0; entries[i]; i++) {
        gdouble threshold;
        GdkRGBA rgba;

        if (strstr (entries[i], " sensor:"))
            n_single++;
        else if (parse_color_entry (entries[i], &threshold, &rgba))
            color_editor_add_row (editor, threshold, &rgba);
    }
    g_ptr_array_sort (editor->rows, compare_rows);
    color_editor_refresh_titles (editor);
    gtk_widget_set_visible (editor->placeholder, editor->rows->len == 0);

    if (n_single > 0) {
        g_autofree gchar *description = g_strdup_printf (
            ngettext ("From a value on, a reading shows in its color, in the top bar and the menu. The color of a "
                      "single sensor is kept as it is.",
                      "From a value on, a reading shows in its color, in the top bar and the menu. The colors of %u "
                      "single sensors are kept as they are.", n_single), n_single);
        adw_preferences_group_set_description (editor->preferences_group, description);
    } else {
        adw_preferences_group_set_description (editor->preferences_group,
                                               _("From a value on, a reading shows in its color, in the top bar and "
                                                 "the menu."));
    }

    g_object_bind_property (toggle, "active", editor->preferences_group, "sensitive", G_BINDING_SYNC_CREATE);
    adw_preferences_page_add (page, editor->preferences_group);
}

/* ---- a group's page ---- */

static GtkWidget *
create_option_row (CcVitalsPanel *self, const VitalsOption *option)
{
    GtkWidget *row = NULL;

    switch (option->kind) {
    case OPTION_SWITCH:
        row = adw_switch_row_new ();
        g_settings_bind (self->settings, option->key, row, "active", G_SETTINGS_BIND_DEFAULT);
        break;

    case OPTION_COMBO: {
        g_autoptr(GtkStringList) model = gtk_string_list_new (NULL);

        for (guint i = 0; option->choices[i]; i++)
            gtk_string_list_append (model, _(option->choices[i]));
        row = adw_combo_row_new ();
        adw_combo_row_set_model (ADW_COMBO_ROW (row), G_LIST_MODEL (model));
        bind_combo (self->settings, option->key, ADW_COMBO_ROW (row));
        break;
    }

    case OPTION_SPIN:
        row = adw_spin_row_new_with_range (option->lower, option->upper, 1);
        bind_spin (self->settings, option->key, ADW_SPIN_ROW (row));
        break;

    case OPTION_ENTRY:
        row = adw_entry_row_new ();
        bind_entry (self->settings, option->key, ADW_ENTRY_ROW (row));
        break;
    }

    adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), _(option->title));
    if (option->subtitle && ADW_IS_ACTION_ROW (row))
        adw_action_row_set_subtitle (ADW_ACTION_ROW (row), _(option->subtitle));
    if (option->depends_on)
        g_settings_bind (self->settings, option->depends_on, row, "sensitive", G_SETTINGS_BIND_GET);

    return row;
}

static AdwNavigationPage *
create_group_page (CcVitalsPanel *self, const VitalsGroup *group)
{
    AdwPreferencesPage *page = ADW_PREFERENCES_PAGE (adw_preferences_page_new ());
    AdwPreferencesGroup *main_group = ADW_PREFERENCES_GROUP (adw_preferences_group_new ());
    GtkWidget *toggle = adw_switch_row_new ();
    GtkWidget *toolbar = adw_toolbar_view_new ();

    adw_preferences_group_set_description (main_group, _(group->description));
    adw_preferences_row_set_title (ADW_PREFERENCES_ROW (toggle), _("Read the Sensors"));
    adw_action_row_set_subtitle (ADW_ACTION_ROW (toggle), _("When off, they are not read and leave the top bar"));
    bind_group_toggle (self, group, G_OBJECT (toggle));
    adw_preferences_group_add (main_group, toggle);

    for (guint i = 0; group->options[i].key; i++) {
        GtkWidget *row = create_option_row (self, &group->options[i]);

        /* a dependent option is greyed out by its switch; the others by the group's */
        if (!group->options[i].depends_on)
            g_object_bind_property (toggle, "active", row, "sensitive", G_BINDING_SYNC_CREATE);
        adw_preferences_group_add (main_group, row);
    }
    adw_preferences_page_add (page, main_group);

    if (group->colors)
        add_color_editor (self, page, group, G_OBJECT (toggle));

    adw_toolbar_view_add_top_bar (ADW_TOOLBAR_VIEW (toolbar), adw_header_bar_new ());
    adw_toolbar_view_set_content (ADW_TOOLBAR_VIEW (toolbar), GTK_WIDGET (page));

    return adw_navigation_page_new_with_tag (toolbar, _(group->title), group->name);
}

/* the group in the list: its switch, and its page behind the arrow ("gnome-control-center vitals <group>" opens it) */
static void
add_group_row (CcVitalsPanel *self, const VitalsGroup *group)
{
    GtkWidget *row = adw_action_row_new ();
    GtkWidget *toggle = gtk_switch_new ();

    cc_panel_add_subpage (CC_PANEL (self), group->name, create_group_page (self, group));

    adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), _(group->title));
    adw_action_row_set_subtitle (ADW_ACTION_ROW (row), _(group->description));
    adw_action_row_add_prefix (ADW_ACTION_ROW (row), group_icon (self, group));
    gtk_widget_set_valign (toggle, GTK_ALIGN_CENTER);
    gtk_widget_set_tooltip_text (toggle, _("Read the Sensors"));
    adw_action_row_add_suffix (ADW_ACTION_ROW (row), toggle);
    adw_action_row_add_suffix (ADW_ACTION_ROW (row), gtk_image_new_from_icon_name ("go-next-symbolic"));
    gtk_actionable_set_action_name (GTK_ACTIONABLE (row), "navigation.push");
    gtk_actionable_set_action_target_value (GTK_ACTIONABLE (row), g_variant_new_string (group->name));

    bind_group_toggle (self, group, G_OBJECT (toggle));

    adw_preferences_group_add (self->sensors_group, row);
}

/* ---- the panel ---- */

static void
cc_vitals_panel_dispose (GObject *object)
{
    CcVitalsPanel *self = CC_VITALS_PANEL (object);

    g_clear_object (&self->settings);
    g_clear_pointer (&self->extension_dir, g_free);
    g_clear_pointer (&self->removed_hot_sensors, g_hash_table_unref);

    G_OBJECT_CLASS (cc_vitals_panel_parent_class)->dispose (object);
}

static void
cc_vitals_panel_class_init (CcVitalsPanelClass *klass)
{
    GObjectClass *object_class = G_OBJECT_CLASS (klass);
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    object_class->dispose = cc_vitals_panel_dispose;

    gtk_widget_class_set_template_from_resource (widget_class, "/org/gnome/control-center/vitals/cc-vitals-panel.ui");

    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, stack);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, sensors_group);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, position_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, show_in_panel_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, menu_centered_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, fixed_widths_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, hide_icons_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, icon_style_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, update_time_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, unit_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, precision_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, alphabetize_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, hide_zeros_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, game_overlay_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, game_overlay_fullscreen_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, game_quit_on_close_row);
    gtk_widget_class_bind_template_child (widget_class, CcVitalsPanel, monitor_cmd_row);

    gtk_widget_class_bind_template_callback (widget_class, monitor_cmd_apply_cb);
}

static void
cc_vitals_panel_init (CcVitalsPanel *self)
{
    g_autofree gchar *monitor_cmd = NULL;
    g_autoptr(GSettingsSchema) schema = NULL;

    g_resources_register (cc_vitals_get_resource ());

    gtk_widget_init_template (GTK_WIDGET (self));

    self->removed_hot_sensors = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, (GDestroyNotify) g_strfreev);
    self->extension_dir = find_extension_dir ();
    if (self->extension_dir)
        self->settings = vitals_settings_new (self->extension_dir);

    if (self->settings == NULL) {
        adw_view_stack_set_visible_child_name (self->stack, "missing");
        return;
    }
    adw_view_stack_set_visible_child_name (self->stack, "settings");

    for (guint i = 0; i < G_N_ELEMENTS (groups); i++)
        add_group_row (self, &groups[i]);

    bind_combo (self->settings, "position-in-panel", self->position_row);
    /* the other top bar options only matter while Vitals is in the top bar */
    g_settings_bind (self->settings, "show-in-panel", self->show_in_panel_row, "active", G_SETTINGS_BIND_DEFAULT);
    g_settings_bind (self->settings, "show-in-panel", self->position_row, "sensitive", G_SETTINGS_BIND_GET);
    g_settings_bind (self->settings, "show-in-panel", self->menu_centered_row, "sensitive", G_SETTINGS_BIND_GET);
    g_settings_bind (self->settings, "show-in-panel", self->fixed_widths_row, "sensitive", G_SETTINGS_BIND_GET);
    g_settings_bind (self->settings, "show-in-panel", self->hide_icons_row, "sensitive", G_SETTINGS_BIND_GET);
    g_settings_bind (self->settings, "show-in-panel", self->icon_style_row, "sensitive", G_SETTINGS_BIND_GET);
    g_settings_bind (self->settings, "menu-centered", self->menu_centered_row, "active", G_SETTINGS_BIND_DEFAULT);
    g_settings_bind (self->settings, "fixed-widths", self->fixed_widths_row, "active", G_SETTINGS_BIND_DEFAULT);
    g_settings_bind (self->settings, "hide-icons", self->hide_icons_row, "active", G_SETTINGS_BIND_DEFAULT);
    bind_combo (self->settings, "icon-style", self->icon_style_row);

    bind_spin (self->settings, "update-time", self->update_time_row);
    bind_combo (self->settings, "unit", self->unit_row);
    g_settings_bind (self->settings, "use-higher-precision", self->precision_row, "active", G_SETTINGS_BIND_DEFAULT);
    g_settings_bind (self->settings, "alphabetize", self->alphabetize_row, "active", G_SETTINGS_BIND_DEFAULT);
    g_settings_bind (self->settings, "hide-zeros", self->hide_zeros_row, "active", G_SETTINGS_BIND_DEFAULT);

    g_settings_bind (self->settings, "game-overlay", self->game_overlay_row, "active", G_SETTINGS_BIND_DEFAULT);
    g_settings_bind (self->settings, "game-overlay-fullscreen", self->game_overlay_fullscreen_row, "active",
                     G_SETTINGS_BIND_DEFAULT);
    /* only in newer versions of the extension */
    g_object_get (self->settings, "settings-schema", &schema, NULL);
    if (g_settings_schema_has_key (schema, "game-quit-on-close"))
        g_settings_bind (self->settings, "game-quit-on-close", self->game_quit_on_close_row, "active", G_SETTINGS_BIND_DEFAULT);
    else
        gtk_widget_set_visible (GTK_WIDGET (self->game_quit_on_close_row), FALSE);

    monitor_cmd = g_settings_get_string (self->settings, "monitor-cmd");
    gtk_editable_set_text (GTK_EDITABLE (self->monitor_cmd_row), monitor_cmd);
}

/* in the sidebar only while the extension is installed */
void
cc_vitals_panel_static_init_func (void)
{
    g_autofree gchar *extension_dir = find_extension_dir ();
    CcApplication *application = CC_APPLICATION (g_application_get_default ());

    cc_shell_model_set_panel_visibility (cc_application_get_model (application), "vitals",
                                         extension_dir ? CC_PANEL_VISIBLE : CC_PANEL_HIDDEN);
}
