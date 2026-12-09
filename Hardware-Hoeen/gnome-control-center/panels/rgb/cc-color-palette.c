/* cc-color-palette.c
 *
 * Color dots in the system colors of macOS, which the MacTahoe theme uses too, and a button for any other color.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <adwaita.h>
#include <glib/gi18n.h>
#include <math.h>

#include "cc-color-palette.h"

/* ---------- swatch ---------- */

struct _CcColorSwatch {
    GtkWidget parent_instance;

    GdkRGBA rgba;
    int size;
    gboolean selected;
};

G_DEFINE_FINAL_TYPE (CcColorSwatch, cc_color_swatch, GTK_TYPE_WIDGET)

static void
append_circle (GtkSnapshot *snapshot, double x, double y, double radius, const GdkRGBA *color)
{
    g_autoptr(GskPathBuilder) builder = gsk_path_builder_new ();
    g_autoptr(GskPath) path = NULL;

    gsk_path_builder_add_circle (builder, &GRAPHENE_POINT_INIT (x, y), radius);
    path = gsk_path_builder_free_to_path (g_steal_pointer (&builder));
    gtk_snapshot_append_fill (snapshot, path, GSK_FILL_RULE_WINDING, color);
}

static void
cc_color_swatch_snapshot (GtkWidget *widget, GtkSnapshot *snapshot)
{
    CcColorSwatch *self = CC_COLOR_SWATCH (widget);
    double cx = gtk_widget_get_width (widget) / 2.0;
    double cy = gtk_widget_get_height (widget) / 2.0;
    double radius = self->size / 2.0;
    GdkRGBA fg, border, accent, background;

    gtk_widget_get_color (widget, &fg);
    border = (GdkRGBA) { fg.red, fg.green, fg.blue, 0.18 };
    adw_accent_color_to_rgba (adw_style_manager_get_accent_color (adw_style_manager_get_default ()), &accent);
    background = adw_style_manager_get_dark (adw_style_manager_get_default ())
                 ? (GdkRGBA) { 0.12, 0.12, 0.13, 1 } : (GdkRGBA) { 1, 1, 1, 1 };

    if (self->selected) {
        append_circle (snapshot, cx, cy, radius + 4, &accent);
        append_circle (snapshot, cx, cy, radius + 2, &background);
    }
    append_circle (snapshot, cx, cy, radius, &border);
    append_circle (snapshot, cx, cy, radius - 1, &self->rgba);
}

static void
cc_color_swatch_measure (GtkWidget *widget, GtkOrientation orientation, int for_size,
                         int *minimum, int *natural, int *minimum_baseline, int *natural_baseline)
{
    *minimum = *natural = CC_COLOR_SWATCH (widget)->size + 10;
}

static void
cc_color_swatch_class_init (CcColorSwatchClass *klass)
{
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    widget_class->snapshot = cc_color_swatch_snapshot;
    widget_class->measure = cc_color_swatch_measure;
    gtk_widget_class_set_css_name (widget_class, "colorswatch");
}

static void
cc_color_swatch_init (CcColorSwatch *self)
{
    self->size = 24;
    self->rgba = (GdkRGBA) { 1, 1, 1, 1 };
}

CcColorSwatch *
cc_color_swatch_new (int size)
{
    CcColorSwatch *self = g_object_new (CC_TYPE_COLOR_SWATCH, NULL);

    self->size = size;
    return self;
}

void
cc_color_swatch_set_rgba (CcColorSwatch *self, const GdkRGBA *rgba)
{
    g_return_if_fail (CC_IS_COLOR_SWATCH (self));

    self->rgba = *rgba;
    gtk_widget_queue_draw (GTK_WIDGET (self));
}

void
cc_color_swatch_set_selected (CcColorSwatch *self, gboolean selected)
{
    g_return_if_fail (CC_IS_COLOR_SWATCH (self));

    self->selected = selected;
    gtk_widget_queue_draw (GTK_WIDGET (self));
}

/* ---------- palette ---------- */

static const struct {
    const char *name;
    const char *color;
} colors[] = {
    { N_("White"), "#ffffff" },
    { N_("Warm White"), "#ffd9a8" },
    { N_("Red"), "#ff3b30" },
    { N_("Orange"), "#ff9500" },
    { N_("Yellow"), "#ffcc00" },
    { N_("Green"), "#34c759" },
    { N_("Mint"), "#00c7be" },
    { N_("Cyan"), "#32ade6" },
    { N_("Blue"), "#007aff" },
    { N_("Indigo"), "#5856d6" },
    { N_("Purple"), "#af52de" },
    { N_("Pink"), "#ff2d55" },
};

struct _CcColorPalette {
    GtkWidget parent_instance;

    GtkWidget *box;
    CcColorSwatch *swatches[G_N_ELEMENTS (colors)];
    CcColorSwatch *custom_swatch;
    GtkWidget *custom_button;
    GdkRGBA selected;
};

G_DEFINE_FINAL_TYPE (CcColorPalette, cc_color_palette, GTK_TYPE_WIDGET)

enum {
    COLOR_ACTIVATED,
    N_SIGNALS
};

static guint signals[N_SIGNALS];

static gboolean
same_color (const GdkRGBA *a, const GdkRGBA *b)
{
    return fabs (a->red - b->red) < 0.02 && fabs (a->green - b->green) < 0.02 && fabs (a->blue - b->blue) < 0.02;
}

static void
choose (CcColorPalette *self, const GdkRGBA *rgba)
{
    cc_color_palette_set_selected (self, rgba);
    g_signal_emit (self, signals[COLOR_ACTIVATED], 0, rgba);
}

static void
swatch_clicked_cb (GtkButton *button, CcColorPalette *self)
{
    GdkRGBA rgba;

    gdk_rgba_parse (&rgba, g_object_get_data (G_OBJECT (button), "color"));
    choose (self, &rgba);
}

