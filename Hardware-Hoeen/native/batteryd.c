/* Hoeen battery service: how long the batteries of wireless devices (mouse, keyboard, headphones, game controllers ...)
 * still last. UPower knows their levels but no times (only laptop batteries report one) and keeps a usable history only
 * for some of them, so this service records the levels while it runs and estimates the time left from how fast a level
 * has dropped since the device was last charged: a calendar time ("about 2 days"), the hours the computer was off
 * included.
 *
 * The left, right and case batteries of wireless earbuds, which UPower knows nothing of, come from hoeen-earbuds
 * (earbuds.py: the makers' protocols); it runs only while a Bluetooth audio device is connected: this service watches
 * BlueZ (without starting it) and starts it then.
 *
 * Runs as the user on the session bus; the levels are kept in ~/.local/state/hoeen-batteries/history.json.
 * GetDevices: JSON list of the UPower devices with "seconds" (left) or "estimating" (not enough of a fall yet), and
 *   "parts" ({"left", "right", "case"}, each {"level", "charging"} or null) for earbuds; earbuds UPower doesn't list
 *   come as entries of their own, with "path" their BlueZ object.
 * GetEstimates: UPower object path -> seconds left, -1 while estimating (devices that charge are left out).
 * GetParts: UPower object path -> (left, left charging, right, right charging, case, case charging) of earbuds, levels
 *   in percent, -1 where unknown.
 * GetEarbuds: JSON list of the connected earbuds whose parts are known: address, name, path (BlueZ), icon, left,
 *   right, case, source (soundcore, galaxy, sony, apple, fastpair), updated (unix time).
 * hoeen-batteryd --estimate prints GetDevices' answer once (for tests).
 *
 * Was Python with the earbuds inside (19 MB all session); in C with GLib, which every GNOME process has loaded
 * already, about a megabyte, the earbuds' Python only while earbuds are there. */

#include <math.h>
#include <signal.h>
#include <string.h>

#include <gio/gio.h>
#include <glib-unix.h>
#include <glib/gstdio.h>
#include <json-glib/json-glib.h>

#define BUS_NAME "io.github.rettungsreifen.Batteries"
#define OBJECT_PATH "/io/github/rettungsreifen/Batteries"
#define INTERFACE "io.github.rettungsreifen.Batteries1"
#define UPOWER "org.freedesktop.UPower"
#define UPOWER_PATH "/org/freedesktop/UPower"
#define UPOWER_DEVICE "org.freedesktop.UPower.Device"
#define DISPLAY_DEVICE "/org/freedesktop/UPower/devices/DisplayDevice"
#define BLUEZ "org.bluez"
#define BLUEZ_DEVICE "org.bluez.Device1"
#define EARBUDS "io.github.rettungsreifen.Earbuds"
#define EARBUDS_PATH "/io/github/rettungsreifen/Earbuds"
#define EARBUDS_INTERFACE "io.github.rettungsreifen.Earbuds1"

#define TYPE_LINE_POWER 1
#define TYPE_HEADSET 17
#define STATE_CHARGING 1
#define STATE_DISCHARGING 2
#define STATE_FULLY_CHARGED 4
#define STATE_PENDING_CHARGE 5

#define HEARTBEAT_SEC (10 * 60)        /* a sample at least this often while a device is there */
#define KEEP_SEC (30 * 24 * 3600)      /* samples kept per device */
#define KEEP_SAMPLES 3000
#define SAVE_DELAY_SEC 60
#define CHARGE_RISE 3                  /* a level this much higher than before means the device was charged */
#define MIN_DROP 2                     /* an estimate needs the level to have dropped this much ... */
#define MIN_SPAN_SEC (30 * 60)         /* ... over at least this long */
#define MAX_ESTIMATE_SEC (90 * 24 * 3600)

static const gchar *INTERFACE_XML =
    "<node><interface name='" INTERFACE "'>"
    "<method name='GetDevices'><arg type='s' name='devices' direction='out'/></method>"
    "<method name='GetEstimates'><arg type='a{sx}' name='estimates' direction='out'/></method>"
    "<method name='GetParts'><arg type='a{s(ibibib)}' name='parts' direction='out'/></method>"
    "<method name='GetEarbuds'><arg type='s' name='earbuds' direction='out'/></method>"
    "<signal name='Changed'/>"
    "</interface></node>";

static const gchar *AUDIO_ICONS[] = {"audio-headset", "audio-headphones", "audio-card", NULL};

typedef struct {
    gint64 t;
    gdouble level;
    gint state;
} Sample;

static GDBusConnection *system_bus, *session;
static GHashTable *devices;            /* UPower path → GVariantDict of its properties */
static GPtrArray *device_order;        /* UPower paths in the order they came (as the Python dict kept them) */
static GHashTable *history;            /* device id → GArray of Sample */
static GHashTable *seeded;             /* device ids started from UPower's own history */
static GHashTable *bluez_audio;        /* BlueZ device path → GINT (1: connected audio device) */
static JsonNode *earbuds;              /* hoeen-earbuds' answer, an array; [] while it doesn't run */
static gboolean earbuds_running;
static gchar *state_file;
static guint save_id, changed_id;
static GMainLoop *loop;

/* ---------- properties ---------- */

