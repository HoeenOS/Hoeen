/* cc-storage-page.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <adwaita.h>

G_BEGIN_DECLS

#define CC_TYPE_STORAGE_PAGE (cc_storage_page_get_type ())
G_DECLARE_FINAL_TYPE (CcStoragePage, cc_storage_page, CC, STORAGE_PAGE, AdwNavigationPage)

G_END_DECLS
