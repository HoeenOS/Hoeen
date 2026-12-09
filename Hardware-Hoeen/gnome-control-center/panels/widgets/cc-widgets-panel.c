/* cc-widgets-panel.c
 *
 * The settings of the Widgets Hoeen extension (widgets on the desktop, the weather's place, the Dynamic Island),
 * here instead of the extension's own preferences window. The schema ships in the extension's folder, so that is
 * where it is loaded from. Which widgets are on the desktop is its "layout" setting (JSON, as the extension's
 * layout.js reads and writes it); a widget added here has no place yet, the extension puts it in free cells.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <config.h>

#include <adwaita.h>
#include <glib/gi18n.h>
#include <json-glib/json-glib.h>
#include <libsoup/soup.h>

#include "cc-widgets-panel.h"
#include "cc-widgets-resources.h"
#include "shell/cc-application.h"

#define WIDGETS_UUID "widgets-hoeen@rettungsreifen"
#define WIDGETS_SCHEMA "org.gnome.shell.extensions.widgets-hoeen"
#define GEOCODING_URL "https://geocoding-api.open-meteo.com/v1/search?name=%s&count=8&language=%s&format=json"

/* as in layout.js */
static const struct {
    const char *type;
    const char *name;
    const char *icon;
    const char *size;
    gboolean multiple;
} widget_info[] = {
    { "weather", N_("Weather"), "weather-few-clouds-symbolic", "medium", FALSE },
    { "clock", N_("Clock"), "preferences-system-time-symbolic", "small", FALSE },
    { "calendar", N_("Calendar"), "x-office-calendar-symbolic", "small", FALSE },
    { "music", N_("Now Playing"), "audio-x-generic-symbolic", "medium", FALSE },
    { "timer", N_("Timer"), "timer-symbolic", "small", FALSE },
    { "alarms", N_("Alarms"), "alarm-symbolic", "small", FALSE },
    { "worldclock", N_("World Clock"), "globe-symbolic", "medium", FALSE },
    { "vitals", N_("Vitals"), "utilities-system-monitor-symbolic", "small", TRUE },
    { "batteries", N_("Batteries"), "battery-good-symbolic", "small", FALSE },
    { "reminders", N_("Reminders"), "checkbox-checked-symbolic", "small", TRUE },
    { "notes", N_("Notes"), "accessories-text-editor-symbolic", "small", FALSE },
};

/* what an empty layout setting means */
static const char *default_layout =
    "[{\"id\":\"weather\",\"size\":\"medium\",\"col\":0,\"row\":0},"
    "{\"id\":\"clock\",\"size\":\"small\",\"col\":0,\"row\":1},"
    "{\"id\":\"calendar\",\"size\":\"small\",\"col\":1,\"row\":1},"
    "{\"id\":\"music\",\"size\":\"medium\",\"col\":0,\"row\":2},"
    "{\"id\":\"timer\",\"size\":\"small\",\"col\":0,\"row\":3}]";

/* a new Vitals widget shows these, as rings */
static const char *vitals_sensors[] = {
    "_processor_usage_", "_memory_usage_", "_gpu#1_utilization_", "__temperature_max__",
};

struct _CcWidgetsPanel {
    CcPanel parent_instance;

    AdwViewStack *stack;
    AdwPreferencesGroup *widgets_group;
    AdwActionRow *place_row;
    AdwEntryRow *search_row;
    AdwComboRow *unit_row;
    AdwPreferencesGroup *results_group;
    AdwSwitchRow *island_row;
    AdwSwitchRow *battery_island_row;

    GSettings *settings;
    GtkWidget *widget_rows[G_N_ELEMENTS (widget_info)];
    GPtrArray *result_rows;
    SoupSession *session;
    gboolean updating;
};

CC_PANEL_REGISTER (CcWidgetsPanel, cc_widgets_panel)

/* ---------- the extension's settings ---------- */

