/* cc-color-palette.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <gtk/gtk.h>

G_BEGIN_DECLS

/* a round color dot; "selected" draws a ring around it */
#define CC_TYPE_COLOR_SWATCH (cc_color_swatch_get_type ())
G_DECLARE_FINAL_TYPE (CcColorSwatch, cc_color_swatch, CC, COLOR_SWATCH, GtkWidget)

CcColorSwatch *cc_color_swatch_new          (int            size);

void           cc_color_swatch_set_rgba     (CcColorSwatch *self,
                                             const GdkRGBA *rgba);

void           cc_color_swatch_set_selected (CcColorSwatch *self,
                                             gboolean       selected);

/* a row of color dots and a button for any other color */
#define CC_TYPE_COLOR_PALETTE (cc_color_palette_get_type ())
G_DECLARE_FINAL_TYPE (CcColorPalette, cc_color_palette, CC, COLOR_PALETTE, GtkWidget)

CcColorPalette *cc_color_palette_new          (void);

void            cc_color_palette_set_selected (CcColorPalette *self,
                                               const GdkRGBA  *rgba);

G_END_DECLS
