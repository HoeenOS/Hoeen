/* main.vala
 *
 * Copyright 2020-2022 Paulo Queiroz
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <http://www.gnu.org/licenses/>.
 */

int main(string[] args) {
  // Hoeen: drawn by GTK's cairo renderer (unless GSK_RENDERER says otherwise): no graphics driver loaded, about 120 MB
  // less (measured: Image-Hoeen/vm-tests/measure); VTE draws its text the same either way
  GLib.Environment.set_variable("GSK_RENDERER", "cairo", false);
  return new Terminal.Application().run(args);
}