static GVariant *
prop (GVariantDict *props, const gchar *key, const GVariantType *type)
{
    GVariant *value = props ? g_variant_dict_lookup_value (props, key, type) : NULL;
    return value;
}

static guint32
prop_u (GVariantDict *props, const gchar *key, guint32 fallback)
{
    g_autoptr (GVariant) value = prop (props, key, G_VARIANT_TYPE_UINT32);
    return value ? g_variant_get_uint32 (value) : fallback;
}

static gdouble
prop_d (GVariantDict *props, const gchar *key, gdouble fallback)
{
    g_autoptr (GVariant) value = prop (props, key, G_VARIANT_TYPE_DOUBLE);
    return value ? g_variant_get_double (value) : fallback;
}

static gboolean
prop_b (GVariantDict *props, const gchar *key, gboolean fallback)
{
    g_autoptr (GVariant) value = prop (props, key, G_VARIANT_TYPE_BOOLEAN);
    return value ? g_variant_get_boolean (value) : fallback;
}

static gint64
prop_x (GVariantDict *props, const gchar *key, gint64 fallback)
{
    g_autoptr (GVariant) value = prop (props, key, G_VARIANT_TYPE_INT64);
    return value ? g_variant_get_int64 (value) : fallback;
}

static gchar *
prop_s (GVariantDict *props, const gchar *key)
{
    g_autoptr (GVariant) value = prop (props, key, G_VARIANT_TYPE_STRING);
    return g_strdup (value ? g_variant_get_string (value, NULL) : "");
}

/* stays the same when the device reconnects (UPower's object path does not always) */
static gchar *
device_id (GVariantDict *props)
{
    gchar *serial = prop_s (props, "Serial");
    if (*serial)
        return serial;
    g_free (serial);
    return prop_s (props, "NativePath");
}

static gboolean
charging_state (gint state)
{
    return state == STATE_CHARGING || state == STATE_FULLY_CHARGED || state == STATE_PENDING_CHARGE;
}

/* ---------- the estimate ---------- */

/* seconds left at the rate the level fell since the last charge, or -1 without enough of a fall yet */
static gdouble
discharge_estimate (GArray *samples, gdouble percentage)
{
    if (!samples || samples->len == 0)
        return -1;
    /* the samples since the last charge, newest first: going back in time the level rises while discharging, a fall
       going back is where it was charged */
    g_autoptr (GArray) segment = g_array_new (FALSE, FALSE, sizeof (Sample));
    for (gint i = samples->len - 1; i >= 0; i--) {
        Sample sample = g_array_index (samples, Sample, i);
        if (charging_state (sample.state))
            break;
        if (segment->len &&
            sample.level < g_array_index (segment, Sample, segment->len - 1).level - CHARGE_RISE + 1)
            break;
        g_array_append_val (segment, sample);
    }
    /* the moments a lower level was first seen, oldest first; the first sample is left out, as it is unknown how long
       the device was at that level already */
    g_autoptr (GArray) steps = g_array_new (FALSE, FALSE, sizeof (Sample));
    gboolean have_lowest = FALSE;
    gdouble lowest = 0;
    for (gint i = segment->len - 1; i >= 0; i--) {
        Sample sample = g_array_index (segment, Sample, i);
        if (!have_lowest) {
            lowest = sample.level;
            have_lowest = TRUE;
        } else if (sample.level < lowest) {
            lowest = sample.level;
            g_array_append_val (steps, sample);
        }
    }
    if (steps->len < 2)
        return -1;
    Sample first = g_array_index (steps, Sample, 0), last = g_array_index (steps, Sample, steps->len - 1);
    if (first.level - last.level < MIN_DROP || last.t - first.t < MIN_SPAN_SEC)
        return -1;
    gdouble rate = (first.level - last.level) / (gdouble) (last.t - first.t);   /* percent per second */
    return MIN (percentage / rate, MAX_ESTIMATE_SEC);
}

/* ---------- the history file ---------- */

static gdouble
number (JsonNode *node)
{
    if (!node || !JSON_NODE_HOLDS_VALUE (node))
        return 0;
    GType type = json_node_get_value_type (node);
    if (type == G_TYPE_INT64)
        return (gdouble) json_node_get_int (node);
    if (type == G_TYPE_DOUBLE)
        return json_node_get_double (node);
    return 0;
}

static void
load (void)
{
    history = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, (GDestroyNotify) g_array_unref);
    g_autoptr (JsonParser) parser = json_parser_new ();
    if (!json_parser_load_from_file (parser, state_file, NULL) || !JSON_NODE_HOLDS_OBJECT (json_parser_get_root (parser)))
        return;
    JsonObject *object = json_node_get_object (json_parser_get_root (parser));
    g_autoptr (GList) keys = json_object_get_members (object);
    for (GList *key = keys; key; key = key->next) {
        JsonNode *list = json_object_get_member (object, key->data);
        if (!JSON_NODE_HOLDS_ARRAY (list))
            continue;
        JsonArray *array = json_node_get_array (list);
        GArray *samples = g_array_new (FALSE, FALSE, sizeof (Sample));
        for (guint i = 0; i < json_array_get_length (array); i++) {
            JsonNode *entry = json_array_get_element (array, i);
            if (!JSON_NODE_HOLDS_ARRAY (entry) || json_array_get_length (json_node_get_array (entry)) < 3)
                continue;
            JsonArray *values = json_node_get_array (entry);
            Sample sample = {(gint64) number (json_array_get_element (values, 0)),
                             number (json_array_get_element (values, 1)),
                             (gint) number (json_array_get_element (values, 2))};
            g_array_append_val (samples, sample);
        }
        g_hash_table_insert (history, g_strdup (key->data), samples);
    }
}

