/* cc-internet-accounts-panel.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <shell/cc-panel.h>

G_BEGIN_DECLS

#define CC_TYPE_INTERNET_ACCOUNTS_PANEL (cc_internet_accounts_panel_get_type ())
G_DECLARE_FINAL_TYPE (CcInternetAccountsPanel, cc_internet_accounts_panel, CC, INTERNET_ACCOUNTS_PANEL, CcPanel)

G_END_DECLS
