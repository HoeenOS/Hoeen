/* cc-rgb-panel.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <shell/cc-panel.h>

G_BEGIN_DECLS

#define CC_TYPE_RGB_PANEL (cc_rgb_panel_get_type ())
G_DECLARE_FINAL_TYPE (CcRgbPanel, cc_rgb_panel, CC, RGB_PANEL, CcPanel)

G_END_DECLS