static gchar *
find_extension_dir (void)
{
    const gchar *const *system_dirs = g_get_system_data_dirs ();

    for (gint i = -1; i < 0 || system_dirs[i]; i++) {
        const gchar *data_dir = i < 0 ? g_get_user_data_dir () : system_dirs[i];
        g_autofree gchar *dir = g_build_filename (data_dir, "gnome-shell", "extensions", WIDGETS_UUID, NULL);
        g_autofree gchar *compiled = g_build_filename (dir, "schemas", "gschemas.compiled", NULL);

        if (g_file_test (compiled, G_FILE_TEST_EXISTS))
            return g_steal_pointer (&dir);
    }

    return NULL;
}

static gboolean
settings_has_key (GSettings *settings, const gchar *key)
{
    g_autoptr(GSettingsSchema) schema = NULL;

    g_object_get (settings, "settings-schema", &schema, NULL);
    return g_settings_schema_has_key (schema, key);
}

static GSettings *
widgets_settings_new (const gchar *extension_dir)
{
    g_autofree gchar *schemas_dir = g_build_filename (extension_dir, "schemas", NULL);
    g_autoptr(GSettingsSchemaSource) source = NULL;
    g_autoptr(GSettingsSchema) schema = NULL;
    g_autoptr(GError) error = NULL;

    source = g_settings_schema_source_new_from_directory (schemas_dir, g_settings_schema_source_get_default (), FALSE,
                                                          &error);
    if (source == NULL) {
        g_warning ("Could not load the schema of Widgets Hoeen: %s", error->message);
        return NULL;
    }

    schema = g_settings_schema_source_lookup (source, WIDGETS_SCHEMA, FALSE);
    if (schema == NULL)
        return NULL;

    return g_settings_new_full (schema, NULL, NULL);
}

/* ---------- the layout ---------- */

static JsonArray *
load_layout (CcWidgetsPanel *self)
{
    g_autofree gchar *text = g_settings_get_string (self->settings, "layout");
    g_autoptr(JsonParser) parser = json_parser_new ();

    if (text[0] == '\0' || !json_parser_load_from_data (parser, text, -1, NULL) ||
        !JSON_NODE_HOLDS_ARRAY (json_parser_get_root (parser)))
        json_parser_load_from_data (parser, default_layout, -1, NULL);

    return json_array_ref (json_node_get_array (json_parser_get_root (parser)));
}

static void
save_layout (CcWidgetsPanel *self, JsonArray *layout)
{
    g_autoptr(JsonNode) root = json_node_new (JSON_NODE_ARRAY);
    g_autoptr(JsonGenerator) generator = json_generator_new ();
    g_autofree gchar *text = NULL;

    json_node_set_array (root, layout);
    json_generator_set_root (generator, root);
    text = json_generator_to_data (generator, NULL);
    g_settings_set_string (self->settings, "layout", text);
}

static JsonObject *
entry_at (JsonArray *layout, guint i)
{
    JsonNode *node = json_array_get_element (layout, i);

    return JSON_NODE_HOLDS_OBJECT (node) ? json_node_get_object (node) : NULL;
}

/* entries made before Vitals widgets have no type: the id is the type */
static const gchar *
entry_type (JsonObject *entry)
{
    const gchar *type = json_object_get_string_member_with_default (entry, "type", NULL);

    return type ? type : json_object_get_string_member_with_default (entry, "id", "");
}

static JsonObject *
find_entry (JsonArray *layout, const gchar *id)
{
    for (guint i = 0; i < json_array_get_length (layout); i++) {
        JsonObject *entry = entry_at (layout, i);

        if (entry && g_strcmp0 (json_object_get_string_member_with_default (entry, "id", NULL), id) == 0)
            return entry;
    }

    return NULL;
}

static guint
count_type (JsonArray *layout, const gchar *type)
{
    guint count = 0;

    for (guint i = 0; i < json_array_get_length (layout); i++) {
        JsonObject *entry = entry_at (layout, i);

        if (entry && g_strcmp0 (entry_type (entry), type) == 0)
            count++;
    }

    return count;
}

