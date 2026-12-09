/* cc-rgb-device-page.c
 *
 * The lighting of one device: its color, effect, brightness and speed, applied through the
 * Hoeen RGB service (hoeen-rgbd), which talks to OpenRGB.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <glib/gi18n.h>
#include <math.h>

#include "cc-color-palette.h"
#include "cc-rgb-device-page.h"

#define SLIDER_DELAY_MSEC 250

struct _CcRgbDevicePage {
    AdwNavigationPage parent_instance;

    GDBusConnection *bus;
    guint index;
    JsonObject *device;
    gint64 active;

    AdwToastOverlay *toasts;
    GtkLabel *type_label;
    AdwPreferencesGroup *color_group;
    CcColorPalette *palette;
    AdwPreferencesGroup *effect_group;
    GPtrArray *effect_checks;
    AdwPreferencesGroup *adjust_group;
    AdwActionRow *brightness_row;
    GtkScale *brightness_scale;
    AdwActionRow *speed_row;
    GtkScale *speed_scale;

    GdkRGBA color;
    GStrv mode_names;
    gboolean updating;
    guint slider_timeout_id;
};

G_DEFINE_FINAL_TYPE (CcRgbDevicePage, cc_rgb_device_page, ADW_TYPE_NAVIGATION_PAGE)

enum {
    APPLIED,
    N_SIGNALS
};

static guint signals[N_SIGNALS];

/* OpenRGB names its effects in English */
static const char *const mode_labels[] G_GNUC_UNUSED = {
    N_("Direct"), N_("Static"), N_("Off"), N_("Custom"), N_("Breathing"), N_("Flashing"), N_("Double Flash"),
    N_("Dual Flashing"), N_("Color Cycle"), N_("Spectrum Cycle"), N_("Rainbow"), N_("Rainbow Wave"),
    N_("Color Shift"), N_("Color Pulse"), N_("Color Wave"), N_("Visor"), N_("Rain"), N_("Marquee"),
    N_("Sequential"), N_("Random"), N_("Wave"), N_("Reactive"), N_("Ripple"), N_("Starlight"),
};

const char *
cc_rgb_device_icon (const char *type)
{
    static const struct {
        const char *type;
        const char *icon;
    } icons[] = {
        { "motherboard", "computer-symbolic" },
        { "dram", "media-flash-symbolic" },
        { "gpu", "video-display-symbolic" },
        { "cooler", "org.gnome.Settings-fans-symbolic" },
        { "ledstrip", "display-brightness-symbolic" },
        { "light", "display-brightness-symbolic" },
        { "keyboard", "input-keyboard-symbolic" },
        { "keypad", "input-keyboard-symbolic" },
        { "mouse", "input-mouse-symbolic" },
        { "mousemat", "input-mouse-symbolic" },
        { "headset", "audio-headset-symbolic" },
        { "headset-stand", "audio-headset-symbolic" },
        { "gamepad", "input-gaming-symbolic" },
        { "speaker", "audio-speakers-symbolic" },
        { "storage", "drive-harddisk-solidstate-symbolic" },
        { "microphone", "audio-input-microphone-symbolic" },
        { "case", "computer-symbolic" },
        { "laptop", "computer-symbolic" },
        { "monitor", "video-display-symbolic" },
    };
    guint i;

    for (i = 0; i < G_N_ELEMENTS (icons); i++) {
        if (g_strcmp0 (type, icons[i].type) == 0)
            return icons[i].icon;
    }

    return "org.gnome.Settings-rgb-symbolic";
}

