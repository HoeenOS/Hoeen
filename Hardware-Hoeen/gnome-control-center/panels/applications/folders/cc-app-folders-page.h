/* cc-app-folders-page.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <adwaita.h>

G_BEGIN_DECLS

#define CC_TYPE_APP_FOLDERS_PAGE (cc_app_folders_page_get_type ())
G_DECLARE_FINAL_TYPE (CcAppFoldersPage, cc_app_folders_page, CC, APP_FOLDERS_PAGE, AdwNavigationPage)

CcAppFoldersPage *cc_app_folders_page_new     (void);
void              cc_app_folders_page_set_app (CcAppFoldersPage *self,
                                               const char       *app_id,
                                               const char       *app_name);
guint             cc_app_folders_page_count   (CcAppFoldersPage *self);

G_END_DECLS