static void
add_widget (CcWidgetsPanel *self, guint info)
{
    g_autoptr(JsonArray) layout = load_layout (self);
    g_autofree gchar *id = NULL;
    JsonObject *entry;

    if (widget_info[info].multiple) {
        for (guint n = 1; id == NULL || find_entry (layout, id); n++) {
            g_free (id);
            id = g_strdup_printf ("%s-%u", widget_info[info].type, n);
        }
    } else {
        if (find_entry (layout, widget_info[info].type))
            return;
        id = g_strdup (widget_info[info].type);
    }

    entry = json_object_new ();
    json_object_set_string_member (entry, "id", id);
    json_object_set_string_member (entry, "type", widget_info[info].type);
    json_object_set_string_member (entry, "size", widget_info[info].size);
    if (g_str_equal (widget_info[info].type, "vitals")) {
        JsonArray *sensors = json_array_new ();

        for (guint i = 0; i < G_N_ELEMENTS (vitals_sensors); i++)
            json_array_add_string_element (sensors, vitals_sensors[i]);
        json_object_set_string_member (entry, "style", "rings");
        json_object_set_array_member (entry, "sensors", sensors);
    }
    /* a new Reminders widget shows what is due today (its menu on the desktop chooses another list) */
    if (g_str_equal (widget_info[info].type, "reminders"))
        json_object_set_string_member (entry, "list", "today");
    json_array_add_object_element (layout, entry);

    save_layout (self, layout);
}

static void
remove_widget (CcWidgetsPanel *self, const gchar *id)
{
    g_autoptr(JsonArray) layout = load_layout (self);
    g_autoptr(JsonArray) kept = json_array_new ();

    for (guint i = 0; i < json_array_get_length (layout); i++) {
        JsonObject *entry = entry_at (layout, i);

        if (entry == NULL || g_strcmp0 (json_object_get_string_member_with_default (entry, "id", NULL), id) != 0)
            json_array_add_element (kept, json_node_copy (json_array_get_element (layout, i)));
    }

    save_layout (self, kept);
}

static const gchar *
size_name (const gchar *size)
{
    if (g_strcmp0 (size, "large") == 0)
        return _("Large");
    if (g_strcmp0 (size, "medium") == 0)
        return _("Medium");
    return _("Small");
}

static void
update_widget_rows (CcWidgetsPanel *self)
{
    g_autoptr(JsonArray) layout = load_layout (self);

    self->updating = TRUE;
    for (guint i = 0; i < G_N_ELEMENTS (widget_info); i++) {
        if (widget_info[i].multiple) {
            guint count = count_type (layout, widget_info[i].type);
            g_autofree gchar *subtitle = NULL;

            if (count > 0)
                subtitle = g_strdup_printf (ngettext ("%u on the desktop", "%u on the desktop", count), count);
            else
                subtitle = g_strdup (_("Right-click one on the desktop to choose its sensors and style"));
            adw_action_row_set_subtitle (ADW_ACTION_ROW (self->widget_rows[i]), subtitle);
        } else {
            JsonObject *entry = find_entry (layout, widget_info[i].type);

            adw_switch_row_set_active (ADW_SWITCH_ROW (self->widget_rows[i]), entry != NULL);
            adw_action_row_set_subtitle (ADW_ACTION_ROW (self->widget_rows[i]),
                                         entry ? size_name (json_object_get_string_member_with_default (entry, "size", NULL)) : "");
        }
    }
    self->updating = FALSE;
}

static void
widget_switched_cb (CcWidgetsPanel *self)
{
    if (self->updating)
        return;

    for (guint i = 0; i < G_N_ELEMENTS (widget_info); i++) {
        g_autoptr(JsonArray) layout = NULL;
        gboolean active, shown;

        if (widget_info[i].multiple)
            continue;

        layout = load_layout (self);
        active = adw_switch_row_get_active (ADW_SWITCH_ROW (self->widget_rows[i]));
        shown = find_entry (layout, widget_info[i].type) != NULL;
        if (active && !shown)
            add_widget (self, i);
        else if (!active && shown)
            remove_widget (self, widget_info[i].type);
    }
}

static void
add_clicked_cb (GtkButton *button, CcWidgetsPanel *self)
{
    add_widget (self, GPOINTER_TO_UINT (g_object_get_data (G_OBJECT (button), "widget")));
}