const char *
cc_rgb_device_type_label (const char *type)
{
    static const struct {
        const char *type;
        const char *label;
    } labels[] = {
        { "motherboard", NC_("rgb device", "Motherboard") },
        { "dram", NC_("rgb device", "Memory") },
        { "gpu", NC_("rgb device", "Graphics Card") },
        { "cooler", NC_("rgb device", "Cooler") },
        { "ledstrip", NC_("rgb device", "LED Strip") },
        { "light", NC_("rgb device", "Light") },
        { "keyboard", NC_("rgb device", "Keyboard") },
        { "keypad", NC_("rgb device", "Keypad") },
        { "mouse", NC_("rgb device", "Mouse") },
        { "mousemat", NC_("rgb device", "Mousepad") },
        { "headset", NC_("rgb device", "Headset") },
        { "headset-stand", NC_("rgb device", "Headset Stand") },
        { "gamepad", NC_("rgb device", "Game Controller") },
        { "speaker", NC_("rgb device", "Speaker") },
        { "storage", NC_("rgb device", "Storage") },
        { "microphone", NC_("rgb device", "Microphone") },
        { "case", NC_("rgb device", "Case") },
        { "laptop", NC_("rgb device", "Laptop") },
        { "monitor", NC_("rgb device", "Monitor") },
    };
    guint i;

    for (i = 0; i < G_N_ELEMENTS (labels); i++) {
        if (g_strcmp0 (type, labels[i].type) == 0)
            return g_dpgettext2 (NULL, "rgb device", labels[i].label);
    }

    return _("Device");
}

gboolean
cc_rgb_parse_color (const char *text, GdkRGBA *rgba)
{
    return text != NULL && gdk_rgba_parse (rgba, text);
}

char *
cc_rgb_format_color (const GdkRGBA *rgba)
{
    return g_strdup_printf ("#%02x%02x%02x",
                            (int) round (CLAMP (rgba->red, 0, 1) * 255),
                            (int) round (CLAMP (rgba->green, 0, 1) * 255),
                            (int) round (CLAMP (rgba->blue, 0, 1) * 255));
}

void
cc_rgb_call (GDBusConnection *bus, const char *method, GVariant *parameters, GAsyncReadyCallback callback, gpointer user_data)
{
    g_dbus_connection_call (bus, CC_RGB_BUS_NAME, CC_RGB_OBJECT_PATH, CC_RGB_INTERFACE, method, parameters,
                            NULL, G_DBUS_CALL_FLAGS_NONE, 10000, NULL, callback, user_data);
}

static JsonObject *
get_mode (JsonObject *device, gint64 index)
{
    JsonArray *modes = device ? json_object_get_array_member (device, "modes") : NULL;

    if (modes == NULL || index < 0 || index >= json_array_get_length (modes))
        return NULL;

    return json_array_get_object_element (modes, index);
}

static gboolean
mode_has (JsonObject *mode, gint64 flags)
{
    return mode != NULL && (json_object_get_int_member_with_default (mode, "flags", 0) & flags) != 0;
}

/* sliders show 0–100 % of the mode's range, which some devices count backwards */
static double
to_percent (JsonObject *mode, const char *value, const char *min, const char *max)
{
    double low = json_object_get_int_member_with_default (mode, min, 0);
    double high = json_object_get_int_member_with_default (mode, max, 100);
    double current = json_object_get_int_member_with_default (mode, value, 0);

    if (high == low)
        return 100;
    return CLAMP ((current - low) / (high - low) * 100.0, 0, 100);
}

static gint64
from_percent (JsonObject *mode, double percent, const char *min, const char *max)
{
    double low = json_object_get_int_member_with_default (mode, min, 0);
    double high = json_object_get_int_member_with_default (mode, max, 100);

    return (gint64) round (low + (high - low) * percent / 100.0);
}

/* ---------- applying changes ---------- */

static void
set_device_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(CcRgbDevicePage) self = user_data;
    g_autoptr(GVariant) reply = NULL;
    g_autoptr(GError) error = NULL;

    reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, &error);
    if (reply == NULL) {
        g_autofree char *message = NULL;

        g_dbus_error_strip_remote_error (error);
        message = g_strdup_printf (_("Could not change the lighting: %s"), error->message);
        adw_toast_overlay_add_toast (self->toasts, adw_toast_new (message));
    }

    g_signal_emit (self, signals[APPLIED], 0);
}

