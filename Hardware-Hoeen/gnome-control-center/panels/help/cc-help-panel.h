/* cc-help-panel.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <shell/cc-panel.h>

G_BEGIN_DECLS

#define CC_TYPE_HELP_PANEL (cc_help_panel_get_type ())
G_DECLARE_FINAL_TYPE (CcHelpPanel, cc_help_panel, CC, HELP_PANEL, CcPanel)

void cc_help_panel_static_init_func (void);

G_END_DECLS