static void
add_widget_rows (CcWidgetsPanel *self)
{
    for (guint i = 0; i < G_N_ELEMENTS (widget_info); i++) {
        GtkWidget *icon = gtk_image_new_from_icon_name (widget_info[i].icon);
        GtkWidget *row;

        if (widget_info[i].multiple) {
            GtkWidget *add = gtk_button_new_from_icon_name ("list-add-symbolic");

            row = adw_action_row_new ();
            gtk_widget_set_valign (add, GTK_ALIGN_CENTER);
            gtk_widget_add_css_class (add, "flat");
            gtk_widget_set_tooltip_text (add, _("Add a Widget"));
            g_object_set_data (G_OBJECT (add), "widget", GUINT_TO_POINTER (i));
            g_signal_connect (add, "clicked", G_CALLBACK (add_clicked_cb), self);
            adw_action_row_add_suffix (ADW_ACTION_ROW (row), add);
        } else {
            row = adw_switch_row_new ();
            g_signal_connect_swapped (row, "notify::active", G_CALLBACK (widget_switched_cb), self);
        }

        adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), _(widget_info[i].name));
        adw_action_row_add_prefix (ADW_ACTION_ROW (row), icon);
        adw_preferences_group_add (self->widgets_group, row);
        self->widget_rows[i] = row;
    }
}

static void
restore_cb (CcWidgetsPanel *self)
{
    g_settings_reset (self->settings, "layout");
}

/* ---------- weather ---------- */

static void
update_place (CcWidgetsPanel *self)
{
    g_autofree gchar *location = g_settings_get_string (self->settings, "weather-location");
    g_autoptr(JsonParser) parser = json_parser_new ();
    const gchar *label = NULL;

    if (json_parser_load_from_data (parser, location, -1, NULL) && JSON_NODE_HOLDS_OBJECT (json_parser_get_root (parser)))
        label = json_object_get_string_member_with_default (json_node_get_object (json_parser_get_root (parser)), "label", NULL);

    adw_action_row_set_subtitle (self->place_row, label ? label : _("None chosen yet"));
}

static void
clear_results (CcWidgetsPanel *self)
{
    for (guint i = 0; i < self->result_rows->len; i++)
        adw_preferences_group_remove (self->results_group, self->result_rows->pdata[i]);
    g_ptr_array_set_size (self->result_rows, 0);
    gtk_widget_set_visible (GTK_WIDGET (self->results_group), FALSE);
}

static void
add_result_row (CcWidgetsPanel *self, GtkWidget *row)
{
    adw_preferences_group_add (self->results_group, row);
    g_ptr_array_add (self->result_rows, row);
    gtk_widget_set_visible (GTK_WIDGET (self->results_group), TRUE);
}

static void
place_activated_cb (AdwActionRow *row, CcWidgetsPanel *self)
{
    g_settings_set_string (self->settings, "weather-location", g_object_get_data (G_OBJECT (row), "location"));
    gtk_editable_set_text (GTK_EDITABLE (self->search_row), "");
    clear_results (self);
}

