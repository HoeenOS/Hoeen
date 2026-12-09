/* cc-fans-panel.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <shell/cc-panel.h>

G_BEGIN_DECLS

#define CC_TYPE_FANS_PANEL (cc_fans_panel_get_type ())
G_DECLARE_FINAL_TYPE (CcFansPanel, cc_fans_panel, CC, FANS_PANEL, CcPanel)

G_END_DECLS