static gboolean
save (gpointer unused)
{
    if (save_id) {
        g_source_remove (save_id);
        save_id = 0;
    }
    g_autoptr (JsonBuilder) builder = json_builder_new ();
    json_builder_begin_object (builder);
    GHashTableIter iter;
    gpointer key, value;
    g_hash_table_iter_init (&iter, history);
    while (g_hash_table_iter_next (&iter, &key, &value)) {
        GArray *samples = value;
        json_builder_set_member_name (builder, key);
        json_builder_begin_array (builder);
        for (guint i = 0; i < samples->len; i++) {
            Sample sample = g_array_index (samples, Sample, i);
            json_builder_begin_array (builder);
            json_builder_add_int_value (builder, sample.t);
            json_builder_add_double_value (builder, sample.level);
            json_builder_add_int_value (builder, sample.state);
            json_builder_end_array (builder);
        }
        json_builder_end_array (builder);
    }
    json_builder_end_object (builder);
    g_autoptr (JsonGenerator) generator = json_generator_new ();
    g_autoptr (JsonNode) root = json_builder_get_root (builder);
    json_generator_set_root (generator, root);
    g_autofree gchar *folder = g_path_get_dirname (state_file);
    g_mkdir_with_parents (folder, 0700);
    g_autofree gchar *text = json_generator_to_data (generator, NULL);
    g_file_set_contents (state_file, text, -1, NULL);   /* written to a temporary file and renamed */
    return G_SOURCE_REMOVE;
}

static void
queue_save (void)
{
    if (!save_id)
        save_id = g_timeout_add_seconds (SAVE_DELAY_SEC, save, NULL);
}

static GArray *
samples_of (const gchar *key)
{
    GArray *samples = g_hash_table_lookup (history, key);
    if (!samples) {
        samples = g_array_new (FALSE, FALSE, sizeof (Sample));
        g_hash_table_insert (history, g_strdup (key), samples);
    }
    return samples;
}

/* ---------- Changed ---------- */

static gboolean
emit_changed (gpointer unused)
{
    changed_id = 0;
    if (session)
        g_dbus_connection_emit_signal (session, NULL, OBJECT_PATH, INTERFACE, "Changed", NULL, NULL);
    return G_SOURCE_REMOVE;
}

static void
queue_changed (void)
{
    if (session && !changed_id)
        changed_id = g_timeout_add (500, emit_changed, NULL);
}

/* ---------- UPower ---------- */

static void
record (GVariantDict *props, gboolean heartbeat)
{
    g_autofree gchar *key = device_id (props);
    if (!*key || !prop_b (props, "IsPresent", TRUE))
        return;
    gdouble level = prop_d (props, "Percentage", 0);
    gint state = (gint) prop_u (props, "State", 0);
    if (level <= 0)
        return;
    gint64 now = g_get_real_time () / G_USEC_PER_SEC;
    GArray *samples = samples_of (key);
    if (samples->len) {
        Sample last = g_array_index (samples, Sample, samples->len - 1);
        if (last.level == level && last.state == state && (!heartbeat || now - last.t < HEARTBEAT_SEC))
            return;
    }
    Sample sample = {now, level, state};
    g_array_append_val (samples, sample);
    gint64 cutoff = now - KEEP_SEC;
    guint drop = 0;
    while (drop < samples->len &&
           (g_array_index (samples, Sample, drop).t < cutoff || samples->len - drop > KEEP_SAMPLES))
        drop++;
    if (drop)
        g_array_remove_range (samples, 0, drop);
    queue_save ();
}

static gint
by_time (gconstpointer a, gconstpointer b)
{
    gint64 x = ((const Sample *) a)->t, y = ((const Sample *) b)->t;
    return x < y ? -1 : x > y;
}

/* start from UPower's own history where it keeps one (it does for some devices, with levels) */
static void
seed (const gchar *path, GVariantDict *props)
{
    g_autofree gchar *key = device_id (props);
    if (!*key || g_hash_table_contains (seeded, key) || !prop_b (props, "HasHistory", FALSE))
        return;
    g_hash_table_add (seeded, g_strdup (key));
    g_autoptr (GVariant) reply = g_dbus_connection_call_sync (
        system_bus, UPOWER, path, UPOWER_DEVICE, "GetHistory", g_variant_new ("(suu)", "charge", 0, 1000),
        G_VARIANT_TYPE ("(a(udu))"), G_DBUS_CALL_FLAGS_NONE, -1, NULL, NULL);
    if (!reply)
        return;
    GArray *samples = samples_of (key);
    g_autoptr (GHashTable) known = g_hash_table_new (g_int64_hash, g_int64_equal);
    for (guint i = 0; i < samples->len; i++)
        g_hash_table_add (known, &g_array_index (samples, Sample, i).t);
    gint64 cutoff = g_get_real_time () / G_USEC_PER_SEC - KEEP_SEC;
    g_autoptr (GVariantIter) entries = NULL;
    g_variant_get (reply, "(a(udu))", &entries);
    guint32 t, state;
    gdouble level;
    g_autoptr (GArray) added = g_array_new (FALSE, FALSE, sizeof (Sample));
    while (g_variant_iter_next (entries, "(udu)", &t, &level, &state)) {
        gint64 time = t;
        if (state != 0 && level > 0 && time >= cutoff && !g_hash_table_contains (known, &time)) {
            Sample sample = {time, level, (gint) state};
            g_array_append_val (added, sample);
        }
    }
    g_hash_table_remove_all (known);   /* it points into samples, which grows now */
    g_array_append_vals (samples, added->data, added->len);
    g_array_sort (samples, by_time);
}

