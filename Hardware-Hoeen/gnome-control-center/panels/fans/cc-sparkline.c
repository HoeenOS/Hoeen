/* cc-sparkline.c
 *
 * A small line chart of the last values (one per second), drawn in the accent color.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <adwaita.h>
#include <math.h>

#include "cc-sparkline.h"

struct _CcSparkline {
    GtkWidget parent_instance;

    double values[CC_SPARKLINE_MAX_VALUES];
    guint n_values;
    guint first;

    double min;
    double max;
};

G_DEFINE_FINAL_TYPE (CcSparkline, cc_sparkline, GTK_TYPE_WIDGET)

static double
value_at (CcSparkline *self, guint i)
{
    return self->values[(self->first + i) % CC_SPARKLINE_MAX_VALUES];
}

static void
cc_sparkline_snapshot (GtkWidget *widget, GtkSnapshot *snapshot)
{
    CcSparkline *self = CC_SPARKLINE (widget);
    double width = gtk_widget_get_width (widget);
    double height = gtk_widget_get_height (widget);
    double low = self->min, high = self->max, step;
    g_autoptr(GskPathBuilder) line = NULL;
    g_autoptr(GskPathBuilder) area = NULL;
    g_autoptr(GskPath) line_path = NULL;
    g_autoptr(GskPath) area_path = NULL;
    g_autoptr(GskStroke) stroke = NULL;
    GdkRGBA accent, fill;
    guint i;

    if (self->n_values < 2 || width <= 0 || height <= 0)
        return;

    /* the range grows with values outside of it */
    if (isnan (low) || isnan (high))
        low = high = value_at (self, 0);
    for (i = 0; i < self->n_values; i++) {
        low = MIN (low, value_at (self, i));
        high = MAX (high, value_at (self, i));
    }
    if (high - low < 1)
        high = low + 1;
    /* some room above, so a steady value is a line and not a full block */
    high += (high - low) * 0.25;

    adw_accent_color_to_rgba (adw_style_manager_get_accent_color (adw_style_manager_get_default ()), &accent);
    fill = (GdkRGBA) { accent.red, accent.green, accent.blue, 0.18 };

    /* the newest value sits at the right edge, a full history spans the width */
    step = width / (CC_SPARKLINE_MAX_VALUES - 1);
    line = gsk_path_builder_new ();
    area = gsk_path_builder_new ();
    for (i = 0; i < self->n_values; i++) {
        double x = width - (self->n_values - 1 - i) * step;
        double y = 1.5 + (1.0 - (value_at (self, i) - low) / (high - low)) * (height - 3);

        if (i == 0) {
            gsk_path_builder_move_to (line, x, y);
            gsk_path_builder_move_to (area, x, height);
        } else {
            gsk_path_builder_line_to (line, x, y);
        }
        gsk_path_builder_line_to (area, x, y);
    }
    gsk_path_builder_line_to (area, width, height);
    gsk_path_builder_close (area);

    area_path = gsk_path_builder_free_to_path (g_steal_pointer (&area));
    gtk_snapshot_append_fill (snapshot, area_path, GSK_FILL_RULE_WINDING, &fill);

    line_path = gsk_path_builder_free_to_path (g_steal_pointer (&line));
    stroke = gsk_stroke_new (1.5);
    gsk_stroke_set_line_join (stroke, GSK_LINE_JOIN_ROUND);
    gtk_snapshot_append_stroke (snapshot, line_path, stroke, &accent);
}

static void
cc_sparkline_measure (GtkWidget *widget, GtkOrientation orientation, int for_size,
                      int *minimum, int *natural, int *minimum_baseline, int *natural_baseline)
{
    *minimum = orientation == GTK_ORIENTATION_HORIZONTAL ? 60 : 28;
    *natural = orientation == GTK_ORIENTATION_HORIZONTAL ? 160 : 36;
}

static void
cc_sparkline_class_init (CcSparklineClass *klass)
{
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    widget_class->snapshot = cc_sparkline_snapshot;
    widget_class->measure = cc_sparkline_measure;
    gtk_widget_class_set_css_name (widget_class, "sparkline");
    gtk_widget_class_set_accessible_role (widget_class, GTK_ACCESSIBLE_ROLE_IMG);
}

static void
cc_sparkline_init (CcSparkline *self)
{
    self->min = NAN;
    self->max = NAN;
}

CcSparkline *
cc_sparkline_new (void)
{
    return g_object_new (CC_TYPE_SPARKLINE, NULL);
}

void
cc_sparkline_add_value (CcSparkline *self, double value)
{
    g_return_if_fail (CC_IS_SPARKLINE (self));

    if (isnan (value))
        return;

    if (self->n_values < CC_SPARKLINE_MAX_VALUES) {
        self->values[(self->first + self->n_values) % CC_SPARKLINE_MAX_VALUES] = value;
        self->n_values++;
    } else {
        self->values[self->first] = value;
        self->first = (self->first + 1) % CC_SPARKLINE_MAX_VALUES;
    }
    gtk_widget_queue_draw (GTK_WIDGET (self));
}

void
cc_sparkline_set_values (CcSparkline *self, const double *values, guint n_values)
{
    guint i;

    g_return_if_fail (CC_IS_SPARKLINE (self));

    self->n_values = 0;
    self->first = 0;
    for (i = n_values > CC_SPARKLINE_MAX_VALUES ? n_values - CC_SPARKLINE_MAX_VALUES : 0; i < n_values; i++)
        cc_sparkline_add_value (self, values[i]);
    gtk_widget_queue_draw (GTK_WIDGET (self));
}

/* the smallest range shown, so small changes don't look like big jumps */
void
cc_sparkline_set_range (CcSparkline *self, double min, double max)
{
    g_return_if_fail (CC_IS_SPARKLINE (self));

    self->min = min;
    self->max = max;
    gtk_widget_queue_draw (GTK_WIDGET (self));
}
