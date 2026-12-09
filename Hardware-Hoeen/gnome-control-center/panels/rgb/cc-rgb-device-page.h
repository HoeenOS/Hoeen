/* cc-rgb-device-page.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <adwaita.h>
#include <json-glib/json-glib.h>

G_BEGIN_DECLS

#define CC_RGB_BUS_NAME "io.github.rettungsreifen.Rgb"
#define CC_RGB_OBJECT_PATH "/io/github/rettungsreifen/Rgb"
#define CC_RGB_INTERFACE "io.github.rettungsreifen.Rgb1"

/* OpenRGB mode flags */
#define CC_RGB_HAS_SPEED (1 << 0)
#define CC_RGB_HAS_BRIGHTNESS (1 << 4)
#define CC_RGB_HAS_PER_LED_COLOR (1 << 5)
#define CC_RGB_HAS_MODE_SPECIFIC_COLOR (1 << 6)
#define CC_RGB_HAS_COLOR (CC_RGB_HAS_PER_LED_COLOR | CC_RGB_HAS_MODE_SPECIFIC_COLOR)

#define CC_TYPE_RGB_DEVICE_PAGE (cc_rgb_device_page_get_type ())
G_DECLARE_FINAL_TYPE (CcRgbDevicePage, cc_rgb_device_page, CC, RGB_DEVICE_PAGE, AdwNavigationPage)

CcRgbDevicePage *cc_rgb_device_page_new        (GDBusConnection *bus,
                                                JsonObject      *device,
                                                const char      *title);

guint            cc_rgb_device_page_get_index  (CcRgbDevicePage *self);

void             cc_rgb_device_page_update     (CcRgbDevicePage *self,
                                                JsonObject      *device);

const char      *cc_rgb_device_icon            (const char      *type);

const char      *cc_rgb_device_type_label      (const char      *type);

gboolean         cc_rgb_parse_color            (const char      *text,
                                                GdkRGBA         *rgba);

char            *cc_rgb_format_color           (const GdkRGBA   *rgba);

void             cc_rgb_call                   (GDBusConnection    *bus,
                                                const char         *method,
                                                GVariant           *parameters,
                                                GAsyncReadyCallback callback,
                                                gpointer            user_data);

G_END_DECLS
