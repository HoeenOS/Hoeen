/* Hoeen network profiles, as Windows asks "public or private network?": on a network you don't know, other computers
 * can't connect to this one (Hoeen's firewall zone hoeen-public, the default); on your own network (hoeen-home) they
 * may, for file and media sharing, remote desktop, games and Steam on the network. When the computer joins a Wi-Fi or
 * cable network it hasn't been told about, a notification asks; the answer is kept with the network (NetworkManager's
 * connection.zone, which NetworkManager hands to the firewall at once), so each network is asked about once.
 *
 *   hoeen-network-profile                  ask about networks as they come (hoeen-network-profile.service, in the
 *                                          user's session; only where the firewall's default zone is Hoeen's)
 *   hoeen-network-profile --list           the networks and what they are
 *   hoeen-network-profile --private NAME   a network (its name or UUID) made private; --public NAME public again
 *
 * Changing a network asks an administrator's password where NetworkManager wants one (not for the computer's
 * administrators at the computer: Fedora's polkit rule for the wheel group).
 *
 * Was Python (19 MB at rest); in C with libnm and GLib, which GNOME Shell has loaded already, about a megabyte. */

#include <stdio.h>
#include <string.h>

#include <NetworkManager.h>
#include <gio/gio.h>
#include <json-glib/json-glib.h>

#define PUBLIC "hoeen-public"
#define PRIVATE "hoeen-home"
#define FIREWALL_CONF "/etc/firewalld/firewalld.conf"

static gboolean german;
static NMClient *client;
static GDBusConnection *session;
static GHashTable *asking;     /* notification id → connection UUID */
static GHashTable *asked;      /* UUIDs asked about since login (an unanswered notification asks again next login) */

static const gchar *
_ (const gchar *text)
{
    static const gchar *german_words[][2] = {
        {"Is “%s” a Private Network?", "Ist „%s“ ein privates Netzwerk?"},
        {"Is the Network on the Cable a Private Network?", "Ist das Netzwerk am Kabel ein privates Netzwerk?"},
        {"At home or at work, other devices on it may reach this computer: for sharing files and media, the remote "
         "desktop and games. In cafés, hotels and trains it stays public: nobody can reach this computer there.",
         "Zuhause oder bei der Arbeit dürfen andere Geräte darin diesen Computer erreichen: für Datei- und "
         "Medienfreigaben, Bildschirmfreigabe und Spiele. In Cafés, Hotels und Zügen bleibt es öffentlich: Dort "
         "kann niemand diesen Computer erreichen."},
        {"Private", "Privat"},
        {"Public", "Öffentlich"},
        {"Network", "Netzwerk"},
    };
    if (german)
        for (guint i = 0; i < G_N_ELEMENTS (german_words); i++)
            if (g_str_equal (text, german_words[i][0]))
                return german_words[i][1];
    return text;
}

/* the firewall's default zone (firewalld tells everyone; its file when it doesn't run) */
static gchar *
default_zone (void)
{
    g_autoptr (GDBusConnection) system = g_bus_get_sync (G_BUS_TYPE_SYSTEM, NULL, NULL);
    if (system) {
        g_autoptr (GVariant) reply = g_dbus_connection_call_sync (
            system, "org.fedoraproject.FirewallD1", "/org/fedoraproject/FirewallD1", "org.fedoraproject.FirewallD1",
            "getDefaultZone", NULL, G_VARIANT_TYPE ("(s)"), G_DBUS_CALL_FLAGS_NONE, 5000, NULL, NULL);
        if (reply) {
            const gchar *zone;
            g_variant_get (reply, "(&s)", &zone);
            return g_strdup (zone);
        }
    }
    g_autofree gchar *text = NULL;
    if (g_file_get_contents (FIREWALL_CONF, &text, NULL, NULL)) {
        g_auto (GStrv) lines = g_strsplit (text, "\n", -1);
        for (gchar **line = lines; *line; line++)
            if (g_str_has_prefix (*line, "DefaultZone="))
                return g_strstrip (g_strdup (*line + strlen ("DefaultZone=")));
    }
    return g_strdup ("");
}

/* "wifi" or "cable" for the networks a profile is asked for, else NULL (VPNs, bridges, the phone's AirDrop…) */
static const gchar *
asked_kind (NMConnection *connection)
{
    NMSettingConnection *setting = connection ? nm_connection_get_setting_connection (connection) : NULL;
    const gchar *type = setting ? nm_setting_connection_get_connection_type (setting) : NULL;
    if (g_strcmp0 (type, NM_SETTING_WIRELESS_SETTING_NAME) == 0)
        return "wifi";
    if (g_strcmp0 (type, NM_SETTING_WIRED_SETTING_NAME) == 0)
        return "cable";
    return NULL;
}

static const gchar *
zone_of (NMConnection *connection)
{
    const gchar *zone = nm_setting_connection_get_zone (nm_connection_get_setting_connection (connection));
    return zone ? zone : "";
}

typedef void (*Done) (gboolean ok, gpointer data);

typedef struct {
    Done done;
    gpointer data;
} Commit;

