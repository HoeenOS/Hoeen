/* cc-sparkline.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <gtk/gtk.h>

G_BEGIN_DECLS

#define CC_SPARKLINE_MAX_VALUES 120

#define CC_TYPE_SPARKLINE (cc_sparkline_get_type ())
G_DECLARE_FINAL_TYPE (CcSparkline, cc_sparkline, CC, SPARKLINE, GtkWidget)

CcSparkline *cc_sparkline_new        (void);

void         cc_sparkline_add_value  (CcSparkline *self,
                                      double       value);

void         cc_sparkline_set_values (CcSparkline  *self,
                                      const double *values,
                                      guint         n_values);

void         cc_sparkline_set_range  (CcSparkline *self,
                                      double       min,
                                      double       max);

G_END_DECLS
