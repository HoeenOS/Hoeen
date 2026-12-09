/* -*- mode: C; c-file-style: "gnu"; indent-tabs-mode: nil; -*- */
/*
 * Hoeen: the first start asks for the desktop's widgets and for Vitals in the top bar.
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

#pragma once

#include <glib-object.h>

#include "gnome-initial-setup.h"

G_BEGIN_DECLS

#define GIS_TYPE_WIDGETS_PAGE               (gis_widgets_page_get_type ())
G_DECLARE_FINAL_TYPE (GisWidgetsPage, gis_widgets_page, GIS, WIDGETS_PAGE, GisPage);

GisPage *gis_prepare_widgets_page (GisDriver *driver);

G_END_DECLS