static void
committed (GObject *source, GAsyncResult *result, gpointer user_data)
{
    Commit *commit = user_data;
    g_autoptr (GError) error = NULL;
    gboolean ok = nm_remote_connection_commit_changes_finish (NM_REMOTE_CONNECTION (source), result, &error);
    if (!ok)
        g_printerr ("%s: not changed: %s\n", nm_connection_get_id (NM_CONNECTION (source)), error->message);
    if (commit->done)
        commit->done (ok, commit->data);
    g_free (commit);
}

/* the network's profile kept with it; NetworkManager hands it to the firewall at once */
static void
set_zone (NMRemoteConnection *connection, const gchar *zone, Done done, gpointer data)
{
    Commit *commit = g_new0 (Commit, 1);
    commit->done = done;
    commit->data = data;
    g_object_set (nm_connection_get_setting_connection (NM_CONNECTION (connection)), NM_SETTING_CONNECTION_ZONE, zone,
                  NULL);
    nm_remote_connection_commit_changes_async (connection, TRUE, NULL, committed, commit);
}

static void
ask (NMConnection *connection, const gchar *kind)
{
    g_autofree gchar *summary = g_str_equal (kind, "wifi")
                                    ? g_strdup_printf (_("Is “%s” a Private Network?"), nm_connection_get_id (connection))
                                    : g_strdup (_("Is the Network on the Cable a Private Network?"));
    const gchar *body = _("At home or at work, other devices on it may reach this computer: for sharing files and media, "
                          "the remote desktop and games. In cafés, hotels and trains it stays public: nobody can reach "
                          "this computer there.");
    const gchar *actions[] = {"private", _("Private"), "public", _("Public"), NULL};
    GVariantBuilder hints;
    g_variant_builder_init (&hints, G_VARIANT_TYPE ("a{sv}"));
    g_variant_builder_add (&hints, "{sv}", "urgency", g_variant_new_byte (1));
    g_autoptr (GError) error = NULL;
    g_autoptr (GVariant) reply = g_dbus_connection_call_sync (
        session, "org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications",
        "Notify",
        g_variant_new ("(susss^asa{sv}i)", _("Network"), 0, "network-workgroup-symbolic", summary, body, actions,
                       &hints, 0),
        G_VARIANT_TYPE ("(u)"), G_DBUS_CALL_FLAGS_NONE, -1, NULL, &error);
    if (!reply) {
        g_printerr ("no notification: %s\n", error->message);
        return;
    }
    guint32 id;
    g_variant_get (reply, "(u)", &id);
    g_hash_table_insert (asking, GUINT_TO_POINTER (id), g_strdup (nm_connection_get_uuid (connection)));
}

static void
consider (NMActiveConnection *active)
{
    if (nm_active_connection_get_state (active) != NM_ACTIVE_CONNECTION_STATE_ACTIVATED)
        return;
    NMRemoteConnection *remote = nm_active_connection_get_connection (active);
    NMConnection *connection = remote ? NM_CONNECTION (remote) : NULL;
    const gchar *kind = asked_kind (connection);
    if (!kind || *zone_of (connection))
        return;
    const gchar *uuid = nm_connection_get_uuid (connection);
    if (g_hash_table_contains (asked, uuid))
        return;
    g_hash_table_add (asked, g_strdup (uuid));
    ask (connection, kind);
}

static void
on_state (NMActiveConnection *active, GParamSpec *pspec, gpointer unused)
{
    consider (active);
}

static void
watch (NMActiveConnection *active)
{
    g_signal_connect (active, "notify::" NM_ACTIVE_CONNECTION_STATE, G_CALLBACK (on_state), NULL);
    consider (active);
}

static void
on_active_added (NMClient *nm, NMActiveConnection *active, gpointer unused)
{
    watch (active);
}

static void
forget_unless_ok (gboolean ok, gpointer data)
{
    /* a cancelled password: asked again when it comes back */
    if (!ok)
        g_hash_table_remove (asked, data);
    g_free (data);
}

static void
on_action (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
           const gchar *signal_name, GVariant *parameters, gpointer unused)
{
    guint32 id;
    const gchar *key;
    g_variant_get (parameters, "(u&s)", &id, &key);
    g_autofree gchar *uuid = NULL;
    if (!g_hash_table_steal_extended (asking, GUINT_TO_POINTER (id), NULL, (gpointer *) &uuid))
        return;
    NMRemoteConnection *connection = nm_client_get_connection_by_uuid (client, uuid);
    if (!connection || !(g_str_equal (key, "private") || g_str_equal (key, "public")))
        return;
    set_zone (connection, g_str_equal (key, "private") ? PRIVATE : PUBLIC, forget_unless_ok, g_strdup (uuid));
}

static void
on_closed (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
           const gchar *signal_name, GVariant *parameters, gpointer unused)
{
    /* dismissed (reason 2) without an answer: public, as it is already, and not asked again */
    guint32 id, reason;
    g_variant_get (parameters, "(uu)", &id, &reason);
    g_autofree gchar *uuid = NULL;
    if (!g_hash_table_steal_extended (asking, GUINT_TO_POINTER (id), NULL, (gpointer *) &uuid))
        return;
    NMRemoteConnection *connection = nm_client_get_connection_by_uuid (client, uuid);
    if (connection && reason == 2 && !*zone_of (NM_CONNECTION (connection)))
        set_zone (connection, PUBLIC, NULL, NULL);
}

