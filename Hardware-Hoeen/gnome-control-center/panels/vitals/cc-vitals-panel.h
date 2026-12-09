/* cc-vitals-panel.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <shell/cc-panel.h>

G_BEGIN_DECLS

#define CC_TYPE_VITALS_PANEL (cc_vitals_panel_get_type ())
G_DECLARE_FINAL_TYPE (CcVitalsPanel, cc_vitals_panel, CC, VITALS_PANEL, CcPanel)

void cc_vitals_panel_static_init_func (void);

G_END_DECLS