static void
add_device (const gchar *path)
{
    if (g_str_equal (path, DISPLAY_DEVICE))
        return;
    g_autoptr (GVariant) reply = g_dbus_connection_call_sync (
        system_bus, UPOWER, path, "org.freedesktop.DBus.Properties", "GetAll", g_variant_new ("(s)", UPOWER_DEVICE),
        G_VARIANT_TYPE ("(a{sv})"), G_DBUS_CALL_FLAGS_NONE, -1, NULL, NULL);
    if (!reply)
        return;
    g_autoptr (GVariant) all = g_variant_get_child_value (reply, 0);
    GVariantDict *props = g_variant_dict_new (all);
    if (prop_u (props, "Type", 0) == TYPE_LINE_POWER) {
        g_variant_dict_unref (props);
        return;
    }
    if (!g_hash_table_contains (devices, path))
        g_ptr_array_add (device_order, g_strdup (path));
    g_hash_table_insert (devices, g_strdup (path), props);
    seed (path, props);
    record (props, FALSE);
    queue_changed ();
}

static void
remove_device (const gchar *path)
{
    if (g_hash_table_remove (devices, path)) {
        for (guint i = 0; i < device_order->len; i++)
            if (g_str_equal (device_order->pdata[i], path)) {
                g_ptr_array_remove_index (device_order, i);
                break;
            }
        queue_changed ();
    }
}

static void
on_upower (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
           const gchar *signal_name, GVariant *parameters, gpointer unused)
{
    const gchar *device;
    g_variant_get (parameters, "(&o)", &device);
    if (g_str_equal (signal_name, "DeviceAdded"))
        add_device (device);
    else
        remove_device (device);
}

static void
on_device_properties (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
                      const gchar *signal_name, GVariant *parameters, gpointer unused)
{
    GVariantDict *props = g_hash_table_lookup (devices, path);
    if (!props)
        return;
    g_autoptr (GVariant) changed = NULL;
    g_variant_get (parameters, "(&s@a{sv}@as)", NULL, &changed, NULL);
    GVariantIter iter;
    const gchar *key;
    GVariant *value;
    gboolean matters = FALSE;
    g_variant_iter_init (&iter, changed);
    while (g_variant_iter_next (&iter, "{&sv}", &key, &value)) {
        g_variant_dict_insert_value (props, key, value);
        matters |= g_str_equal (key, "Percentage") || g_str_equal (key, "State") || g_str_equal (key, "IsPresent") ||
                   g_str_equal (key, "TimeToEmpty") || g_str_equal (key, "TimeToFull");
        g_variant_unref (value);
    }
    if (matters) {
        record (props, FALSE);
        queue_changed ();
    }
}

static gboolean
heartbeat (gpointer unused)
{
    for (guint i = 0; i < device_order->len; i++)
        record (g_hash_table_lookup (devices, device_order->pdata[i]), TRUE);
    return G_SOURCE_CONTINUE;
}

static void
watch_upower (void)
{
    g_dbus_connection_signal_subscribe (system_bus, UPOWER, UPOWER, "DeviceAdded", UPOWER_PATH, NULL,
                                        G_DBUS_SIGNAL_FLAGS_NONE, on_upower, NULL, NULL);
    g_dbus_connection_signal_subscribe (system_bus, UPOWER, UPOWER, "DeviceRemoved", UPOWER_PATH, NULL,
                                        G_DBUS_SIGNAL_FLAGS_NONE, on_upower, NULL, NULL);
    g_dbus_connection_signal_subscribe (system_bus, UPOWER, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                        NULL, UPOWER_DEVICE, G_DBUS_SIGNAL_FLAGS_NONE, on_device_properties, NULL,
                                        NULL);
    g_autoptr (GError) error = NULL;
    g_autoptr (GVariant) reply = g_dbus_connection_call_sync (system_bus, UPOWER, UPOWER_PATH, UPOWER,
                                                              "EnumerateDevices", NULL, G_VARIANT_TYPE ("(ao)"),
                                                              G_DBUS_CALL_FLAGS_NONE, -1, NULL, &error);
    if (!reply) {
        g_printerr ("UPower: %s\n", error->message);
        return;
    }
    g_autoptr (GVariantIter) paths = NULL;
    const gchar *path;
    g_variant_get (reply, "(ao)", &paths);
    while (g_variant_iter_next (paths, "&o", &path))
        add_device (path);
}

/* ---------- the earbuds (hoeen-earbuds, while a Bluetooth audio device is connected) ---------- */

