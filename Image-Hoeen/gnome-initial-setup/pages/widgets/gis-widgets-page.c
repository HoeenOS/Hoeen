/* -*- mode: C; c-file-style: "gnu"; indent-tabs-mode: nil; -*- */
/*
 * Hoeen: the first start asks for the desktop's widgets and for Vitals in the top bar (both are off until then).
 *
 * This program is free software; you can redistribute it and/or
 * modify it under the terms of the GNU General Public License as
 * published by the Free Software Foundation; either version 2 of the
 * License, or (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful, but
 * WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
 * General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program; if not, see <http://www.gnu.org/licenses/>.
 */

/* Widgets page {{{1 */

#define PAGE_ID "widgets"

#include "config.h"
#include "widgets-resources.h"
#include "gis-widgets-page.h"

#include <glib/gi18n.h>
#include <adwaita.h>

#include "gis-page-header.h"

/* the settings live with the extensions (Widgets Hoeen, Vitals Hoeen): their schemas are in the extensions' own
 * folders. The setup's user writes them; they reach the new user with the rest of its dconf database
 * (gnome-initial-setup-copy-worker). */
#define EXTENSIONS_DIR "/usr/share/gnome-shell/extensions"
#define WIDGETS_UUID "widgets-hoeen@rettungsreifen"
#define WIDGETS_SCHEMA "org.gnome.shell.extensions.widgets-hoeen"
#define VITALS_UUID "Vitals-Hoeen@rettungsreifen"
#define VITALS_SCHEMA "org.gnome.shell.extensions.vitals"

/* the widgets on offer, in the order they are placed on the desktop, in Hoeen's sizes; "on" ones are switched on
 * once the user wants widgets at all */
static const struct {
  const char *type;
  const char *name;
  const char *size;
  gboolean on;
} widget_info[] = {
  { "weather", N_("Weather"), "large", TRUE },
  { "clock", N_("Clock"), "small", TRUE },
  { "timer", N_("Timer"), "small", TRUE },
  { "music", N_("Now Playing"), "medium", TRUE },
  { "calendar", N_("Calendar"), "medium", TRUE },
  { "vitals", N_("Vitals"), "medium", TRUE },
  { "batteries", N_("Batteries"), "medium", TRUE },
  { "reminders", N_("Reminders"), "small", FALSE },
  { "notes", N_("Notes"), "small", FALSE },
  { "alarms", N_("Alarms"), "small", FALSE },
  { "worldclock", N_("World Clock"), "medium", FALSE },
};

/* the widgets fill columns two cells wide from the top left, five cells high (what a 1080p screen has room for);
 * the desktop moves one that doesn't fit to the nearest free cell */
#define COLUMN_WIDTH 2
#define COLUMN_HEIGHT 5
#define COLUMNS 4

struct _GisWidgetsPage
{
  GisPage parent;

  AdwExpanderRow *widgets_row;
  AdwSwitchRow *vitals_row;
  GtkWidget *rows[G_N_ELEMENTS (widget_info)];
};

G_DEFINE_TYPE (GisWidgetsPage, gis_widgets_page, GIS_TYPE_PAGE);

static GSettings *
extension_settings (const char *uuid,
                    const char *schema_id)
{
  g_autofree char *dir = g_build_filename (EXTENSIONS_DIR, uuid, "schemas", NULL);
  g_autoptr(GSettingsSchemaSource) source = NULL;
  g_autoptr(GSettingsSchema) schema = NULL;
  g_autoptr(GError) error = NULL;

  source = g_settings_schema_source_new_from_directory (dir, g_settings_schema_source_get_default (), FALSE, &error);
  if (source == NULL)
    {
      g_warning ("Widgets page: no settings of %s: %s", uuid, error->message);
      return NULL;
    }

  schema = g_settings_schema_source_lookup (source, schema_id, FALSE);
  if (schema == NULL)
    {
      g_warning ("Widgets page: no schema %s in %s", schema_id, dir);
      return NULL;
    }

  return g_settings_new_full (schema, NULL, NULL);
}

static void
cells_of (const char *size,
          int        *width,
          int        *height)
{
  *width = g_str_equal (size, "small") ? 1 : 2;
  *height = g_str_equal (size, "large") ? 2 : 1;
}

/* the first free place for a widget of width x height cells, column by column, row by row in a column */
static gboolean
find_place (gboolean taken[COLUMN_HEIGHT][COLUMN_WIDTH * COLUMNS],
            int      width,
            int      height,
            int     *col,
            int     *row)
{
  for (int column = 0; column < COLUMNS; column++)
    for (int r = 0; r + height <= COLUMN_HEIGHT; r++)
      for (int c = column * COLUMN_WIDTH; c + width <= (column + 1) * COLUMN_WIDTH; c++)
        {
          gboolean free = TRUE;

          for (int y = r; y < r + height && free; y++)
            for (int x = c; x < c + width && free; x++)
              free = !taken[y][x];

          if (free)
            {
              for (int y = r; y < r + height; y++)
                for (int x = c; x < c + width; x++)
                  taken[y][x] = TRUE;
              *col = c;
              *row = r;
              return TRUE;
            }
        }

  return FALSE;
}