static void
show_places (CcWidgetsPanel *self, JsonArray *places)
{
    for (guint i = 0; i < json_array_get_length (places); i++) {
        JsonObject *place = entry_at (places, i);
        g_autoptr(JsonBuilder) builder = json_builder_new ();
        g_autoptr(JsonGenerator) generator = json_generator_new ();
        g_autoptr(JsonNode) location = NULL;
        g_autoptr(GString) where = g_string_new (NULL);
        g_autofree gchar *label = NULL;
        const gchar *name, *part;
        GtkWidget *row;

        if (place == NULL || !json_object_has_member (place, "latitude") || !json_object_has_member (place, "longitude"))
            continue;
        name = json_object_get_string_member_with_default (place, "name", "");
        for (guint j = 0; j < 2; j++) {
            part = json_object_get_string_member_with_default (place, j == 0 ? "admin1" : "country", NULL);
            if (part && part[0]) {
                if (where->len)
                    g_string_append (where, ", ");
                g_string_append (where, part);
            }
        }
        label = where->len ? g_strdup_printf ("%s, %s", name, where->str) : g_strdup (name);

        /* what the extension keeps */
        json_builder_begin_object (builder);
        json_builder_set_member_name (builder, "name");
        json_builder_add_string_value (builder, name);
        json_builder_set_member_name (builder, "label");
        json_builder_add_string_value (builder, label);
        json_builder_set_member_name (builder, "latitude");
        json_builder_add_double_value (builder, json_object_get_double_member (place, "latitude"));
        json_builder_set_member_name (builder, "longitude");
        json_builder_add_double_value (builder, json_object_get_double_member (place, "longitude"));
        json_builder_end_object (builder);
        location = json_builder_get_root (builder);
        json_generator_set_root (generator, location);

        row = adw_action_row_new ();
        adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), name);
        adw_action_row_set_subtitle (ADW_ACTION_ROW (row), where->str);
        adw_action_row_add_suffix (ADW_ACTION_ROW (row), gtk_image_new_from_icon_name ("go-next-symbolic"));
        gtk_list_box_row_set_activatable (GTK_LIST_BOX_ROW (row), TRUE);
        g_object_set_data_full (G_OBJECT (row), "location", json_generator_to_data (generator, NULL), g_free);
        g_signal_connect (row, "activated", G_CALLBACK (place_activated_cb), self);
        add_result_row (self, row);
    }
}

static void
show_message (CcWidgetsPanel *self, const gchar *message)
{
    GtkWidget *row = adw_action_row_new ();

    adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), message);
    add_result_row (self, row);
}

static void
search_done_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(GBytes) bytes = soup_session_send_and_read_finish (SOUP_SESSION (source), result, &error);
    g_autoptr(JsonParser) parser = json_parser_new ();
    CcWidgetsPanel *self;
    JsonArray *places = NULL;

    if (g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED))
        return;

    self = CC_WIDGETS_PANEL (user_data);
    clear_results (self);

    if (bytes == NULL ||
        !json_parser_load_from_data (parser, g_bytes_get_data (bytes, NULL), g_bytes_get_size (bytes), &error)) {
        g_autofree gchar *message = g_strdup_printf (_("Search failed: %s"), error ? error->message : "");
        show_message (self, message);
        return;
    }

    if (JSON_NODE_HOLDS_OBJECT (json_parser_get_root (parser))) {
        JsonObject *root = json_node_get_object (json_parser_get_root (parser));

        if (json_object_has_member (root, "results"))
            places = json_object_get_array_member (root, "results");
    }

    if (places == NULL || json_array_get_length (places) == 0)
        show_message (self, _("No place found"));
    else
        show_places (self, places);
}

static void
search_cb (CcWidgetsPanel *self)
{
    g_autofree gchar *query = g_strstrip (g_strdup (gtk_editable_get_text (GTK_EDITABLE (self->search_row))));
    g_autofree gchar *escaped = NULL;
    g_autofree gchar *language = NULL;
    g_autofree gchar *url = NULL;
    g_autoptr(SoupMessage) message = NULL;

    if (query[0] == '\0')
        return;

    escaped = g_uri_escape_string (query, NULL, TRUE);
    language = g_strndup (g_get_language_names ()[0], 2);
    url = g_strdup_printf (GEOCODING_URL, escaped, language);
    message = soup_message_new ("GET", url);
    if (message == NULL)
        return;

    soup_session_send_and_read_async (self->session, message, G_PRIORITY_DEFAULT,
                                      cc_panel_get_cancellable (CC_PANEL (self)), search_done_cb, self);
}

static gboolean
unit_get_mapping (GValue *value, GVariant *variant, gpointer user_data)
{
    g_value_set_uint (value, g_strcmp0 (g_variant_get_string (variant, NULL), "fahrenheit") == 0 ? 1 : 0);
    return TRUE;
}

static GVariant *
unit_set_mapping (const GValue *value, const GVariantType *type, gpointer user_data)
{
    return g_variant_new_string (g_value_get_uint (value) == 1 ? "fahrenheit" : "celsius");
}