static void
got_earbuds (GObject *source, GAsyncResult *result, gpointer unused)
{
    g_autoptr (GVariant) reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, NULL);
    if (!reply)
        return;
    const gchar *text;
    g_variant_get (reply, "(&s)", &text);
    g_autoptr (JsonParser) parser = json_parser_new ();
    if (json_parser_load_from_data (parser, text, -1, NULL) && JSON_NODE_HOLDS_ARRAY (json_parser_get_root (parser))) {
        json_node_unref (earbuds);
        earbuds = json_node_copy (json_parser_get_root (parser));
        queue_changed ();
    }
}

static void
ask_earbuds (void)
{
    g_dbus_connection_call (session, EARBUDS, EARBUDS_PATH, EARBUDS_INTERFACE, "GetEarbuds", NULL,
                            G_VARIANT_TYPE ("(s)"), G_DBUS_CALL_FLAGS_NO_AUTO_START, -1, NULL, got_earbuds, NULL);
}

static void
on_earbuds_changed (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
                    const gchar *signal_name, GVariant *parameters, gpointer unused)
{
    ask_earbuds ();
}

static void
earbuds_appeared (GDBusConnection *bus, const gchar *name, const gchar *owner, gpointer unused)
{
    earbuds_running = TRUE;
    ask_earbuds ();
}

static void
earbuds_vanished (GDBusConnection *bus, const gchar *name, gpointer unused)
{
    earbuds_running = FALSE;
    if (json_array_get_length (json_node_get_array (earbuds))) {
        json_node_unref (earbuds);
        earbuds = json_node_init_array (json_node_alloc (), json_array_new ());
        queue_changed ();
    }
}

/* a Bluetooth audio device connected: the earbuds' service started, if it isn't running */
static void
check_audio (void)
{
    GHashTableIter iter;
    gpointer value;
    gboolean audio = FALSE;
    g_hash_table_iter_init (&iter, bluez_audio);
    while (g_hash_table_iter_next (&iter, NULL, &value))
        audio |= (GPOINTER_TO_INT (value) & 3) == 3;   /* connected and an audio device */
    if (audio && !earbuds_running && session)
        g_dbus_connection_call (session, EARBUDS, EARBUDS_PATH, EARBUDS_INTERFACE, "Watch", NULL, NULL,
                                G_DBUS_CALL_FLAGS_NONE, -1, NULL, NULL, NULL);
}

static gboolean
is_audio_icon (const gchar *icon)
{
    return icon && g_strv_contains (AUDIO_ICONS, icon);
}

/* a BlueZ device's properties (all, or what changed) into what is known of it */
static void
bluez_device (const gchar *path, GVariant *properties)
{
    gint known = GPOINTER_TO_INT (g_hash_table_lookup (bluez_audio, path));
    gboolean have = g_hash_table_contains (bluez_audio, path);
    /* bit 0: connected, bit 1: an audio device, bit 2: the icon is known */
    gboolean connected = known & 1, audio = known & 2, icon_known = known & 4;
    g_autoptr (GVariant) value = NULL;
    if ((value = g_variant_lookup_value (properties, "Connected", G_VARIANT_TYPE_BOOLEAN)))
        connected = g_variant_get_boolean (value);
    g_clear_pointer (&value, g_variant_unref);
    if ((value = g_variant_lookup_value (properties, "Icon", G_VARIANT_TYPE_STRING))) {
        audio = is_audio_icon (g_variant_get_string (value, NULL));
        icon_known = TRUE;
    }
    if (!have && !icon_known && connected) {
        /* a device not seen before, its icon unknown: asked once, without starting BlueZ */
        g_autoptr (GVariant) reply = g_dbus_connection_call_sync (
            system_bus, BLUEZ, path, "org.freedesktop.DBus.Properties", "Get",
            g_variant_new ("(ss)", BLUEZ_DEVICE, "Icon"), G_VARIANT_TYPE ("(v)"), G_DBUS_CALL_FLAGS_NO_AUTO_START, 2000,
            NULL, NULL);
        if (reply) {
            g_autoptr (GVariant) boxed = g_variant_get_child_value (reply, 0);
            g_autoptr (GVariant) icon = g_variant_get_variant (boxed);
            if (g_variant_is_of_type (icon, G_VARIANT_TYPE_STRING))
                audio = is_audio_icon (g_variant_get_string (icon, NULL));
        }
        icon_known = TRUE;
    }
    g_hash_table_insert (bluez_audio, g_strdup (path), GINT_TO_POINTER ((connected ? 1 : 0) | (audio ? 2 : 0) |
                                                                         (icon_known ? 4 : 0)));
    check_audio ();
}

static void
on_bluez_objects (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
                  const gchar *signal_name, GVariant *parameters, gpointer unused)
{
    if (g_str_equal (signal_name, "InterfacesAdded")) {
        const gchar *object;
        g_autoptr (GVariant) interfaces = NULL;
        g_variant_get (parameters, "(&o@a{sa{sv}})", &object, &interfaces);
        g_autoptr (GVariant) properties = g_variant_lookup_value (interfaces, BLUEZ_DEVICE, G_VARIANT_TYPE_VARDICT);
        if (properties)
            bluez_device (object, properties);
    } else {
        const gchar *object;
        g_autoptr (GVariantIter) gone = NULL;
        const gchar *name;
        g_variant_get (parameters, "(&oas)", &object, &gone);
        while (g_variant_iter_next (gone, "&s", &name))
            if (g_str_equal (name, BLUEZ_DEVICE))
                g_hash_table_remove (bluez_audio, object);
    }
}

