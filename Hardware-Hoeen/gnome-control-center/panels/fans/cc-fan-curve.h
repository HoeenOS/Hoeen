/* cc-fan-curve.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <gtk/gtk.h>

G_BEGIN_DECLS

#define CC_FAN_CURVE_MAX_POINTS 8

#define CC_TYPE_FAN_CURVE (cc_fan_curve_get_type ())
G_DECLARE_FINAL_TYPE (CcFanCurve, cc_fan_curve, CC, FAN_CURVE, GtkWidget)

CcFanCurve *cc_fan_curve_new          (void);

void        cc_fan_curve_set_points   (CcFanCurve   *self,
                                       const double *temps,
                                       const double *percents,
                                       guint         n_points);

guint       cc_fan_curve_get_points   (CcFanCurve   *self,
                                       double       *temps,
                                       double       *percents);

void        cc_fan_curve_set_current  (CcFanCurve   *self,
                                       double        temp,
                                       double        percent);

gboolean    cc_fan_curve_is_dragging  (CcFanCurve   *self);

void        cc_fan_curve_set_min_percent (CcFanCurve *self,
                                          double      percent);

G_END_DECLS
