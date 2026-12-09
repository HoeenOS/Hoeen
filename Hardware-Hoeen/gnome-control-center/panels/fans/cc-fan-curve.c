/* cc-fan-curve.c
 *
 * A fan curve editor: fan power over temperature, with points that can be dragged.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <adwaita.h>
#include <glib/gi18n.h>
#include <math.h>
#include <string.h>

#include "cc-fan-curve.h"

#define TEMP_MIN 20.0
#define TEMP_MAX 100.0
#define MARGIN_LEFT 44.0
#define MARGIN_RIGHT 14.0
#define MARGIN_TOP 14.0
#define MARGIN_BOTTOM 28.0
#define POINT_RADIUS 6.0
#define GRAB_DISTANCE 16.0

struct _CcFanCurve {
    GtkWidget parent_instance;

    double temps[CC_FAN_CURVE_MAX_POINTS];
    double percents[CC_FAN_CURVE_MAX_POINTS];
    guint n_points;

    double current_temp;
    double current_percent;
    double min_percent;

    int drag_point;
    double drag_start_x;
    double drag_start_y;
    gboolean moved;
};

G_DEFINE_FINAL_TYPE (CcFanCurve, cc_fan_curve, GTK_TYPE_WIDGET)

enum {
    CHANGED,
    N_SIGNALS
};

static guint signals[N_SIGNALS];

static void
get_plot_area (CcFanCurve *self, graphene_rect_t *area)
{
    double width = gtk_widget_get_width (GTK_WIDGET (self));
    double height = gtk_widget_get_height (GTK_WIDGET (self));

    graphene_rect_init (area, MARGIN_LEFT, MARGIN_TOP,
                        MAX (1.0, width - MARGIN_LEFT - MARGIN_RIGHT),
                        MAX (1.0, height - MARGIN_TOP - MARGIN_BOTTOM));
}

static double
temp_to_x (const graphene_rect_t *area, double temp)
{
    return area->origin.x + (CLAMP (temp, TEMP_MIN, TEMP_MAX) - TEMP_MIN) / (TEMP_MAX - TEMP_MIN) * area->size.width;
}

static double
percent_to_y (const graphene_rect_t *area, double percent)
{
    return area->origin.y + (1.0 - CLAMP (percent, 0.0, 100.0) / 100.0) * area->size.height;
}

static void
append_label (GtkSnapshot *snapshot, GtkWidget *widget, const char *text, double x, double y,
              double align_x, const GdkRGBA *color)
{
    g_autoptr(PangoLayout) layout = gtk_widget_create_pango_layout (widget, text);
    int width, height;

    pango_layout_get_pixel_size (layout, &width, &height);
    gtk_snapshot_save (snapshot);
    gtk_snapshot_translate (snapshot, &GRAPHENE_POINT_INIT (x - width * align_x, y - height / 2.0));
    gtk_snapshot_append_layout (snapshot, layout, color);
    gtk_snapshot_restore (snapshot);
}

static void
stroke_path (GtkSnapshot *snapshot, GskPathBuilder *builder, double width, const GdkRGBA *color, gboolean dashed)
{
    g_autoptr(GskPath) path = gsk_path_builder_free_to_path (builder);
    g_autoptr(GskStroke) stroke = gsk_stroke_new (width);

    if (dashed) {
        const float dash[] = { 4, 4 };
        gsk_stroke_set_dash (stroke, dash, G_N_ELEMENTS (dash));
    }
    gsk_stroke_set_line_join (stroke, GSK_LINE_JOIN_ROUND);
    gtk_snapshot_append_stroke (snapshot, path, stroke, color);
}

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
cc_fan_curve_snapshot (GtkWidget *widget, GtkSnapshot *snapshot)
{
    CcFanCurve *self = CC_FAN_CURVE (widget);
    AdwStyleManager *style_manager = adw_style_manager_get_default ();
    graphene_rect_t area;
    GdkRGBA fg, grid, label, accent, fill, point_border;
    GskPathBuilder *builder;
    double temp, percent;
    guint i;

    get_plot_area (self, &area);
    gtk_widget_get_color (widget, &fg);
    adw_accent_color_to_rgba (adw_style_manager_get_accent_color (style_manager), &accent);
    grid = (GdkRGBA) { fg.red, fg.green, fg.blue, 0.1 };
    label = (GdkRGBA) { fg.red, fg.green, fg.blue, 0.55 };
    fill = (GdkRGBA) { accent.red, accent.green, accent.blue, 0.18 };
    point_border = adw_style_manager_get_dark (style_manager) ? (GdkRGBA) { 0.12, 0.12, 0.13, 1 } : (GdkRGBA) { 1, 1, 1, 1 };

    /* grid every 10 °C and 20 %, labels every 20 °C and 50 % */
    builder = gsk_path_builder_new ();
    for (temp = TEMP_MIN; temp <= TEMP_MAX; temp += 10) {
        gsk_path_builder_move_to (builder, temp_to_x (&area, temp), area.origin.y);
        gsk_path_builder_line_to (builder, temp_to_x (&area, temp), area.origin.y + area.size.height);
    }
    for (percent = 0; percent <= 100; percent += 20) {
        gsk_path_builder_move_to (builder, area.origin.x, percent_to_y (&area, percent));
        gsk_path_builder_line_to (builder, area.origin.x + area.size.width, percent_to_y (&area, percent));
    }
    stroke_path (snapshot, builder, 1, &grid, FALSE);

    for (temp = TEMP_MIN; temp <= TEMP_MAX; temp += 20) {
        g_autofree char *text = g_strdup_printf ("%.0f °C", temp);
        append_label (snapshot, widget, text, temp_to_x (&area, temp), area.origin.y + area.size.height + MARGIN_BOTTOM / 2 + 2,
                      temp == TEMP_MIN ? 0.0 : temp == TEMP_MAX ? 1.0 : 0.5, &label);
    }
    for (percent = 0; percent <= 100; percent += 50) {
        g_autofree char *text = g_strdup_printf ("%.0f %%", percent);
        append_label (snapshot, widget, text, area.origin.x - 8, percent_to_y (&area, percent), 1.0, &label);
    }

    /* below its minimum the graphics driver takes over and stops the fans while cool */
    if (self->min_percent > 0) {
        GdkRGBA band = { fg.red, fg.green, fg.blue, 0.06 };
        double top = percent_to_y (&area, self->min_percent);

        gtk_snapshot_append_color (snapshot, &band,
                                   &GRAPHENE_RECT_INIT (area.origin.x, top, area.size.width, area.origin.y + area.size.height - top));
        append_label (snapshot, widget, _("Driver control, fans stop when cool"), area.origin.x + 8,
                      top + (area.origin.y + area.size.height - top) / 2, 0.0, &label);
    }

    if (self->n_points == 0)
        return;

    /* the curve stays flat before the first and after the last point */
    builder = gsk_path_builder_new ();
    gsk_path_builder_move_to (builder, temp_to_x (&area, TEMP_MIN), percent_to_y (&area, 0));
    gsk_path_builder_line_to (builder, temp_to_x (&area, TEMP_MIN), percent_to_y (&area, self->percents[0]));
    for (i = 0; i < self->n_points; i++)
        gsk_path_builder_line_to (builder, temp_to_x (&area, self->temps[i]), percent_to_y (&area, self->percents[i]));
    gsk_path_builder_line_to (builder, temp_to_x (&area, TEMP_MAX), percent_to_y (&area, self->percents[self->n_points - 1]));
    gsk_path_builder_line_to (builder, temp_to_x (&area, TEMP_MAX), percent_to_y (&area, 0));
    gsk_path_builder_close (builder);
    {
        g_autoptr(GskPath) path = gsk_path_builder_free_to_path (builder);
        gtk_snapshot_append_fill (snapshot, path, GSK_FILL_RULE_WINDING, &fill);
    }

    builder = gsk_path_builder_new ();
    gsk_path_builder_move_to (builder, temp_to_x (&area, TEMP_MIN), percent_to_y (&area, self->percents[0]));
    for (i = 0; i < self->n_points; i++)
        gsk_path_builder_line_to (builder, temp_to_x (&area, self->temps[i]), percent_to_y (&area, self->percents[i]));
    gsk_path_builder_line_to (builder, temp_to_x (&area, TEMP_MAX), percent_to_y (&area, self->percents[self->n_points - 1]));
    stroke_path (snapshot, builder, 2.5, &accent, FALSE);

    /* where the fan is right now */
    if (!isnan (self->current_temp)) {
        double x = temp_to_x (&area, self->current_temp);

        builder = gsk_path_builder_new ();
        gsk_path_builder_move_to (builder, x, area.origin.y);
        gsk_path_builder_line_to (builder, x, area.origin.y + area.size.height);
        stroke_path (snapshot, builder, 1, &label, TRUE);

        if (!isnan (self->current_percent)) {
            append_circle (snapshot, x, percent_to_y (&area, self->current_percent), 4.5, &point_border);
            append_circle (snapshot, x, percent_to_y (&area, self->current_percent), 3, &fg);
        }
    }

    for (i = 0; i < self->n_points; i++) {
        double x = temp_to_x (&area, self->temps[i]);
        double y = percent_to_y (&area, self->percents[i]);
        double radius = (int) i == self->drag_point ? POINT_RADIUS + 2 : POINT_RADIUS;

        append_circle (snapshot, x, y, radius + 2, &point_border);
        append_circle (snapshot, x, y, radius, &accent);
    }

    /* the dragged point's values */
    if (self->drag_point >= 0) {
        g_autofree char *text = g_strdup_printf ("%.0f °C · %.0f %%", self->temps[self->drag_point], self->percents[self->drag_point]);
        double x = temp_to_x (&area, self->temps[self->drag_point]);
        double y = percent_to_y (&area, self->percents[self->drag_point]);
        double align = x > area.origin.x + area.size.width * 0.8 ? 1.0 : x < area.origin.x + area.size.width * 0.2 ? 0.0 : 0.5;
        double label_y = y - 24 < area.origin.y + 8 ? y + 24 : y - 24;

        append_label (snapshot, widget, text, x, label_y, align, &fg);
    }
}