/* the active effect, with the color chosen here where the effect has one */
static JsonBuilder *
begin_settings (CcRgbDevicePage *self)
{
    JsonBuilder *builder = json_builder_new ();

    json_builder_begin_object (builder);
    json_builder_set_member_name (builder, "mode");
    json_builder_add_int_value (builder, self->active);
    if (mode_has (get_mode (self->device, self->active), CC_RGB_HAS_COLOR)) {
        g_autofree char *color = cc_rgb_format_color (&self->color);

        json_builder_set_member_name (builder, "color");
        json_builder_add_string_value (builder, color);
    }
    return builder;
}

static void
send_settings (CcRgbDevicePage *self, JsonBuilder *builder)
{
    g_autoptr(JsonNode) root = NULL;
    g_autofree char *json = NULL;

    json_builder_end_object (builder);
    root = json_builder_get_root (builder);
    json = json_to_string (root, FALSE);
    cc_rgb_call (self->bus, "SetDevice", g_variant_new ("(us)", self->index, json), set_device_cb, g_object_ref (self));
}

static void
update_controls (CcRgbDevicePage *self)
{
    JsonObject *mode = get_mode (self->device, self->active);
    gboolean has_brightness = mode_has (mode, CC_RGB_HAS_BRIGHTNESS);
    gboolean has_speed = mode_has (mode, CC_RGB_HAS_SPEED);
    gboolean was_updating = self->updating;

    gtk_widget_set_visible (GTK_WIDGET (self->color_group), mode_has (mode, CC_RGB_HAS_COLOR));
    gtk_widget_set_visible (GTK_WIDGET (self->brightness_row), has_brightness);
    gtk_widget_set_visible (GTK_WIDGET (self->speed_row), has_speed);
    gtk_widget_set_visible (GTK_WIDGET (self->adjust_group), has_brightness || has_speed);

    if (mode == NULL || self->slider_timeout_id != 0)
        return;

    self->updating = TRUE;
    if (has_brightness)
        gtk_range_set_value (GTK_RANGE (self->brightness_scale), to_percent (mode, "brightness", "brightness_min", "brightness_max"));
    if (has_speed)
        gtk_range_set_value (GTK_RANGE (self->speed_scale), to_percent (mode, "speed", "speed_min", "speed_max"));
    self->updating = was_updating;
}

static void
effect_toggled_cb (GtkCheckButton *check, CcRgbDevicePage *self)
{
    g_autoptr(JsonBuilder) builder = NULL;

    if (self->updating || !gtk_check_button_get_active (check))
        return;

    self->active = GPOINTER_TO_INT (g_object_get_data (G_OBJECT (check), "mode-index"));
    update_controls (self);
    builder = begin_settings (self);
    send_settings (self, builder);
}

static void
color_activated_cb (CcColorPalette *palette, const GdkRGBA *rgba, CcRgbDevicePage *self)
{
    g_autoptr(JsonBuilder) builder = NULL;

    self->color = *rgba;
    builder = begin_settings (self);
    send_settings (self, builder);
}

static gboolean
send_sliders_cb (gpointer user_data)
{
    CcRgbDevicePage *self = user_data;
    JsonObject *mode = get_mode (self->device, self->active);
    g_autoptr(JsonBuilder) builder = NULL;

    self->slider_timeout_id = 0;
    if (mode == NULL)
        return G_SOURCE_REMOVE;

    builder = begin_settings (self);
    if (mode_has (mode, CC_RGB_HAS_BRIGHTNESS)) {
        json_builder_set_member_name (builder, "brightness");
        json_builder_add_int_value (builder, from_percent (mode, gtk_range_get_value (GTK_RANGE (self->brightness_scale)),
                                                           "brightness_min", "brightness_max"));
    }
    if (mode_has (mode, CC_RGB_HAS_SPEED)) {
        json_builder_set_member_name (builder, "speed");
        json_builder_add_int_value (builder, from_percent (mode, gtk_range_get_value (GTK_RANGE (self->speed_scale)),
                                                           "speed_min", "speed_max"));
    }
    send_settings (self, builder);
    return G_SOURCE_REMOVE;
}

