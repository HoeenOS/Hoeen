/* cc-fan-page.h
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <adwaita.h>
#include <json-glib/json-glib.h>

G_BEGIN_DECLS

#define CC_FANS_BUS_NAME "io.github.rettungsreifen.Fans"
#define CC_FANS_OBJECT_PATH "/io/github/rettungsreifen/Fans"
#define CC_FANS_INTERFACE "io.github.rettungsreifen.Fans1"

/* fan curves offered as presets, also used by the fan profiles of the panel */
typedef struct {
    const char *name;
    const char *label;
    double temps[4];
    double percents[4];
} CcFanPreset;

extern const CcFanPreset cc_fan_presets[3];

#define CC_TYPE_FAN_PAGE (cc_fan_page_get_type ())
G_DECLARE_FINAL_TYPE (CcFanPage, cc_fan_page, CC, FAN_PAGE, AdwNavigationPage)

CcFanPage  *cc_fan_page_new          (GDBusConnection *bus,
                                      JsonObject      *fan,
                                      JsonArray       *sensors);

const char *cc_fan_page_get_fan_id   (CcFanPage       *self);

void        cc_fan_page_update       (CcFanPage       *self,
                                      JsonObject      *fan,
                                      JsonArray       *sensors);

void        cc_fan_page_set_history  (CcFanPage       *self,
                                      JsonArray       *values);

void        cc_fans_set_sparkline    (gpointer         sparkline,
                                      JsonArray       *values);

char       *cc_fans_translate_label  (const char      *label);

char       *cc_fans_get_fan_name     (JsonObject      *fan);

JsonObject *cc_fans_find_sensor      (JsonArray       *sensors,
                                      const char      *id);

void        cc_fans_add_preset       (JsonBuilder     *builder,
                                      const CcFanPreset *preset);

G_END_DECLS