static void
on_bluez_properties (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
                     const gchar *signal_name, GVariant *parameters, gpointer unused)
{
    g_autoptr (GVariant) changed = NULL;
    g_variant_get (parameters, "(&s@a{sv}@as)", NULL, &changed, NULL);
    bluez_device (path, changed);
}

static void
got_bluez_objects (GObject *source, GAsyncResult *result, gpointer unused)
{
    g_autoptr (GVariant) reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, NULL);
    if (!reply)
        return;   /* BlueZ doesn't run (no Bluetooth here, or not yet): its signals say when devices come */
    g_autoptr (GVariantIter) objects = NULL;
    const gchar *object;
    GVariant *interfaces;
    g_variant_get (reply, "(a{oa{sa{sv}}})", &objects);
    while (g_variant_iter_next (objects, "{&o@a{sa{sv}}}", &object, &interfaces)) {
        g_autoptr (GVariant) properties = g_variant_lookup_value (interfaces, BLUEZ_DEVICE, G_VARIANT_TYPE_VARDICT);
        if (properties)
            bluez_device (object, properties);
        g_variant_unref (interfaces);
    }
}

static void
watch_bluez (void)
{
    bluez_audio = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, NULL);
    g_dbus_connection_signal_subscribe (system_bus, BLUEZ, "org.freedesktop.DBus.ObjectManager", NULL, "/", NULL,
                                        G_DBUS_SIGNAL_FLAGS_NONE, on_bluez_objects, NULL, NULL);
    g_dbus_connection_signal_subscribe (system_bus, BLUEZ, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                        NULL, BLUEZ_DEVICE, G_DBUS_SIGNAL_FLAGS_NONE, on_bluez_properties, NULL,
                                        NULL);
    /* without starting BlueZ: on a computer without Bluetooth it doesn't run, and asking it to start would make
       systemd try and write that it couldn't */
    g_dbus_connection_call (system_bus, BLUEZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", NULL,
                            G_VARIANT_TYPE ("(a{oa{sa{sv}}})"), G_DBUS_CALL_FLAGS_NO_AUTO_START, -1, NULL,
                            got_bluez_objects, NULL);
    g_dbus_connection_signal_subscribe (session, EARBUDS, EARBUDS_INTERFACE, "Changed", EARBUDS_PATH, NULL,
                                        G_DBUS_SIGNAL_FLAGS_NONE, on_earbuds_changed, NULL, NULL);
    g_bus_watch_name_on_connection (session, EARBUDS, G_BUS_NAME_WATCHER_FLAGS_NONE, earbuds_appeared,
                                    earbuds_vanished, NULL, NULL);
}

/* ---------- the answers ---------- */

static JsonObject *
earbuds_entry (gint index)
{
    JsonNode *node = json_array_get_element (json_node_get_array (earbuds), index);
    return node && JSON_NODE_HOLDS_OBJECT (node) ? json_node_get_object (node) : NULL;
}

static const gchar *
entry_string (JsonObject *entry, const gchar *name)
{
    JsonNode *node = entry ? json_object_get_member (entry, name) : NULL;
    return node && JSON_NODE_HOLDS_VALUE (node) && json_node_get_value_type (node) == G_TYPE_STRING
               ? json_node_get_string (node)
               : "";
}

static void
add_parts (JsonBuilder *builder, JsonObject *buds)
{
    json_builder_begin_object (builder);
    const gchar *keys[] = {"left", "right", "case"};
    for (guint i = 0; i < G_N_ELEMENTS (keys); i++) {
        json_builder_set_member_name (builder, keys[i]);
        JsonNode *part = json_object_get_member (buds, keys[i]);
        if (part && JSON_NODE_HOLDS_OBJECT (part))
            json_builder_add_value (builder, json_node_copy (part));
        else
            json_builder_add_null_value (builder);
    }
    json_builder_end_object (builder);
}