static void
slider_changed_cb (CcRgbDevicePage *self)
{
    if (self->updating)
        return;

    g_clear_handle_id (&self->slider_timeout_id, g_source_remove);
    self->slider_timeout_id = g_timeout_add (SLIDER_DELAY_MSEC, send_sliders_cb, self);
}

/* ---------- filling in values from the service ---------- */

static void
rebuild_effects (CcRgbDevicePage *self, GStrv names)
{
    GtkCheckButton *first = NULL;
    guint i;

    for (i = 0; i < self->effect_checks->len; i++)
        adw_preferences_group_remove (self->effect_group,
                                      gtk_widget_get_ancestor (self->effect_checks->pdata[i], ADW_TYPE_ACTION_ROW));
    g_ptr_array_set_size (self->effect_checks, 0);

    for (i = 0; names[i] != NULL; i++) {
        AdwActionRow *row = ADW_ACTION_ROW (adw_action_row_new ());
        GtkWidget *check = gtk_check_button_new ();

        if (first == NULL)
            first = GTK_CHECK_BUTTON (check);
        else
            gtk_check_button_set_group (GTK_CHECK_BUTTON (check), first);
        g_object_set_data (G_OBJECT (check), "mode-index", GINT_TO_POINTER (i));
        gtk_widget_set_valign (check, GTK_ALIGN_CENTER);
        g_signal_connect (check, "toggled", G_CALLBACK (effect_toggled_cb), self);

        adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), _(names[i]));
        adw_action_row_add_prefix (row, check);
        adw_action_row_set_activatable_widget (row, check);
        adw_preferences_group_add (self->effect_group, GTK_WIDGET (row));
        g_ptr_array_add (self->effect_checks, check);
    }
}

void
cc_rgb_device_page_update (CcRgbDevicePage *self, JsonObject *device)
{
    JsonArray *modes = json_object_get_array_member (device, "modes");
    g_autoptr(GStrvBuilder) names_builder = g_strv_builder_new ();
    g_auto(GStrv) names = NULL;
    GdkRGBA rgba;
    guint i;

    g_return_if_fail (CC_IS_RGB_DEVICE_PAGE (self));

    g_clear_pointer (&self->device, json_object_unref);
    self->device = json_object_ref (device);

    for (i = 0; modes != NULL && i < json_array_get_length (modes); i++)
        g_strv_builder_add (names_builder, json_object_get_string_member (json_array_get_object_element (modes, i), "name"));
    names = g_strv_builder_end (names_builder);

    self->updating = TRUE;
    if (self->mode_names == NULL || !g_strv_equal ((const char * const *) self->mode_names, (const char * const *) names)) {
        rebuild_effects (self, names);
        g_strfreev (self->mode_names);
        self->mode_names = g_steal_pointer (&names);
    }

    self->active = json_object_get_int_member_with_default (device, "active_mode", 0);
    if (self->active >= 0 && self->active < self->effect_checks->len)
        gtk_check_button_set_active (self->effect_checks->pdata[self->active], TRUE);

    if (cc_rgb_parse_color (json_object_get_string_member_with_default (device, "color", NULL), &rgba)) {
        self->color = rgba;
        cc_color_palette_set_selected (self->palette, &rgba);
    }
    self->updating = FALSE;

    update_controls (self);
}

/* ---------- building the page ---------- */

static char *
format_percent (GtkScale *scale, double value, gpointer user_data)
{
    return g_strdup_printf ("%.0f %%", value);
}

