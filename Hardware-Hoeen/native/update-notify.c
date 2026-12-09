/* Hoeen: a notification when an update is ready (hoeen-update-notify.service, in the user's session): once per version,
 * with "Restart Now", and when the NVIDIA driver's key waits to be confirmed at the next start. It asks Hoeen's update
 * service (hoeen-updated, on the system bus, started when asked) two minutes after login and then every hour, and
 * hears its Changed signal while that runs. What it told is kept in ~/.local/state/hoeen-updates/notified.json.
 *
 * Was part of hoeen-updated in Python (19 MB all session); in C with GLib, which GNOME Shell has loaded already, about
 * a megabyte. */

#include <string.h>

#include <gio/gio.h>
#include <json-glib/json-glib.h>

#define BUS_NAME "io.github.rettungsreifen.Updates"
#define OBJECT_PATH "/io/github/rettungsreifen/Updates"
#define FIRST_ASK 120          /* seconds after login */
#define ASK_EVERY 3600

static gboolean german;
static GDBusConnection *session, *system_bus;
static gchar *state_path;
static JsonObject *told;       /* "ready": the version (and image) told about, "key": the key's notification shown */
static GHashTable *shown;      /* notification id → what it is about */

static const gchar *
_ (const gchar *text)
{
    static const gchar *german_words[][2] = {
        {"Update Ready", "Update bereit"},
        {"Hoeen OS %s is installed when the computer restarts.",
         "Hoeen OS %s wird beim nächsten Neustart installiert."},
        {"NVIDIA Driver Ready", "NVIDIA-Treiber bereit"},
        {"The driver for your NVIDIA graphics card is set up when the computer restarts.",
         "Der Treiber für deine NVIDIA-Grafikkarte wird beim nächsten Neustart eingerichtet."},
        {"At the Next Start: Confirm the Key", "Beim nächsten Start: Schlüssel bestätigen"},
        {"A blue screen asks about the graphics driver's key: choose “Enroll MOK”, “Continue” and “Yes”, then type "
         "the password “hoeen”.",
         "Ein blauer Bildschirm fragt nach dem Schlüssel des Grafiktreibers: Wähle „Enroll MOK“, „Continue“ und "
         "„Yes“ und gib dann das Passwort „hoeen“ ein."},
        {"Restart Now", "Jetzt neu starten"},
        {"Later", "Später"},
        {"Software Update", "Softwareupdate"},
    };
    if (german)
        for (guint i = 0; i < G_N_ELEMENTS (german_words); i++)
            if (g_str_equal (text, german_words[i][0]))
                return german_words[i][1];
    return text;
}

static void
remember (void)
{
    g_autofree gchar *folder = g_path_get_dirname (state_path);
    g_mkdir_with_parents (folder, 0700);
    g_autoptr (JsonGenerator) generator = json_generator_new ();
    g_autoptr (JsonNode) root = json_node_new (JSON_NODE_OBJECT);
    json_node_set_object (root, told);
    json_generator_set_root (generator, root);
    json_generator_to_file (generator, state_path, NULL);
}

static void
notify (const gchar *key, const gchar *summary, const gchar *body, gboolean restart)
{
    const gchar *actions[] = {"restart", _("Restart Now"), "later", _("Later"), NULL};
    const gchar *none[] = {NULL};
    GVariantBuilder hints;
    g_variant_builder_init (&hints, G_VARIANT_TYPE ("a{sv}"));
    g_variant_builder_add (&hints, "{sv}", "urgency", g_variant_new_byte (1));
    g_autoptr (GVariant) reply = g_dbus_connection_call_sync (
        session, "org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications",
        "Notify",
        g_variant_new ("(susss^asa{sv}i)", _("Software Update"), 0, "system-software-update", summary, body,
                       restart ? actions : none, &hints, 0),
        G_VARIANT_TYPE ("(u)"), G_DBUS_CALL_FLAGS_NONE, -1, NULL, NULL);
    if (!reply)
        return;
    guint32 id;
    g_variant_get (reply, "(u)", &id);
    g_hash_table_insert (shown, GUINT_TO_POINTER (id), g_strdup (key));
}

static const gchar *
member_string (JsonObject *object, const gchar *name)
{
    JsonNode *node = object ? json_object_get_member (object, name) : NULL;
    return node && JSON_NODE_HOLDS_VALUE (node) && json_node_get_value_type (node) == G_TYPE_STRING
               ? json_node_get_string (node)
               : NULL;
}