/* the devices as GetDevices tells them */
static JsonNode *
get_devices (void)
{
    guint count = json_array_get_length (json_node_get_array (earbuds));
    g_autofree gboolean *listed = g_new0 (gboolean, count + 1);
    g_autoptr (JsonBuilder) builder = json_builder_new ();
    json_builder_begin_array (builder);
    for (guint i = 0; i < device_order->len; i++) {
        const gchar *path = device_order->pdata[i];
        GVariantDict *props = g_hash_table_lookup (devices, path);
        gint state = (gint) prop_u (props, "State", 0);
        gdouble level = prop_d (props, "Percentage", 0);
        gint64 seconds = -1;
        if (state == STATE_DISCHARGING && prop_x (props, "TimeToEmpty", 0) > 0) {
            seconds = prop_x (props, "TimeToEmpty", 0);
        } else if (!charging_state (state) && level > 0) {
            g_autofree gchar *key = device_id (props);
            gdouble estimate = discharge_estimate (g_hash_table_lookup (history, key), level);
            seconds = estimate >= 0 ? (gint64) estimate : -1;
        }
        g_autofree gchar *model = prop_s (props, "Model");
        g_autofree gchar *serial = prop_s (props, "Serial");
        g_autofree gchar *native = prop_s (props, "NativePath");
        g_autofree gchar *serial_upper = g_ascii_strup (serial, -1);
        json_builder_begin_object (builder);
        json_builder_set_member_name (builder, "path");
        json_builder_add_string_value (builder, path);
        json_builder_set_member_name (builder, "model");
        json_builder_add_string_value (builder, model);
        json_builder_set_member_name (builder, "type");
        json_builder_add_int_value (builder, prop_u (props, "Type", 0));
        json_builder_set_member_name (builder, "power_supply");
        json_builder_add_boolean_value (builder, prop_b (props, "PowerSupply", FALSE));
        json_builder_set_member_name (builder, "percentage");
        json_builder_add_double_value (builder, level);
        json_builder_set_member_name (builder, "state");
        json_builder_add_int_value (builder, state);
        json_builder_set_member_name (builder, "time_to_full");
        json_builder_add_int_value (builder, state == STATE_CHARGING ? prop_x (props, "TimeToFull", 0) : 0);
        json_builder_set_member_name (builder, "seconds");
        if (seconds >= 0)
            json_builder_add_int_value (builder, seconds);
        else
            json_builder_add_null_value (builder);
        json_builder_set_member_name (builder, "estimating");
        json_builder_add_boolean_value (builder, seconds < 0 && !charging_state (state) && level > 0);
        json_builder_set_member_name (builder, "parts");
        gboolean found = FALSE;
        for (guint j = 0; j < count && !found; j++) {
            JsonObject *buds = earbuds_entry (j);
            g_autofree gchar *address = g_ascii_strup (entry_string (buds, "address"), -1);
            if (buds && (g_str_equal (address, serial_upper) || g_str_equal (entry_string (buds, "path"), native))) {
                listed[j] = found = TRUE;
                add_parts (builder, buds);
            }
        }
        if (!found)
            json_builder_add_null_value (builder);
        json_builder_end_object (builder);
    }
    /* earbuds that report no battery level of their own over Bluetooth: the lower bud is the level */
    for (guint j = 0; j < count; j++) {
        JsonObject *buds = earbuds_entry (j);
        if (!buds || listed[j])
            continue;
        gdouble lowest = 1e9;
        gboolean any = FALSE, charging = TRUE;
        const gchar *sides[] = {"left", "right"};
        for (guint k = 0; k < 2; k++) {
            JsonNode *part = json_object_get_member (buds, sides[k]);
            if (!part || !JSON_NODE_HOLDS_OBJECT (part))
                continue;
            JsonObject *p = json_node_get_object (part);
            any = TRUE;
            lowest = MIN (lowest, json_object_get_double_member_with_default (p, "level", 0));
            charging &= json_object_get_boolean_member_with_default (p, "charging", FALSE);
        }
        json_builder_begin_object (builder);
        json_builder_set_member_name (builder, "path");
        json_builder_add_string_value (builder, entry_string (buds, "path"));
        json_builder_set_member_name (builder, "model");
        json_builder_add_string_value (builder, entry_string (buds, "name"));
        json_builder_set_member_name (builder, "type");
        json_builder_add_int_value (builder, TYPE_HEADSET);
        json_builder_set_member_name (builder, "power_supply");
        json_builder_add_boolean_value (builder, FALSE);
        json_builder_set_member_name (builder, "percentage");
        json_builder_add_double_value (builder, any ? lowest : 0.0);
        json_builder_set_member_name (builder, "state");
        json_builder_add_int_value (builder, any && charging ? STATE_CHARGING : STATE_DISCHARGING);
        json_builder_set_member_name (builder, "time_to_full");
        json_builder_add_int_value (builder, 0);
        json_builder_set_member_name (builder, "seconds");
        json_builder_add_null_value (builder);
        json_builder_set_member_name (builder, "estimating");
        json_builder_add_boolean_value (builder, FALSE);
        json_builder_set_member_name (builder, "parts");
        add_parts (builder, buds);
        json_builder_end_object (builder);
    }
    json_builder_end_array (builder);
    return json_builder_get_root (builder);
}

static gchar *
to_text (JsonNode *node, gboolean pretty)
{
    g_autoptr (JsonGenerator) generator = json_generator_new ();
    json_generator_set_root (generator, node);
    json_generator_set_pretty (generator, pretty);
    json_generator_set_indent (generator, 2);
    return json_generator_to_data (generator, NULL);
}