static GtkScale *
add_slider_row (CcRgbDevicePage *self, const char *title, AdwActionRow **row_out)
{
    AdwActionRow *row = ADW_ACTION_ROW (adw_action_row_new ());
    GtkScale *scale = GTK_SCALE (gtk_scale_new_with_range (GTK_ORIENTATION_HORIZONTAL, 0, 100, 1));

    adw_preferences_row_set_title (ADW_PREFERENCES_ROW (row), title);
    gtk_scale_set_draw_value (scale, TRUE);
    gtk_scale_set_value_pos (scale, GTK_POS_LEFT);
    gtk_scale_set_format_value_func (scale, format_percent, NULL, NULL);
    gtk_widget_set_hexpand (GTK_WIDGET (scale), TRUE);
    gtk_widget_set_size_request (GTK_WIDGET (scale), 240, -1);
    g_signal_connect_swapped (scale, "value-changed", G_CALLBACK (slider_changed_cb), self);
    adw_action_row_add_suffix (row, GTK_WIDGET (scale));
    adw_preferences_group_add (self->adjust_group, GTK_WIDGET (row));
    *row_out = row;
    return scale;
}

static GtkWidget *
build_hero (CcRgbDevicePage *self, JsonObject *device, const char *title)
{
    GtkWidget *card = gtk_box_new (GTK_ORIENTATION_HORIZONTAL, 16);
    GtkWidget *text = gtk_box_new (GTK_ORIENTATION_VERTICAL, 2);
    GtkWidget *icon = gtk_image_new_from_icon_name (
        cc_rgb_device_icon (json_object_get_string_member_with_default (device, "type", NULL)));
    GtkWidget *name = gtk_label_new (title);
    const char *vendor = json_object_get_string_member_with_default (device, "vendor", "");
    const char *type = cc_rgb_device_type_label (json_object_get_string_member_with_default (device, "type", NULL));
    g_autofree char *subtitle = *vendor != '\0' ? g_strdup_printf ("%s · %s", type, vendor) : g_strdup (type);

    gtk_widget_add_css_class (card, "card");
    gtk_image_set_pixel_size (GTK_IMAGE (icon), 40);
    gtk_widget_set_margin_start (icon, 20);
    gtk_widget_set_margin_top (icon, 18);
    gtk_widget_set_margin_bottom (icon, 18);

    gtk_widget_add_css_class (name, "title-3");
    gtk_label_set_xalign (GTK_LABEL (name), 0);
    gtk_label_set_wrap (GTK_LABEL (name), TRUE);
    self->type_label = GTK_LABEL (gtk_label_new (subtitle));
    gtk_widget_add_css_class (GTK_WIDGET (self->type_label), "dim-label");
    gtk_label_set_xalign (self->type_label, 0);

    gtk_widget_set_valign (text, GTK_ALIGN_CENTER);
    gtk_widget_set_margin_end (text, 20);
    gtk_box_append (GTK_BOX (text), name);
    gtk_box_append (GTK_BOX (text), GTK_WIDGET (self->type_label));
    gtk_box_append (GTK_BOX (card), icon);
    gtk_box_append (GTK_BOX (card), text);
    return card;
}

static void
cc_rgb_device_page_dispose (GObject *object)
{
    CcRgbDevicePage *self = CC_RGB_DEVICE_PAGE (object);

    g_clear_handle_id (&self->slider_timeout_id, g_source_remove);
    g_clear_object (&self->bus);
    g_clear_pointer (&self->device, json_object_unref);
    g_clear_pointer (&self->effect_checks, g_ptr_array_unref);

    G_OBJECT_CLASS (cc_rgb_device_page_parent_class)->dispose (object);
}

static void
cc_rgb_device_page_finalize (GObject *object)
{
    g_strfreev (CC_RGB_DEVICE_PAGE (object)->mode_names);

    G_OBJECT_CLASS (cc_rgb_device_page_parent_class)->finalize (object);
}