/* Widgets Hoeen's "layout" setting for what is switched on (JSON, see the extension's layout.js) */
static char *
build_layout (GisWidgetsPage *page)
{
  gboolean taken[COLUMN_HEIGHT][COLUMN_WIDTH * COLUMNS] = { { FALSE } };
  GString *json = g_string_new ("[");
  gboolean first = TRUE;

  if (!adw_expander_row_get_enable_expansion (page->widgets_row))
    return g_string_free (g_string_append_c (json, ']'), FALSE);

  for (guint i = 0; i < G_N_ELEMENTS (widget_info); i++)
    {
      const char *type = widget_info[i].type;
      gboolean multiple = g_str_equal (type, "vitals") || g_str_equal (type, "reminders");
      int width, height, col, row;

      if (!adw_switch_row_get_active (ADW_SWITCH_ROW (page->rows[i])))
        continue;

      g_string_append_printf (json, "%s{\"id\":\"%s%s\",\"type\":\"%s\",\"size\":\"%s\"",
                              first ? "" : ",", type, multiple ? "-1" : "", type, widget_info[i].size);
      first = FALSE;

      cells_of (widget_info[i].size, &width, &height);
      if (find_place (taken, width, height, &col, &row))
        g_string_append_printf (json, ",\"col\":%d,\"row\":%d", col, row);

      /* processor and memory usage, the graphics card and the hottest sensor, as rings */
      if (g_str_equal (type, "vitals"))
        g_string_append (json, ",\"style\":\"rings\",\"sensors\":[\"_processor_usage_\",\"_memory_usage_\","
                               "\"_gpu#1_utilization_\",\"__temperature_max__\"]");
      if (g_str_equal (type, "reminders"))
        g_string_append (json, ",\"list\":\"today\"");
      g_string_append_c (json, '}');
    }

  return g_string_free (g_string_append_c (json, ']'), FALSE);
}

static gboolean
gis_widgets_page_apply (GisPage      *gis_page,
                        GCancellable *cancellable)
{
  GisWidgetsPage *page = GIS_WIDGETS_PAGE (gis_page);
  g_autoptr(GSettings) widgets = NULL;
  g_autoptr(GSettings) vitals = NULL;
  g_autofree char *layout = build_layout (page);

  /* trying the setup out (UNDER_JHBUILD) must not change the desktop of the one who tries */
  if (gis_get_mock_mode ())
    {
      g_message ("Widgets page: mock mode, not saving layout %s", layout);
      return FALSE;
    }

  widgets = extension_settings (WIDGETS_UUID, WIDGETS_SCHEMA);
  if (widgets != NULL)
    g_settings_set_string (widgets, "layout", layout);

  vitals = extension_settings (VITALS_UUID, VITALS_SCHEMA);
  if (vitals != NULL)
    g_settings_set_boolean (vitals, "show-in-panel", adw_switch_row_get_active (page->vitals_row));

  g_settings_sync ();
  return FALSE;
}

static void
gis_widgets_page_locale_changed (GisPage *page)
{
  gis_page_set_title (page, _("Widgets"));
}

static void
gis_widgets_page_shown (GisPage *gis_page)
{
  GisWidgetsPage *page = GIS_WIDGETS_PAGE (gis_page);

  gtk_widget_grab_focus (GTK_WIDGET (page->widgets_row));
}

/* the switch's row says what to do next: switch on, or pick */
static void
widgets_row_notify_enable_expansion_cb (GisWidgetsPage *page)
{
  gboolean on = adw_expander_row_get_enable_expansion (page->widgets_row);

  adw_expander_row_set_subtitle (page->widgets_row,
                                 on ? _("Choose which ones to show") : _("Switch on to choose which ones"));
}

static void
gis_widgets_page_constructed (GObject *object)
{
  GisWidgetsPage *page = GIS_WIDGETS_PAGE (object);

  G_OBJECT_CLASS (gis_widgets_page_parent_class)->constructed (object);

  for (guint i = 0; i < G_N_ELEMENTS (widget_info); i++)
    {
      page->rows[i] = adw_switch_row_new ();
      adw_preferences_row_set_title (ADW_PREFERENCES_ROW (page->rows[i]), _(widget_info[i].name));
      adw_switch_row_set_active (ADW_SWITCH_ROW (page->rows[i]), widget_info[i].on);
      if (g_str_equal (widget_info[i].type, "vitals"))
        adw_action_row_set_subtitle (ADW_ACTION_ROW (page->rows[i]),
                                     _("Processor, memory, graphics and temperature"));
      adw_expander_row_add_row (page->widgets_row, page->rows[i]);
    }

  g_signal_connect_object (page->widgets_row, "notify::enable-expansion",
                           G_CALLBACK (widgets_row_notify_enable_expansion_cb), page, G_CONNECT_SWAPPED);
  widgets_row_notify_enable_expansion_cb (page);

  gis_page_set_complete (GIS_PAGE (page), TRUE);
}

static void
gis_widgets_page_class_init (GisWidgetsPageClass *klass)
{
  GisPageClass *page_class = GIS_PAGE_CLASS (klass);
  GObjectClass *object_class = G_OBJECT_CLASS (klass);

  gtk_widget_class_set_template_from_resource (GTK_WIDGET_CLASS (klass), "/org/gnome/initial-setup/gis-widgets-page.ui");
  gtk_widget_class_bind_template_child (GTK_WIDGET_CLASS (klass), GisWidgetsPage, widgets_row);
  gtk_widget_class_bind_template_child (GTK_WIDGET_CLASS (klass), GisWidgetsPage, vitals_row);

  page_class->page_id = PAGE_ID;
  page_class->locale_changed = gis_widgets_page_locale_changed;
  page_class->apply = gis_widgets_page_apply;
  page_class->shown = gis_widgets_page_shown;
  object_class->constructed = gis_widgets_page_constructed;
}

static void
gis_widgets_page_init (GisWidgetsPage *page)
{
  g_type_ensure (GIS_TYPE_PAGE_HEADER);
  gtk_widget_init_template (GTK_WIDGET (page));
}

GisPage *
gis_prepare_widgets_page (GisDriver *driver)
{
  return g_object_new (GIS_TYPE_WIDGETS_PAGE,
                       "driver", driver,
                       NULL);
}