static void
on_method_call (GDBusConnection *connection, const gchar *sender, const gchar *path, const gchar *interface,
                const gchar *method, GVariant *parameters, GDBusMethodInvocation *invocation, gpointer unused)
{
    if (g_str_equal (method, "GetEarbuds")) {
        g_autofree gchar *text = to_text (earbuds, FALSE);
        g_dbus_method_invocation_return_value (invocation, g_variant_new ("(s)", text));
        return;
    }
    g_autoptr (JsonNode) list = get_devices ();
    JsonArray *array = json_node_get_array (list);
    if (g_str_equal (method, "GetDevices")) {
        g_autofree gchar *text = to_text (list, FALSE);
        g_dbus_method_invocation_return_value (invocation, g_variant_new ("(s)", text));
    } else if (g_str_equal (method, "GetEstimates")) {
        GVariantBuilder estimates;
        g_variant_builder_init (&estimates, G_VARIANT_TYPE ("a{sx}"));
        for (guint i = 0; i < json_array_get_length (array); i++) {
            JsonObject *device = json_array_get_object_element (array, i);
            JsonNode *seconds = json_object_get_member (device, "seconds");
            gboolean known = !JSON_NODE_HOLDS_NULL (seconds);
            if (known || json_object_get_boolean_member (device, "estimating"))
                g_variant_builder_add (&estimates, "{sx}", json_object_get_string_member (device, "path"),
                                       known ? json_node_get_int (seconds) : (gint64) -1);
        }
        g_dbus_method_invocation_return_value (invocation, g_variant_new ("(a{sx})", &estimates));
    } else if (g_str_equal (method, "GetParts")) {
        GVariantBuilder parts;
        g_variant_builder_init (&parts, G_VARIANT_TYPE ("a{s(ibibib)}"));
        for (guint i = 0; i < json_array_get_length (array); i++) {
            JsonObject *device = json_array_get_object_element (array, i);
            JsonNode *node = json_object_get_member (device, "parts");
            const gchar *device_path = json_object_get_string_member (device, "path");
            if (JSON_NODE_HOLDS_NULL (node) || !g_str_has_prefix (device_path, "/org/freedesktop/UPower/"))
                continue;
            JsonObject *device_parts = json_node_get_object (node);
            gint levels[3];
            gboolean charging[3];
            const gchar *keys[] = {"left", "right", "case"};
            for (guint k = 0; k < 3; k++) {
                JsonNode *part = json_object_get_member (device_parts, keys[k]);
                gboolean have = part && JSON_NODE_HOLDS_OBJECT (part);
                levels[k] = have ? (gint) json_object_get_int_member_with_default (json_node_get_object (part),
                                                                                   "level", -1)
                                 : -1;
                charging[k] = have && json_object_get_boolean_member_with_default (json_node_get_object (part),
                                                                                   "charging", FALSE);
            }
            g_variant_builder_add (&parts, "{s(ibibib)}", device_path, levels[0], charging[0], levels[1], charging[1],
                                   levels[2], charging[2]);
        }
        g_dbus_method_invocation_return_value (invocation, g_variant_new ("(a{s(ibibib)})", &parts));
    }
}

static const GDBusInterfaceVTable vtable = {on_method_call, NULL, NULL, {0}};

static void
on_bus_acquired (GDBusConnection *connection, const gchar *name, gpointer unused)
{
    g_autoptr (GDBusNodeInfo) node = g_dbus_node_info_new_for_xml (INTERFACE_XML, NULL);
    g_dbus_connection_register_object (connection, OBJECT_PATH, node->interfaces[0], &vtable, NULL, NULL, NULL);
}

static gboolean
quit (gpointer unused)
{
    save (NULL);
    g_main_loop_quit (loop);
    return G_SOURCE_REMOVE;
}

static void
on_name_lost (GDBusConnection *connection, const gchar *name, gpointer unused)
{
    quit (NULL);
}

static void
move_old_state (void)
{
    /* the folder of the earlier MacTahoe Hardware: moved over once */
    g_autofree gchar *old = g_build_filename (g_get_user_state_dir (), "mactahoe-batteries", NULL);
    g_autofree gchar *new = g_path_get_dirname (state_file);
    if (g_file_test (old, G_FILE_TEST_IS_DIR) && !g_file_test (new, G_FILE_TEST_EXISTS)) {
        g_mkdir_with_parents (g_get_user_state_dir (), 0700);
        if (g_rename (old, new) != 0)
            g_printerr ("could not move %s\n", old);
    }
}

int
main (int argc, char **argv)
{
    state_file = g_build_filename (g_get_user_state_dir (), "hoeen-batteries", "history.json", NULL);
    move_old_state ();
    devices = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, (GDestroyNotify) g_variant_dict_unref);
    device_order = g_ptr_array_new_with_free_func (g_free);
    seeded = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, NULL);
    earbuds = json_node_init_array (json_node_alloc (), json_array_new ());
    load ();
    g_autoptr (GError) error = NULL;
    system_bus = g_bus_get_sync (G_BUS_TYPE_SYSTEM, NULL, &error);
    if (!system_bus) {
        g_printerr ("%s\n", error->message);
        return 1;
    }
    if (argc > 1 && g_str_equal (argv[1], "--estimate")) {
        /* the estimates without running the service (for testing) */
        watch_upower ();
        g_autoptr (JsonNode) list = get_devices ();
        g_autofree gchar *text = to_text (list, TRUE);
        g_print ("%s\n", text);
        return 0;
    }
    session = g_bus_get_sync (G_BUS_TYPE_SESSION, NULL, &error);
    if (!session) {
        g_printerr ("%s\n", error->message);
        return 1;
    }
    loop = g_main_loop_new (NULL, FALSE);
    watch_upower ();
    watch_bluez ();
    g_timeout_add_seconds (HEARTBEAT_SEC, heartbeat, NULL);
    g_bus_own_name_on_connection (session, BUS_NAME, G_BUS_NAME_OWNER_FLAGS_NONE, on_bus_acquired, on_name_lost,
                                  NULL, NULL);
    g_unix_signal_add (SIGTERM, quit, NULL);
    g_unix_signal_add (SIGINT, quit, NULL);
    g_main_loop_run (loop);
    return 0;
}