static void
cc_rgb_device_page_class_init (CcRgbDevicePageClass *klass)
{
    GObjectClass *object_class = G_OBJECT_CLASS (klass);

    object_class->dispose = cc_rgb_device_page_dispose;
    object_class->finalize = cc_rgb_device_page_finalize;

    signals[APPLIED] = g_signal_new ("applied", G_TYPE_FROM_CLASS (klass), G_SIGNAL_RUN_LAST,
                                     0, NULL, NULL, NULL, G_TYPE_NONE, 0);
}

static void
cc_rgb_device_page_init (CcRgbDevicePage *self)
{
    self->effect_checks = g_ptr_array_new ();
    self->color = (GdkRGBA) { 1, 1, 1, 1 };
}

CcRgbDevicePage *
cc_rgb_device_page_new (GDBusConnection *bus, JsonObject *device, const char *title)
{
    CcRgbDevicePage *self = g_object_new (CC_TYPE_RGB_DEVICE_PAGE, "tag", "rgb-device", "title", title, NULL);
    AdwToolbarView *toolbar = ADW_TOOLBAR_VIEW (adw_toolbar_view_new ());
    AdwPreferencesPage *page = ADW_PREFERENCES_PAGE (adw_preferences_page_new ());
    AdwPreferencesGroup *group;
    GtkWidget *palette_row;

    self->bus = g_object_ref (bus);
    self->index = json_object_get_int_member (device, "index");

    adw_toolbar_view_add_top_bar (toolbar, adw_header_bar_new ());
    self->toasts = ADW_TOAST_OVERLAY (adw_toast_overlay_new ());
    adw_toast_overlay_set_child (self->toasts, GTK_WIDGET (page));
    adw_toolbar_view_set_content (toolbar, GTK_WIDGET (self->toasts));
    adw_navigation_page_set_child (ADW_NAVIGATION_PAGE (self), GTK_WIDGET (toolbar));

    group = ADW_PREFERENCES_GROUP (adw_preferences_group_new ());
    adw_preferences_group_add (group, build_hero (self, device, title));
    adw_preferences_page_add (page, group);

    self->color_group = ADW_PREFERENCES_GROUP (adw_preferences_group_new ());
    adw_preferences_group_set_title (self->color_group, _("Color"));
    self->palette = cc_color_palette_new ();
    g_object_set (self->palette, "margin-top", 8, "margin-bottom", 8, "margin-start", 8, "margin-end", 8, NULL);
    g_signal_connect (self->palette, "color-activated", G_CALLBACK (color_activated_cb), self);
    palette_row = gtk_list_box_row_new ();
    gtk_list_box_row_set_activatable (GTK_LIST_BOX_ROW (palette_row), FALSE);
    gtk_list_box_row_set_selectable (GTK_LIST_BOX_ROW (palette_row), FALSE);
    gtk_list_box_row_set_child (GTK_LIST_BOX_ROW (palette_row), GTK_WIDGET (self->palette));
    adw_preferences_group_add (self->color_group, palette_row);
    adw_preferences_page_add (page, self->color_group);

    self->effect_group = ADW_PREFERENCES_GROUP (adw_preferences_group_new ());
    adw_preferences_group_set_title (self->effect_group, _("Effect"));
    adw_preferences_page_add (page, self->effect_group);

    self->adjust_group = ADW_PREFERENCES_GROUP (adw_preferences_group_new ());
    self->brightness_scale = add_slider_row (self, _("Brightness"), &self->brightness_row);
    self->speed_scale = add_slider_row (self, _("Speed"), &self->speed_row);
    adw_preferences_page_add (page, self->adjust_group);

    cc_rgb_device_page_update (self, device);
    return self;
}

guint
cc_rgb_device_page_get_index (CcRgbDevicePage *self)
{
    g_return_val_if_fail (CC_IS_RGB_DEVICE_PAGE (self), 0);

    return self->index;
}