/* ---------- panel ---------- */

static void
cc_widgets_panel_dispose (GObject *object)
{
    CcWidgetsPanel *self = CC_WIDGETS_PANEL (object);

    g_clear_object (&self->settings);
    g_clear_object (&self->session);
    g_clear_pointer (&self->result_rows, g_ptr_array_unref);

    G_OBJECT_CLASS (cc_widgets_panel_parent_class)->dispose (object);
}

static void
cc_widgets_panel_class_init (CcWidgetsPanelClass *klass)
{
    GObjectClass *object_class = G_OBJECT_CLASS (klass);
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    object_class->dispose = cc_widgets_panel_dispose;

    gtk_widget_class_set_template_from_resource (widget_class, "/org/gnome/control-center/widgets/cc-widgets-panel.ui");

    gtk_widget_class_bind_template_child (widget_class, CcWidgetsPanel, stack);
    gtk_widget_class_bind_template_child (widget_class, CcWidgetsPanel, widgets_group);
    gtk_widget_class_bind_template_child (widget_class, CcWidgetsPanel, place_row);
    gtk_widget_class_bind_template_child (widget_class, CcWidgetsPanel, search_row);
    gtk_widget_class_bind_template_child (widget_class, CcWidgetsPanel, unit_row);
    gtk_widget_class_bind_template_child (widget_class, CcWidgetsPanel, results_group);
    gtk_widget_class_bind_template_child (widget_class, CcWidgetsPanel, island_row);
    gtk_widget_class_bind_template_child (widget_class, CcWidgetsPanel, battery_island_row);

    gtk_widget_class_bind_template_callback (widget_class, restore_cb);
    gtk_widget_class_bind_template_callback (widget_class, search_cb);
}

static void
cc_widgets_panel_init (CcWidgetsPanel *self)
{
    g_autofree gchar *extension_dir = NULL;

    g_resources_register (cc_widgets_get_resource ());

    gtk_widget_init_template (GTK_WIDGET (self));

    self->result_rows = g_ptr_array_new ();
    extension_dir = find_extension_dir ();
    if (extension_dir)
        self->settings = widgets_settings_new (extension_dir);

    if (self->settings == NULL) {
        adw_view_stack_set_visible_child_name (self->stack, "missing");
        return;
    }
    adw_view_stack_set_visible_child_name (self->stack, "settings");

    self->session = soup_session_new_with_options ("user-agent", "Widgets Hoeen (GNOME Settings)", "timeout", 15, NULL);

    add_widget_rows (self);
    update_widget_rows (self);
    g_signal_connect_object (self->settings, "changed::layout", G_CALLBACK (update_widget_rows), self, G_CONNECT_SWAPPED);

    update_place (self);
    g_signal_connect_object (self->settings, "changed::weather-location", G_CALLBACK (update_place), self, G_CONNECT_SWAPPED);

    g_settings_bind_with_mapping (self->settings, "temperature-unit", self->unit_row, "selected", G_SETTINGS_BIND_DEFAULT,
                                  unit_get_mapping, unit_set_mapping, NULL, NULL);
    g_settings_bind (self->settings, "dynamic-island", self->island_row, "active", G_SETTINGS_BIND_DEFAULT);

    /* the bubble came with Widgets Hoeen's batteries; an older copy of the extension doesn't have it */
    if (settings_has_key (self->settings, "battery-island"))
        g_settings_bind (self->settings, "battery-island", self->battery_island_row, "active", G_SETTINGS_BIND_DEFAULT);
    else
        gtk_widget_set_visible (GTK_WIDGET (self->battery_island_row), FALSE);
}

/* only there while the extension is installed */
void
cc_widgets_panel_static_init_func (void)
{
    g_autofree gchar *extension_dir = find_extension_dir ();
    CcApplication *application = CC_APPLICATION (g_application_get_default ());

    cc_shell_model_set_panel_visibility (cc_application_get_model (application), "widgets",
                                         extension_dir ? CC_PANEL_VISIBLE : CC_PANEL_HIDDEN);
}