static int
run_asker (void)
{
    g_autofree gchar *zone = default_zone ();
    if (!g_str_equal (zone, PUBLIC)) {
        g_printerr ("The firewall's default zone isn't %s: nothing to ask\n", PUBLIC);
        return 0;
    }
    asking = g_hash_table_new_full (g_direct_hash, g_direct_equal, NULL, g_free);
    asked = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, NULL);
    g_dbus_connection_signal_subscribe (session, "org.freedesktop.Notifications", "org.freedesktop.Notifications",
                                        "ActionInvoked", "/org/freedesktop/Notifications", NULL,
                                        G_DBUS_SIGNAL_FLAGS_NONE, on_action, NULL, NULL);
    g_dbus_connection_signal_subscribe (session, "org.freedesktop.Notifications", "org.freedesktop.Notifications",
                                        "NotificationClosed", "/org/freedesktop/Notifications", NULL,
                                        G_DBUS_SIGNAL_FLAGS_NONE, on_closed, NULL, NULL);
    g_signal_connect (client, NM_CLIENT_ACTIVE_CONNECTION_ADDED, G_CALLBACK (on_active_added), NULL);
    const GPtrArray *actives = nm_client_get_active_connections (client);
    for (guint i = 0; i < actives->len; i++)
        watch (actives->pdata[i]);
    g_main_loop_run (g_main_loop_new (NULL, FALSE));
    return 0;
}

static int
list (void)
{
    g_autoptr (JsonBuilder) builder = json_builder_new ();
    json_builder_begin_array (builder);
    const GPtrArray *connections = nm_client_get_connections (client);
    for (guint i = 0; i < connections->len; i++) {
        NMConnection *connection = connections->pdata[i];
        const gchar *kind = asked_kind (connection);
        if (!kind)
            continue;
        const gchar *zone = zone_of (connection);
        json_builder_begin_object (builder);
        json_builder_set_member_name (builder, "name");
        json_builder_add_string_value (builder, nm_connection_get_id (connection));
        json_builder_set_member_name (builder, "uuid");
        json_builder_add_string_value (builder, nm_connection_get_uuid (connection));
        json_builder_set_member_name (builder, "kind");
        json_builder_add_string_value (builder, kind);
        json_builder_set_member_name (builder, "profile");
        json_builder_add_string_value (builder, g_str_equal (zone, PRIVATE)  ? "private"
                                                : g_str_equal (zone, PUBLIC) ? "public"
                                                                             : "not asked");
        json_builder_end_object (builder);
    }
    json_builder_end_array (builder);
    g_autoptr (JsonGenerator) generator = json_generator_new ();
    g_autoptr (JsonNode) root = json_builder_get_root (builder);
    json_generator_set_root (generator, root);
    json_generator_set_pretty (generator, TRUE);
    json_generator_set_indent (generator, 1);
    g_autofree gchar *text = json_generator_to_data (generator, NULL);
    g_print ("%s\n", text);
    return 0;
}

typedef struct {
    GMainLoop *loop;
    gboolean ok;
} Waiting;

static void
set_done (gboolean ok, gpointer data)
{
    Waiting *waiting = data;
    waiting->ok = ok;
    g_main_loop_quit (waiting->loop);
}

static int
set_profile (const gchar *name, gboolean private)
{
    const GPtrArray *connections = nm_client_get_connections (client);
    NMRemoteConnection *found = NULL;
    for (guint i = 0; i < connections->len && !found; i++) {
        NMConnection *connection = connections->pdata[i];
        if (g_strcmp0 (name, nm_connection_get_uuid (connection)) == 0 ||
            g_strcmp0 (name, nm_connection_get_id (connection)) == 0)
            found = connections->pdata[i];
    }
    if (!found) {
        g_printerr ("No network “%s”\n", name);
        return 1;
    }
    Waiting waiting = {g_main_loop_new (NULL, FALSE), FALSE};
    set_zone (found, private ? PRIVATE : PUBLIC, set_done, &waiting);
    g_main_loop_run (waiting.loop);
    g_main_loop_unref (waiting.loop);
    return waiting.ok ? 0 : 1;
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

    g_autoptr (GError) error = NULL;
    client = nm_client_new (NULL, &error);
    if (!client) {
        g_printerr ("%s\n", error->message);
        return 1;
    }
    if (argc == 1) {
        session = g_bus_get_sync (G_BUS_TYPE_SESSION, NULL, &error);
        if (!session) {
            g_printerr ("%s\n", error->message);
            return 1;
        }
        return run_asker ();
    }
    if (argc == 2 && g_str_equal (argv[1], "--list"))
        return list ();
    if (argc == 3 && (g_str_equal (argv[1], "--private") || g_str_equal (argv[1], "--public")))
        return set_profile (argv[2], g_str_equal (argv[1], "--private"));
    g_printerr ("hoeen-network-profile [--list | --private NAME | --public NAME]\n");
    return 2;
}