static void
custom_chosen_cb (GObject *source, GAsyncResult *result, gpointer user_data)
{
    g_autoptr(CcColorPalette) self = user_data;
    g_autoptr(GdkRGBA) rgba = gtk_color_dialog_choose_rgba_finish (GTK_COLOR_DIALOG (source), result, NULL);

    if (rgba != NULL)
        choose (self, rgba);
}

static void
custom_clicked_cb (CcColorPalette *self)
{
    g_autoptr(GtkColorDialog) dialog = gtk_color_dialog_new ();

    gtk_color_dialog_set_with_alpha (dialog, FALSE);
    gtk_color_dialog_set_title (dialog, _("Lighting Color"));
    gtk_color_dialog_choose_rgba (dialog, GTK_WINDOW (gtk_widget_get_root (GTK_WIDGET (self))), &self->selected,
                                  NULL, custom_chosen_cb, g_object_ref (self));
}

static void
cc_color_palette_dispose (GObject *object)
{
    CcColorPalette *self = CC_COLOR_PALETTE (object);

    g_clear_pointer (&self->box, gtk_widget_unparent);

    G_OBJECT_CLASS (cc_color_palette_parent_class)->dispose (object);
}

static void
cc_color_palette_class_init (CcColorPaletteClass *klass)
{
    GObjectClass *object_class = G_OBJECT_CLASS (klass);
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    object_class->dispose = cc_color_palette_dispose;

    signals[COLOR_ACTIVATED] = g_signal_new ("color-activated", G_TYPE_FROM_CLASS (klass), G_SIGNAL_RUN_LAST,
                                             0, NULL, NULL, NULL, G_TYPE_NONE, 1,
                                             GDK_TYPE_RGBA | G_SIGNAL_TYPE_STATIC_SCOPE);

    gtk_widget_class_set_layout_manager_type (widget_class, GTK_TYPE_BIN_LAYOUT);
    gtk_widget_class_set_css_name (widget_class, "colorpalette");
}

static GtkWidget *
make_button (GtkWidget *child, const char *tooltip)
{
    GtkWidget *button = gtk_button_new ();

    gtk_button_set_child (GTK_BUTTON (button), child);
    gtk_widget_add_css_class (button, "flat");
    gtk_widget_add_css_class (button, "circular");
    gtk_widget_set_tooltip_text (button, tooltip);
    gtk_accessible_update_property (GTK_ACCESSIBLE (button), GTK_ACCESSIBLE_PROPERTY_LABEL, tooltip, -1);
    return button;
}

static void
cc_color_palette_init (CcColorPalette *self)
{
    GtkWidget *custom;
    guint i;

    self->box = adw_wrap_box_new ();
    adw_wrap_box_set_child_spacing (ADW_WRAP_BOX (self->box), 2);
    adw_wrap_box_set_line_spacing (ADW_WRAP_BOX (self->box), 2);
    gtk_widget_set_parent (self->box, GTK_WIDGET (self));

    for (i = 0; i < G_N_ELEMENTS (colors); i++) {
        GdkRGBA rgba;
        GtkWidget *button;

        gdk_rgba_parse (&rgba, colors[i].color);
        self->swatches[i] = cc_color_swatch_new (26);
        cc_color_swatch_set_rgba (self->swatches[i], &rgba);
        button = make_button (GTK_WIDGET (self->swatches[i]), _(colors[i].name));
        g_object_set_data (G_OBJECT (button), "color", (gpointer) colors[i].color);
        g_signal_connect (button, "clicked", G_CALLBACK (swatch_clicked_cb), self);
        adw_wrap_box_append (ADW_WRAP_BOX (self->box), button);
    }

    /* any other color: shows it once chosen */
    custom = gtk_box_new (GTK_ORIENTATION_HORIZONTAL, 0);
    self->custom_swatch = cc_color_swatch_new (26);
    gtk_widget_set_visible (GTK_WIDGET (self->custom_swatch), FALSE);
    gtk_box_append (GTK_BOX (custom), GTK_WIDGET (self->custom_swatch));
    gtk_box_append (GTK_BOX (custom), gtk_image_new_from_icon_name ("color-select-symbolic"));
    self->custom_button = make_button (custom, _("Other Color…"));
    g_signal_connect_swapped (self->custom_button, "clicked", G_CALLBACK (custom_clicked_cb), self);
    adw_wrap_box_append (ADW_WRAP_BOX (self->box), self->custom_button);

    self->selected = (GdkRGBA) { 1, 1, 1, 1 };
}

CcColorPalette *
cc_color_palette_new (void)
{
    return g_object_new (CC_TYPE_COLOR_PALETTE, NULL);
}

/* marks the dot of this color, or shows it next to the "other color" button; NULL marks none */
void
cc_color_palette_set_selected (CcColorPalette *self, const GdkRGBA *rgba)
{
    gboolean found = FALSE;
    guint i;

    g_return_if_fail (CC_IS_COLOR_PALETTE (self));

    if (rgba != NULL)
        self->selected = *rgba;

    for (i = 0; i < G_N_ELEMENTS (colors); i++) {
        GdkRGBA color;
        gboolean match;

        gdk_rgba_parse (&color, colors[i].color);
        match = rgba != NULL && same_color (rgba, &color);
        cc_color_swatch_set_selected (self->swatches[i], match);
        found |= match;
    }

    gtk_widget_set_visible (GTK_WIDGET (self->custom_swatch), rgba != NULL && !found);
    if (rgba != NULL && !found) {
        cc_color_swatch_set_rgba (self->custom_swatch, rgba);
        cc_color_swatch_set_selected (self->custom_swatch, TRUE);
    }
}
