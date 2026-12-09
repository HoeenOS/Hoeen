/* cc-widgets-panel.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <shell/cc-panel.h>

G_BEGIN_DECLS

#define CC_TYPE_WIDGETS_PANEL (cc_widgets_panel_get_type ())
G_DECLARE_FINAL_TYPE (CcWidgetsPanel, cc_widgets_panel, CC, WIDGETS_PANEL, CcPanel)

void cc_widgets_panel_static_init_func (void);

G_END_DECLS
