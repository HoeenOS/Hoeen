/* cc-software-update-page.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <adwaita.h>

G_BEGIN_DECLS

#define CC_TYPE_SOFTWARE_UPDATE_PAGE (cc_software_update_page_get_type ())
G_DECLARE_FINAL_TYPE (CcSoftwareUpdatePage, cc_software_update_page, CC, SOFTWARE_UPDATE_PAGE, AdwNavigationPage)

G_END_DECLS
