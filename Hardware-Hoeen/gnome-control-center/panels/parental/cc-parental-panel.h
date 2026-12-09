/* cc-parental-panel.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <shell/cc-panel.h>

G_BEGIN_DECLS

#define CC_TYPE_PARENTAL_PANEL (cc_parental_panel_get_type ())
G_DECLARE_FINAL_TYPE (CcParentalPanel, cc_parental_panel, CC, PARENTAL_PANEL, CcPanel)

void cc_parental_panel_static_init_func (void);

G_END_DECLS