static void
drag_begin_cb (GtkGestureDrag *gesture, double x, double y, CcFanCurve *self)
{
    graphene_rect_t area;
    double best = GRAB_DISTANCE;
    guint i;

    get_plot_area (self, &area);
    self->drag_point = -1;
    for (i = 0; i < self->n_points; i++) {
        double distance = hypot (temp_to_x (&area, self->temps[i]) - x, percent_to_y (&area, self->percents[i]) - y);

        if (distance < best) {
            best = distance;
            self->drag_point = i;
        }
    }

    if (self->drag_point < 0) {
        gtk_gesture_set_state (GTK_GESTURE (gesture), GTK_EVENT_SEQUENCE_DENIED);
        return;
    }

    gtk_gesture_set_state (GTK_GESTURE (gesture), GTK_EVENT_SEQUENCE_CLAIMED);
    self->drag_start_x = temp_to_x (&area, self->temps[self->drag_point]);
    self->drag_start_y = percent_to_y (&area, self->percents[self->drag_point]);
    self->moved = FALSE;
    gtk_widget_queue_draw (GTK_WIDGET (self));
}

static void
drag_update_cb (GtkGestureDrag *gesture, double offset_x, double offset_y, CcFanCurve *self)
{
    graphene_rect_t area;
    double low, high, temp, percent;
    int i = self->drag_point;

    if (i < 0)
        return;

    get_plot_area (self, &area);
    temp = TEMP_MIN + (self->drag_start_x + offset_x - area.origin.x) / area.size.width * (TEMP_MAX - TEMP_MIN);
    percent = (1.0 - (self->drag_start_y + offset_y - area.origin.y) / area.size.height) * 100.0;

    /* a point stays between its neighbours */
    low = i > 0 ? self->temps[i - 1] + 1 : TEMP_MIN;
    high = i + 1 < (int) self->n_points ? self->temps[i + 1] - 1 : TEMP_MAX;

    self->temps[i] = round (CLAMP (temp, low, high));
    self->percents[i] = round (CLAMP (percent, 0, 100));
    self->moved = TRUE;
    gtk_widget_queue_draw (GTK_WIDGET (self));
}

