/* cc-acknowledgements-page.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <adwaita.h>

G_BEGIN_DECLS

#define CC_TYPE_ACKNOWLEDGEMENTS_PAGE (cc_acknowledgements_page_get_type ())
G_DECLARE_FINAL_TYPE (CcAcknowledgementsPage, cc_acknowledgements_page, CC, ACKNOWLEDGEMENTS_PAGE, AdwNavigationPage)

G_END_DECLS