static void
look (const gchar *status_json)
{
    g_autoptr (JsonParser) parser = json_parser_new ();
    if (!json_parser_load_from_data (parser, status_json, -1, NULL) ||
        !JSON_NODE_HOLDS_OBJECT (json_parser_get_root (parser)))
        return;
    JsonObject *status = json_node_get_object (json_parser_get_root (parser));
    JsonNode *next_node = json_object_get_member (status, "next");
    JsonObject *upcoming = next_node && JSON_NODE_HOLDS_OBJECT (next_node) ? json_node_get_object (next_node) : NULL;
    const gchar *kind = member_string (upcoming, "kind");
    if (kind && (g_str_equal (kind, "update") || g_str_equal (kind, "nvidia"))) {
        const gchar *version = member_string (upcoming, "version");
        const gchar *image = member_string (upcoming, "image");
        g_autofree gchar *ready = g_strconcat (version ? version : "", image ? image : "", NULL);
        if (version && g_strcmp0 (member_string (told, "ready"), ready) != 0) {
            json_object_set_string_member (told, "ready", ready);
            remember ();
            if (g_str_equal (kind, "nvidia")) {
                notify ("ready", _("NVIDIA Driver Ready"),
                        _("The driver for your NVIDIA graphics card is set up when the computer restarts."), TRUE);
            } else {
                g_autofree gchar *body = g_strdup_printf (_("Hoeen OS %s is installed when the computer restarts."),
                                                          version);
                notify ("ready", _("Update Ready"), body, TRUE);
            }
        }
    }
    gboolean pending = g_strcmp0 (member_string (status, "key"), "pending") == 0;
    gboolean key_told = json_object_has_member (told, "key");
    if (pending && !key_told) {
        json_object_set_boolean_member (told, "key", TRUE);
        remember ();
        notify ("key", _("At the Next Start: Confirm the Key"),
                _("A blue screen asks about the graphics driver's key: choose “Enroll MOK”, “Continue” and “Yes”, "
                  "then type the password “hoeen”."),
                FALSE);
    } else if (!pending && key_told) {
        json_object_remove_member (told, "key");
        remember ();
    }
}

static void
answered (GObject *source, GAsyncResult *result, gpointer unused)
{
    g_autoptr (GVariant) reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, NULL);
    if (reply) {
        const gchar *status;
        g_variant_get (reply, "(&s)", &status);
        look (status);
    }
}

static gboolean
ask (gpointer unused)
{
    g_dbus_connection_call (system_bus, BUS_NAME, OBJECT_PATH, BUS_NAME, "GetStatus", NULL, G_VARIANT_TYPE ("(s)"),
                            G_DBUS_CALL_FLAGS_NONE, -1, NULL, answered, NULL);
    return G_SOURCE_CONTINUE;
}

static gboolean
first_ask (gpointer unused)
{
    ask (NULL);
    g_timeout_add_seconds (ASK_EVERY, ask, NULL);
    return G_SOURCE_REMOVE;
}

static void
on_changed (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
            const gchar *signal_name, GVariant *parameters, gpointer unused)
{
    const gchar *status;
    g_variant_get (parameters, "(&s)", &status);
    look (status);
}

static void
on_action (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
           const gchar *signal_name, GVariant *parameters, gpointer unused)
{
    guint32 id;
    const gchar *key;
    g_variant_get (parameters, "(u&s)", &id, &key);
    if (g_str_equal (key, "restart") && g_hash_table_contains (shown, GUINT_TO_POINTER (id)))
        g_dbus_connection_call (session, "org.gnome.SessionManager", "/org/gnome/SessionManager",
                                "org.gnome.SessionManager", "Reboot", NULL, NULL, G_DBUS_CALL_FLAGS_NONE, -1, NULL,
                                NULL, NULL);
}

int
main (int argc, char **argv)
{
    const gchar *language = g_getenv ("LANGUAGE");
    if (!language || !*language)
        language = g_getenv ("LC_ALL");
    if (!language || !*language)
        language = g_getenv ("LC_MESSAGES");
    if (!language || !*language)
        language = g_getenv ("LANG");
    german = language && g_str_has_prefix (language, "de");

    session = g_bus_get_sync (G_BUS_TYPE_SESSION, NULL, NULL);
    system_bus = g_bus_get_sync (G_BUS_TYPE_SYSTEM, NULL, NULL);
    if (!session || !system_bus)
        return 0;
    state_path = g_build_filename (g_get_user_state_dir (), "hoeen-updates", "notified.json", NULL);
    g_autoptr (JsonParser) parser = json_parser_new ();
    if (json_parser_load_from_file (parser, state_path, NULL) && JSON_NODE_HOLDS_OBJECT (json_parser_get_root (parser)))
        told = json_object_ref (json_node_get_object (json_parser_get_root (parser)));
    else
        told = json_object_new ();
    shown = g_hash_table_new_full (g_direct_hash, g_direct_equal, NULL, g_free);

    g_dbus_connection_signal_subscribe (system_bus, BUS_NAME, BUS_NAME, "Changed", OBJECT_PATH, NULL,
                                        G_DBUS_SIGNAL_FLAGS_NONE, on_changed, NULL, NULL);
    g_dbus_connection_signal_subscribe (session, "org.freedesktop.Notifications", "org.freedesktop.Notifications",
                                        "ActionInvoked", "/org/freedesktop/Notifications", NULL,
                                        G_DBUS_SIGNAL_FLAGS_NONE, on_action, NULL, NULL);
    g_timeout_add_seconds (FIRST_ASK, first_ask, NULL);
    g_main_loop_run (g_main_loop_new (NULL, FALSE));
    return 0;
}