static void
drag_end_cb (GtkGestureDrag *gesture, double offset_x, double offset_y, CcFanCurve *self)
{
    gboolean moved = self->moved;

    self->drag_point = -1;
    self->moved = FALSE;
    gtk_widget_queue_draw (GTK_WIDGET (self));
    if (moved)
        g_signal_emit (self, signals[CHANGED], 0);
}

static int
point_at (CcFanCurve *self, double x, double y)
{
    graphene_rect_t area;
    double best = GRAB_DISTANCE;
    int found = -1;
    guint i;

    get_plot_area (self, &area);
    for (i = 0; i < self->n_points; i++) {
        double distance = hypot (temp_to_x (&area, self->temps[i]) - x, percent_to_y (&area, self->percents[i]) - y);

        if (distance < best) {
            best = distance;
            found = i;
        }
    }

    return found;
}

static void
click_pressed_cb (GtkGestureClick *gesture, int n_press, double x, double y, CcFanCurve *self)
{
    guint button = gtk_gesture_single_get_current_button (GTK_GESTURE_SINGLE (gesture));
    int point = point_at (self, x, y);
    graphene_rect_t area;
    double temp, percent;
    guint i;

    if (button == GDK_BUTTON_SECONDARY) {
        if (point < 0 || self->n_points <= 2)
            return;
        memmove (&self->temps[point], &self->temps[point + 1], (self->n_points - point - 1) * sizeof (double));
        memmove (&self->percents[point], &self->percents[point + 1], (self->n_points - point - 1) * sizeof (double));
        self->n_points--;
    } else if (button == GDK_BUTTON_PRIMARY && n_press == 2 && point < 0) {
        if (self->n_points >= CC_FAN_CURVE_MAX_POINTS)
            return;
        get_plot_area (self, &area);
        temp = round (TEMP_MIN + (x - area.origin.x) / area.size.width * (TEMP_MAX - TEMP_MIN));
        percent = round ((1.0 - (y - area.origin.y) / area.size.height) * 100.0);
        if (temp < TEMP_MIN || temp > TEMP_MAX || percent < 0 || percent > 100)
            return;
        for (i = 0; i < self->n_points; i++) {
            if (fabs (self->temps[i] - temp) < 2)
                return;
        }
        for (i = self->n_points; i > 0 && self->temps[i - 1] > temp; i--) {
            self->temps[i] = self->temps[i - 1];
            self->percents[i] = self->percents[i - 1];
        }
        self->temps[i] = temp;
        self->percents[i] = percent;
        self->n_points++;
    } else {
        return;
    }

    gtk_gesture_set_state (GTK_GESTURE (gesture), GTK_EVENT_SEQUENCE_CLAIMED);
    gtk_widget_queue_draw (GTK_WIDGET (self));
    g_signal_emit (self, signals[CHANGED], 0);
}

static void
cc_fan_curve_measure (GtkWidget *widget, GtkOrientation orientation, int for_size,
                      int *minimum, int *natural, int *minimum_baseline, int *natural_baseline)
{
    if (orientation == GTK_ORIENTATION_HORIZONTAL) {
        *minimum = 240;
        *natural = 480;
    } else {
        *minimum = *natural = 240;
    }
}

static void
cc_fan_curve_class_init (CcFanCurveClass *klass)
{
    GtkWidgetClass *widget_class = GTK_WIDGET_CLASS (klass);

    widget_class->snapshot = cc_fan_curve_snapshot;
    widget_class->measure = cc_fan_curve_measure;

    signals[CHANGED] = g_signal_new ("changed", G_TYPE_FROM_CLASS (klass), G_SIGNAL_RUN_LAST,
                                     0, NULL, NULL, NULL, G_TYPE_NONE, 0);

    gtk_widget_class_set_css_name (widget_class, "fan-curve");
    gtk_widget_class_set_accessible_role (widget_class, GTK_ACCESSIBLE_ROLE_IMG);
}

static void
cc_fan_curve_init (CcFanCurve *self)
{
    GtkGesture *drag = gtk_gesture_drag_new ();
    GtkGesture *click = gtk_gesture_click_new ();

    self->current_temp = NAN;
    self->current_percent = NAN;
    self->drag_point = -1;

    g_signal_connect (drag, "drag-begin", G_CALLBACK (drag_begin_cb), self);
    g_signal_connect (drag, "drag-update", G_CALLBACK (drag_update_cb), self);
    g_signal_connect (drag, "drag-end", G_CALLBACK (drag_end_cb), self);
    gtk_widget_add_controller (GTK_WIDGET (self), GTK_EVENT_CONTROLLER (drag));

    gtk_gesture_single_set_button (GTK_GESTURE_SINGLE (click), 0);
    g_signal_connect (click, "pressed", G_CALLBACK (click_pressed_cb), self);
    gtk_widget_add_controller (GTK_WIDGET (self), GTK_EVENT_CONTROLLER (click));
    gtk_widget_set_cursor_from_name (GTK_WIDGET (self), "pointer");

    gtk_accessible_update_property (GTK_ACCESSIBLE (self), GTK_ACCESSIBLE_PROPERTY_LABEL, _("Fan curve"), -1);
}

CcFanCurve *
cc_fan_curve_new (void)
{
    return g_object_new (CC_TYPE_FAN_CURVE, NULL);
}

void
cc_fan_curve_set_points (CcFanCurve *self, const double *temps, const double *percents, guint n_points)
{
    g_return_if_fail (CC_IS_FAN_CURVE (self));

    if (self->drag_point >= 0)
        return;

    self->n_points = MIN (n_points, CC_FAN_CURVE_MAX_POINTS);
    memcpy (self->temps, temps, self->n_points * sizeof (double));
    memcpy (self->percents, percents, self->n_points * sizeof (double));
    gtk_widget_queue_draw (GTK_WIDGET (self));
}

guint
cc_fan_curve_get_points (CcFanCurve *self, double *temps, double *percents)
{
    g_return_val_if_fail (CC_IS_FAN_CURVE (self), 0);

    memcpy (temps, self->temps, self->n_points * sizeof (double));
    memcpy (percents, self->percents, self->n_points * sizeof (double));
    return self->n_points;
}

void
cc_fan_curve_set_current (CcFanCurve *self, double temp, double percent)
{
    g_return_if_fail (CC_IS_FAN_CURVE (self));

    self->current_temp = temp;
    self->current_percent = percent;
    gtk_widget_queue_draw (GTK_WIDGET (self));
}

void
cc_fan_curve_set_min_percent (CcFanCurve *self, double percent)
{
    g_return_if_fail (CC_IS_FAN_CURVE (self));

    self->min_percent = percent;
    gtk_widget_queue_draw (GTK_WIDGET (self));
}

gboolean
cc_fan_curve_is_dragging (CcFanCurve *self)
{
    g_return_val_if_fail (CC_IS_FAN_CURVE (self), FALSE);

    return self->drag_point >= 0;
}
