/* Hoeen RGB service: applies the RGB settings made in GNOME Settings through OpenRGB's SDK server, keeps them in
 * ~/.config/hoeen-rgb/state.json and applies them again at login, to devices that turn up later (a Bluetooth keyboard
 * that connects) and after OpenRGB was restarted.
 *
 * Runs as the user on the session bus. Where nothing glows: no device found a while after login and RGB never set up
 * (no state.json), it stops the RGB server and itself; GNOME Settings' RGB page starts both again (D-Bus). It speaks
 * OpenRGB SDK protocol version 4 (OpenRGB 0.9), which OpenRGB 1.0 still serves: devices by index, no
 * acknowledgements.
 *
 *   hoeen-rgbd [--port N]          the service
 *   hoeen-rgbd [--port N] --dump   what GetState says, once
 * HOEEN_RGB_KEEP_SERVER: never stops the RGB server, HOEEN_RGB_NOTHING_TO_DO: seconds instead of 90 (tests).
 *
 * Was Python (19 MB all session); in C with GLib about a megabyte. What it sends, keeps and tells is the Python one's
 * (native/tests/rgbd.sh compares them byte for byte against a fake RGB server). */

#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

#include <gio/gio.h>
#include <glib-unix.h>
#include <glib/gstdio.h>
#include <json-glib/json-glib.h>

#define BUS_NAME "io.github.rettungsreifen.Rgb"
#define OBJECT_PATH "/io/github/rettungsreifen/Rgb"
#define INTERFACE "io.github.rettungsreifen.Rgb1"
#define HOST "127.0.0.1"
#define PORT 6742
#define PROTOCOL 4
#define CLIENT_NAME "GNOME Settings"
#define NOTHING_TO_DO_SEC 90           /* after login: devices found by then, or RGB set up before, or both RGB services go */
#define SERVER_UNIT "hoeen-rgb-server.service"

#define PKT_CONTROLLER_COUNT 0
#define PKT_CONTROLLER_DATA 1
#define PKT_PROTOCOL_VERSION 40
#define PKT_CLIENT_NAME 50
#define PKT_DEVICE_LIST_UPDATED 100
#define PKT_PROFILE_LIST 150
#define PKT_LOAD_PROFILE 152
#define PKT_UPDATE_LEDS 1050
#define PKT_UPDATE_MODE 1101

#define FLAG_HAS_SPEED (1 << 0)
#define FLAG_HAS_BRIGHTNESS (1 << 4)
#define FLAG_HAS_PER_LED_COLOR (1 << 5)
#define FLAG_HAS_MODE_SPECIFIC_COLOR (1 << 6)
#define FLAG_HAS_COLOR (FLAG_HAS_MODE_SPECIFIC_COLOR | FLAG_HAS_PER_LED_COLOR)

#define COLORS_PER_LED 1
#define COLORS_MODE_SPECIFIC 2

static const gchar *INTERFACE_XML =
    "<node><interface name='" INTERFACE "'>"
    "<method name='GetState'><arg type='s' name='state' direction='out'/></method>"
    "<method name='SetDevice'><arg type='u' name='index' direction='in'/><arg type='s' name='settings' "
    "direction='in'/></method>"
    "<method name='SetAll'><arg type='s' name='settings' direction='in'/></method>"
    "<method name='LoadProfile'><arg type='s' name='name' direction='in'/></method>"
    "<signal name='DevicesChanged'/>"
    "</interface></node>";

static const gchar *DEVICE_TYPES[] = {"motherboard", "dram", "gpu", "cooler", "ledstrip", "keyboard", "mouse",
                                      "mousemat", "headset", "headset-stand", "gamepad", "light", "speaker", "virtual",
                                      "storage", "case", "microphone", "accessory", "keypad", "laptop", "monitor",
                                      "unknown"};

/* effects offered for all devices at once, with the names devices use for them (first match wins) */
static const struct {
    const gchar *effect;
    const gchar *names[8];
} EFFECTS[] = {
    {"static", {"static", "direct", NULL}},
    {"breathing", {"breathing", "color pulse", "pulse", NULL}},
    {"cycle", {"color cycle", "spectrum cycle", "color shift", "spectrum", NULL}},
    {"rainbow", {"rainbow wave", "rainbow", "color wave", "wave", "spectrum cycle", "color cycle", "color shift", NULL}},
};

#define RGB_ERROR (g_quark_from_static_string ("hoeen-rgb"))

/* ---------- devices as OpenRGB tells them ---------- */

typedef struct {
    gint index;
    gchar *name;
    gint32 value;
    guint32 flags, speed_min, speed_max, brightness_min, brightness_max, colors_min, colors_max, speed, brightness,
        direction, color_mode;
    GArray *colors;                    /* guint32 */
} Mode;

typedef struct {
    guint index;
    const gchar *type;
    gchar *name, *vendor, *description, *version, *serial, *location;
    gint32 active_mode;
    GPtrArray *modes;                  /* Mode */
    guint leds;
    GArray *colors;                    /* guint32 */
} Device;

static void
mode_free (gpointer data)
{
    Mode *mode = data;
    g_free (mode->name);
    g_array_unref (mode->colors);
    g_free (mode);
}

static Mode *
mode_copy (const Mode *mode)
{
    Mode *copy = g_memdup2 (mode, sizeof *mode);
    copy->name = g_strdup (mode->name);
    copy->colors = g_array_copy (mode->colors);
    return copy;
}

static void
device_free (gpointer data)
{
    Device *device = data;
    g_free (device->name);
    g_free (device->vendor);
    g_free (device->description);
    g_free (device->version);
    g_free (device->serial);
    g_free (device->location);
    g_ptr_array_unref (device->modes);
    g_array_unref (device->colors);
    g_free (device);
}

static Mode *
mode_at (Device *device, gint64 index)
{
    return index >= 0 && index < device->modes->len ? device->modes->pdata[index] : NULL;
}

/* ---------- reading OpenRGB's packets ---------- */

typedef struct {
    const guint8 *data;
    gsize size, pos;
    gboolean short_read;
} Reader;

static gboolean
take (Reader *r, gsize length, const guint8 **out)
{
    if (r->short_read || r->size - r->pos < length) {
        r->short_read = TRUE;
        return FALSE;
    }
    *out = r->data + r->pos;
    r->pos += length;
    return TRUE;
}

static guint16
u16 (Reader *r)
{
    const guint8 *p;
    return take (r, 2, &p) ? (guint16) (p[0] | p[1] << 8) : 0;
}

static guint32
u32 (Reader *r)
{
    const guint8 *p;
    return take (r, 4, &p) ? (guint32) p[0] | (guint32) p[1] << 8 | (guint32) p[2] << 16 | (guint32) p[3] << 24 : 0;
}

static gint32
i32 (Reader *r)
{
    return (gint32) u32 (r);
}

static gchar *
string (Reader *r)
{
    gsize length = u16 (r);
    const guint8 *p;
    if (!take (r, length, &p))
        return g_strdup ("");
    while (length && p[length - 1] == '\0')
        length--;
    return g_utf8_make_valid ((const gchar *) p, length);
}

static void
skip (Reader *r, gsize length)
{
    const guint8 *p;
    take (r, length, &p);
}

/* ---------- the client (protocol version 4) ---------- */

static struct {
    int fd;                            /* -1: not connected */
    guint16 port;
    gboolean list_updated;
    void (*on_close) (void);
} client = {-1, PORT, FALSE, NULL};

static void
client_close (void)
{
    if (client.fd < 0)
        return;
    close (client.fd);
    client.fd = -1;
    if (client.on_close)
        client.on_close ();
}

static void
set_errno_error (GError **error, int saved)
{
    if (saved == EAGAIN || saved == EWOULDBLOCK || saved == ETIMEDOUT)
        g_set_error_literal (error, RGB_ERROR, saved, "timed out");
    else
        g_set_error (error, RGB_ERROR, saved, "[Errno %d] %s", saved, g_strerror (saved));
}

static gboolean
send_packet (guint32 device, guint32 packet, const void *payload, gsize length, GError **error)
{
    GByteArray *data = g_byte_array_sized_new (16 + length);
    guint32 header[3] = {GUINT32_TO_LE (device), GUINT32_TO_LE (packet), GUINT32_TO_LE ((guint32) length)};
    g_byte_array_append (data, (const guint8 *) "ORGB", 4);
    g_byte_array_append (data, (const guint8 *) header, sizeof header);
    if (length)
        g_byte_array_append (data, payload, length);
    gsize sent = 0;
    while (sent < data->len) {
        ssize_t n = send (client.fd, data->data + sent, data->len - sent, MSG_NOSIGNAL);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            int saved = errno;
            g_byte_array_unref (data);
            client_close ();
            set_errno_error (error, saved);
            return FALSE;
        }
        sent += n;
    }
    g_byte_array_unref (data);
    return TRUE;
}

static gboolean
read_exact (guint8 *buffer, gsize length, GError **error)
{
    while (length) {
        ssize_t n = recv (client.fd, buffer, length, 0);
        if (n < 0 && errno == EINTR)
            continue;
        if (n < 0) {
            set_errno_error (error, errno);
            return FALSE;
        }
        if (n == 0) {
            g_set_error_literal (error, RGB_ERROR, 0, "the RGB server closed the connection");
            return FALSE;
        }
        buffer += n;
        length -= n;
    }
    return TRUE;
}

/* a packet; DEVICE_LIST_UPDATED is noted */
static GBytes *
read_packet (guint32 *packet_id, GError **error)
{
    guint8 header[16];
    if (!read_exact (header, 16, error))
        return NULL;
    if (memcmp (header, "ORGB", 4) != 0) {
        g_set_error_literal (error, RGB_ERROR, 0, "unexpected data from OpenRGB");
        return NULL;
    }
    guint32 size;
    memcpy (packet_id, header + 8, 4);
    memcpy (&size, header + 12, 4);
    *packet_id = GUINT32_FROM_LE (*packet_id);
    size = GUINT32_FROM_LE (size);
    if (size > 64 * 1024 * 1024) {
        g_set_error_literal (error, RGB_ERROR, 0, "unexpected data from OpenRGB");
        return NULL;
    }
    guint8 *payload = g_malloc (size ? size : 1);
    if (size && !read_exact (payload, size, error)) {
        g_free (payload);
        return NULL;
    }
    if (*packet_id == PKT_DEVICE_LIST_UPDATED)
        client.list_updated = TRUE;
    return g_bytes_new_take (payload, size);
}

/* the answer to a request; notifications the server sends on its own between are noted and skipped */
static GBytes *
receive (guint32 packet, GError **error)
{
    for (;;) {
        guint32 id;
        GBytes *payload = read_packet (&id, error);
        if (!payload) {
            client_close ();
            return NULL;
        }
        if (id == packet)
            return payload;
        g_bytes_unref (payload);
    }
}

static gboolean
client_connect (GError **error)
{
    client_close ();
    int fd = socket (AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0) {
        set_errno_error (error, errno);
        return FALSE;
    }
    struct sockaddr_in address = {.sin_family = AF_INET, .sin_port = htons (client.port)};
    inet_pton (AF_INET, HOST, &address.sin_addr);
    if (connect (fd, (struct sockaddr *) &address, sizeof address) < 0 && errno != EINPROGRESS) {
        set_errno_error (error, errno);
        close (fd);
        return FALSE;
    }
    struct pollfd wait = {fd, POLLOUT, 0};
    int ready = poll (&wait, 1, 3000);
    int problem = 0;
    socklen_t problem_length = sizeof problem;
    if (ready <= 0 || getsockopt (fd, SOL_SOCKET, SO_ERROR, &problem, &problem_length) < 0 || problem) {
        set_errno_error (error, ready == 0 ? ETIMEDOUT : problem ? problem : errno);
        close (fd);
        return FALSE;
    }
    /* blocking from here on, three seconds at most for each step, as Python's socket.create_connection(timeout=3) */
    fcntl (fd, F_SETFL, fcntl (fd, F_GETFL) & ~O_NONBLOCK);
    struct timeval timeout = {3, 0};
    setsockopt (fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout);
    setsockopt (fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout);
    client.fd = fd;
    guint32 version = GUINT32_TO_LE (PROTOCOL);
    if (!send_packet (0, PKT_PROTOCOL_VERSION, &version, 4, error))
        return FALSE;
    g_autoptr (GBytes) answer = receive (PKT_PROTOCOL_VERSION, error);
    if (!answer)
        return FALSE;
    gsize size;
    const guint8 *data = g_bytes_get_data (answer, &size);
    guint32 server = size >= 4 ? (guint32) data[0] | data[1] << 8 | data[2] << 16 | (guint32) data[3] << 24 : 0;
    if (server < 2) {
        client_close ();
        g_set_error (error, RGB_ERROR, 0, "the RGB server is too old (protocol %u)", server);
        return FALSE;
    }
    if (!send_packet (0, PKT_CLIENT_NAME, CLIENT_NAME, sizeof CLIENT_NAME, error)) {
        client_close ();
        return FALSE;
    }
    return TRUE;
}

/* what the server sent on its own; TRUE if the device list changed since the last call */
static gboolean
read_notifications (GError **error)
{
    for (;;) {
        if (client.fd < 0)
            break;
        struct pollfd wait = {client.fd, POLLIN, 0};
        if (poll (&wait, 1, 0) <= 0 || !(wait.revents & (POLLIN | POLLHUP | POLLERR)))
            break;
        guint32 id;
        GBytes *payload = read_packet (&id, error);
        if (!payload) {
            client_close ();
            return FALSE;
        }
        g_bytes_unref (payload);
    }
    gboolean updated = client.list_updated;
    client.list_updated = FALSE;
    return updated;
}

static Mode *
parse_mode (Reader *r, gint index)
{
    Mode *mode = g_new0 (Mode, 1);
    mode->index = index;
    mode->name = string (r);
    mode->value = i32 (r);
    mode->flags = u32 (r);
    guint32 *fields[] = {&mode->speed_min, &mode->speed_max, &mode->brightness_min, &mode->brightness_max,
                         &mode->colors_min, &mode->colors_max, &mode->speed, &mode->brightness, &mode->direction,
                         &mode->color_mode};
    for (guint i = 0; i < G_N_ELEMENTS (fields); i++)
        *fields[i] = u32 (r);
    mode->colors = g_array_new (FALSE, FALSE, sizeof (guint32));
    guint count = u16 (r);
    for (guint i = 0; i < count && !r->short_read; i++) {
        guint32 color = u32 (r);
        g_array_append_val (mode->colors, color);
    }
    return mode;
}

static Device *
parse_controller (guint index, GBytes *bytes, GError **error)
{
    Reader r = {0};
    r.data = g_bytes_get_data (bytes, &r.size);
    u32 (&r);   /* size */
    Device *device = g_new0 (Device, 1);
    device->index = index;
    gint32 type = i32 (&r);
    device->type = type >= 0 && type < (gint32) G_N_ELEMENTS (DEVICE_TYPES) ? DEVICE_TYPES[type] : "unknown";
    device->name = string (&r);
    device->vendor = string (&r);
    device->description = string (&r);
    device->version = string (&r);
    device->serial = string (&r);
    device->location = string (&r);
    guint modes = u16 (&r);
    device->active_mode = i32 (&r);
    device->modes = g_ptr_array_new_with_free_func (mode_free);
    for (guint i = 0; i < modes && !r.short_read; i++)
        g_ptr_array_add (device->modes, parse_mode (&r, i));
    guint zones = u16 (&r);
    for (guint i = 0; i < zones && !r.short_read; i++) {
        g_free (string (&r));
        i32 (&r);   /* type */
        u32 (&r);   /* leds_min */
        u32 (&r);   /* leds_max */
        u32 (&r);   /* leds */
        skip (&r, u16 (&r));   /* matrix map */
        guint segments = u16 (&r);
        for (guint s = 0; s < segments && !r.short_read; s++) {
            g_free (string (&r));
            i32 (&r);
            u32 (&r);
            u32 (&r);
        }
    }
    device->leds = u16 (&r);
    for (guint i = 0; i < device->leds && !r.short_read; i++) {
        g_free (string (&r));
        u32 (&r);
    }
    device->colors = g_array_new (FALSE, FALSE, sizeof (guint32));
    guint colors = u16 (&r);
    for (guint i = 0; i < colors && !r.short_read; i++) {
        guint32 color = u32 (&r);
        g_array_append_val (device->colors, color);
    }
    if (r.short_read) {
        device_free (device);
        g_set_error_literal (error, RGB_ERROR, 0, "unpack_from requires a buffer of more bytes");
        return NULL;
    }
    return device;
}

static GPtrArray *
controllers (GError **error)
{
    if (!send_packet (0, PKT_CONTROLLER_COUNT, NULL, 0, error))
        return NULL;
    g_autoptr (GBytes) answer = receive (PKT_CONTROLLER_COUNT, error);
    if (!answer)
        return NULL;
    Reader r = {0};
    r.data = g_bytes_get_data (answer, &r.size);
    guint32 count = u32 (&r);
    GPtrArray *devices = g_ptr_array_new_with_free_func (device_free);
    for (guint32 index = 0; index < count; index++) {
        guint32 version = GUINT32_TO_LE (PROTOCOL);
        if (!send_packet (index, PKT_CONTROLLER_DATA, &version, 4, error)) {
            g_ptr_array_unref (devices);
            return NULL;
        }
        g_autoptr (GBytes) data = receive (PKT_CONTROLLER_DATA, error);
        Device *device = data ? parse_controller (index, data, error) : NULL;
        if (!device) {
            g_ptr_array_unref (devices);
            client_close ();
            return NULL;
        }
        g_ptr_array_add (devices, device);
    }
    return devices;
}

static void
put_u16 (GByteArray *out, guint16 value)
{
    guint16 le = GUINT16_TO_LE (value);
    g_byte_array_append (out, (const guint8 *) &le, 2);
}

static void
put_u32 (GByteArray *out, guint32 value)
{
    guint32 le = GUINT32_TO_LE (value);
    g_byte_array_append (out, (const guint8 *) &le, 4);
}

static void
put_string (GByteArray *out, const gchar *text)
{
    gsize length = strlen (text) + 1;
    put_u16 (out, (guint16) length);
    g_byte_array_append (out, (const guint8 *) text, length);
}

static gboolean
update_mode (guint device, gint mode_index, const Mode *mode, GError **error)
{
    g_autoptr (GByteArray) body = g_byte_array_new ();
    put_u32 (body, (guint32) mode_index);
    put_string (body, mode->name);
    put_u32 (body, (guint32) mode->value);
    put_u32 (body, mode->flags);
    guint32 fields[] = {mode->speed_min, mode->speed_max, mode->brightness_min, mode->brightness_max,
                        mode->colors_min, mode->colors_max, mode->speed, mode->brightness, mode->direction,
                        mode->color_mode};
    for (guint i = 0; i < G_N_ELEMENTS (fields); i++)
        put_u32 (body, fields[i]);
    put_u16 (body, (guint16) mode->colors->len);
    for (guint i = 0; i < mode->colors->len; i++)
        put_u32 (body, g_array_index (mode->colors, guint32, i));
    g_autoptr (GByteArray) payload = g_byte_array_new ();
    put_u32 (payload, body->len + 4);
    g_byte_array_append (payload, body->data, body->len);
    return send_packet (device, PKT_UPDATE_MODE, payload->data, payload->len, error);
}

static gboolean
update_leds (guint device, guint32 color, guint count, GError **error)
{
    g_autoptr (GByteArray) body = g_byte_array_new ();
    put_u16 (body, (guint16) count);
    for (guint i = 0; i < count; i++)
        put_u32 (body, color);
    g_autoptr (GByteArray) payload = g_byte_array_new ();
    put_u32 (payload, body->len + 4);
    g_byte_array_append (payload, body->data, body->len);
    return send_packet (device, PKT_UPDATE_LEDS, payload->data, payload->len, error);
}

static GPtrArray *
profiles (GError **error)
{
    if (!send_packet (0, PKT_PROFILE_LIST, NULL, 0, error))
        return NULL;
    g_autoptr (GBytes) answer = receive (PKT_PROFILE_LIST, error);
    if (!answer)
        return NULL;
    Reader r = {0};
    r.data = g_bytes_get_data (answer, &r.size);
    u32 (&r);   /* size */
    GPtrArray *names = g_ptr_array_new_with_free_func (g_free);
    guint count = u16 (&r);
    for (guint i = 0; i < count && !r.short_read; i++)
        g_ptr_array_add (names, string (&r));
    return names;
}

static gboolean
load_profile_packet (const gchar *name, GError **error)
{
    return send_packet (0, PKT_LOAD_PROFILE, name, strlen (name) + 1, error);
}

/* ---------- colors, modes, effects ---------- */

static gboolean
color_from_hex (const gchar *text, guint32 *value)
{
    while (*text == '#')
        text++;
    if (strlen (text) < 6)
        return FALSE;
    gint channels[3];
    for (gint i = 0; i < 3; i++) {
        gint high = g_ascii_xdigit_value (text[2 * i]), low = g_ascii_xdigit_value (text[2 * i + 1]);
        if (high < 0 || low < 0)
            return FALSE;
        channels[i] = high * 16 + low;
    }
    *value = channels[0] | channels[1] << 8 | channels[2] << 16;
    return TRUE;
}

static gchar *
color_to_hex (guint32 value)
{
    return g_strdup_printf ("#%02x%02x%02x", value & 0xff, (value >> 8) & 0xff, (value >> 16) & 0xff);
}

/* Python's int(value) of a JSON number, clamped */
static gint64
clamp_value (gdouble value, gint64 lower, gint64 upper)
{
    gint64 low = MIN (lower, upper), high = MAX (lower, upper);
    return MAX (low, MIN (high, (gint64) value));
}

/* USB devices get a different /dev/hidraw node after a reboot, their serial number stays */
static gchar *
device_key (Device *device)
{
    const gchar *location = g_str_has_prefix (device->location, "HID") ? device->serial : device->location;
    return g_strdup_printf ("%s|%s", device->name, location);
}

/* a mode by its lower-case name; the last of the same name, as a Python dict built from them keeps */
static Mode *
mode_named (Device *device, const gchar *name)
{
    Mode *found = NULL;
    for (guint i = 0; i < device->modes->len; i++) {
        Mode *mode = device->modes->pdata[i];
        g_autofree gchar *lower = g_utf8_strdown (mode->name, -1);
        if (g_str_equal (lower, name))
            found = mode;
    }
    return found;
}

/* the mode to use for "one color" on a device: Static, else Direct, else any mode with colors; -1: none */
static gint
color_mode_index (Device *device, gboolean prefer_off)
{
    Mode *mode;
    if (prefer_off && (mode = mode_named (device, "off")))
        return mode->index;
    if ((mode = mode_named (device, "static")) && mode->flags & FLAG_HAS_MODE_SPECIFIC_COLOR)
        return mode->index;
    if ((mode = mode_named (device, "direct")) && mode->flags & FLAG_HAS_PER_LED_COLOR)
        return mode->index;
    const guint32 flags[] = {FLAG_HAS_PER_LED_COLOR, FLAG_HAS_MODE_SPECIFIC_COLOR};
    for (guint f = 0; f < 2; f++)
        for (guint i = 0; i < device->modes->len; i++)
            if (((Mode *) device->modes->pdata[i])->flags & flags[f])
                return ((Mode *) device->modes->pdata[i])->index;
    return -1;
}

static gint
effect_mode_index (Device *device, const gchar *effect)
{
    if (g_str_equal (effect, "static"))
        return color_mode_index (device, FALSE);
    for (guint e = 0; e < G_N_ELEMENTS (EFFECTS); e++) {
        if (!g_str_equal (EFFECTS[e].effect, effect))
            continue;
        for (guint n = 0; EFFECTS[e].names[n]; n++) {
            Mode *mode = mode_named (device, EFFECTS[e].names[n]);
            if (mode)
                return mode->index;
        }
    }
    return -1;
}

/* which of the shared effects a device's mode is, if any */
static const gchar *
mode_effect (Mode *mode)
{
    g_autofree gchar *name = g_utf8_strdown (mode->name, -1);
    for (guint e = 0; e < G_N_ELEMENTS (EFFECTS); e++)
        for (guint n = 0; EFFECTS[e].names[n]; n++)
            if (g_str_equal (EFFECTS[e].names[n], name))
                return EFFECTS[e].effect;
    return NULL;
}

/* the color the panel shows for a device: the mode's color, else the first LED's */
static gchar *
displayed_color (Device *device)
{
    Mode *mode = mode_at (device, device->active_mode);
    if (!mode)
        return NULL;
    if (mode->color_mode == COLORS_MODE_SPECIFIC && mode->colors->len)
        return color_to_hex (g_array_index (mode->colors, guint32, 0));
    if (mode->color_mode == COLORS_PER_LED && device->colors->len)
        return color_to_hex (g_array_index (device->colors, guint32, 0));
    return NULL;
}

/* ---------- JSON as Python's dicts are used here ---------- */

static JsonNode *
member (JsonObject *object, const gchar *name)
{
    return object ? json_object_get_member (object, name) : NULL;
}

/* Python truthiness of a member */
static gboolean
truthy (JsonObject *object, const gchar *name)
{
    JsonNode *node = member (object, name);
    if (!node || JSON_NODE_HOLDS_NULL (node))
        return FALSE;
    if (JSON_NODE_HOLDS_OBJECT (node))
        return json_object_get_size (json_node_get_object (node)) > 0;
    if (JSON_NODE_HOLDS_ARRAY (node))
        return json_array_get_length (json_node_get_array (node)) > 0;
    GType type = json_node_get_value_type (node);
    if (type == G_TYPE_BOOLEAN)
        return json_node_get_boolean (node);
    if (type == G_TYPE_INT64)
        return json_node_get_int (node) != 0;
    if (type == G_TYPE_DOUBLE)
        return json_node_get_double (node) != 0;
    if (type == G_TYPE_STRING)
        return *json_node_get_string (node) != '\0';
    return FALSE;
}

/* a member that isn't there or null counts as None */
static gboolean
present (JsonObject *object, const gchar *name)
{
    JsonNode *node = member (object, name);
    return node && !JSON_NODE_HOLDS_NULL (node);
}

static gboolean
number (JsonObject *object, const gchar *name, gdouble *value, GError **error)
{
    JsonNode *node = member (object, name);
    if (node && JSON_NODE_HOLDS_VALUE (node)) {
        GType type = json_node_get_value_type (node);
        if (type == G_TYPE_INT64 || type == G_TYPE_BOOLEAN) {
            *value = type == G_TYPE_BOOLEAN ? json_node_get_boolean (node) : json_node_get_int (node);
            return TRUE;
        }
        if (type == G_TYPE_DOUBLE) {
            *value = json_node_get_double (node);
            return TRUE;
        }
        if (type == G_TYPE_STRING) {
            gchar *end;
            const gchar *text = json_node_get_string (node);
            gint64 parsed = g_ascii_strtoll (text, &end, 10);
            if (*text && !*end) {
                *value = parsed;
                return TRUE;
            }
        }
    }
    g_set_error (error, RGB_ERROR, 0, "%s: not a number", name);
    return FALSE;
}

static const gchar *
text_of (JsonObject *object, const gchar *name)
{
    JsonNode *node = member (object, name);
    return node && JSON_NODE_HOLDS_VALUE (node) && json_node_get_value_type (node) == G_TYPE_STRING
               ? json_node_get_string (node)
               : NULL;
}

/* ---------- the service ---------- */

static gchar *state_file;
static JsonObject *state;              /* devices, profile, off, effect, all */
static GPtrArray *devices;             /* Device */
static gchar *error_text;              /* the last error, NULL when none */
static GHashTable *known_keys;         /* NULL until the first look */
static GDBusConnection *bus;
static GMainLoop *loop;
static guint watch_source, refresh_source, reconnect_source;

static void
set_error_text (const gchar *text)
{
    g_free (error_text);
    error_text = g_strdup (text);
}

static void
load_state (void)
{
    g_autoptr (JsonParser) parser = json_parser_new ();
    if (json_parser_load_from_file (parser, state_file, NULL) && JSON_NODE_HOLDS_OBJECT (json_parser_get_root (parser)))
        state = json_object_ref (json_node_get_object (json_parser_get_root (parser)));
    else
        state = json_object_new ();
    if (!json_object_has_member (state, "devices"))
        json_object_set_object_member (state, "devices", json_object_new ());
    if (!json_object_has_member (state, "profile"))
        json_object_set_null_member (state, "profile");
    if (!json_object_has_member (state, "off"))
        json_object_set_boolean_member (state, "off", FALSE);
    if (!json_object_has_member (state, "effect"))
        json_object_set_null_member (state, "effect");
    if (!json_object_has_member (state, "all"))
        json_object_set_null_member (state, "all");
}

static void
save_state (void)
{
    g_autofree gchar *folder = g_path_get_dirname (state_file);
    g_mkdir_with_parents (folder, 0700);
    g_autoptr (JsonGenerator) generator = json_generator_new ();
    g_autoptr (JsonNode) root = json_node_new (JSON_NODE_OBJECT);
    json_node_set_object (root, state);
    json_generator_set_root (generator, root);
    json_generator_set_pretty (generator, TRUE);
    json_generator_set_indent (generator, 2);
    g_autofree gchar *text = json_generator_to_data (generator, NULL);
    g_file_set_contents (state_file, text, -1, NULL);   /* written to a temporary file and renamed */
}

static JsonObject *
state_devices (void)
{
    JsonNode *node = member (state, "devices");
    if (!node || !JSON_NODE_HOLDS_OBJECT (node)) {
        json_object_set_object_member (state, "devices", json_object_new ());
        node = member (state, "devices");
    }
    return json_node_get_object (node);
}

static void
on_connected (void);

static gboolean
ensure_connected (void)
{
    if (client.fd >= 0)
        return TRUE;
    g_autoptr (GError) error = NULL;
    GPtrArray *found = NULL;
    if (client_connect (&error))
        found = controllers (&error);
    if (!found) {
        set_error_text (error ? error->message : "the RGB server is not running");
        g_clear_pointer (&devices, g_ptr_array_unref);
        devices = g_ptr_array_new_with_free_func (device_free);
        return FALSE;
    }
    g_clear_pointer (&devices, g_ptr_array_unref);
    devices = found;
    set_error_text (NULL);
    on_connected ();
    return TRUE;
}

/* settings for one device: mode (an index, -1 for the active one), color, brightness, speed */
typedef struct {
    gint64 mode;
    gchar *color;
    gboolean has_brightness, has_speed;
    gdouble brightness, speed;
} Applied;

static void
applied_clear (Applied *applied)
{
    g_free (applied->color);
}

static gboolean
apply (Device *device, const Applied *settings, GError **error)
{
    gint64 index = settings->mode >= 0 ? settings->mode : device->active_mode;
    Mode *original = mode_at (device, index);
    if (!original) {
        g_set_error (error, RGB_ERROR, 0, "%s: invalid mode", device->name);
        return FALSE;
    }
    g_autoptr (GPtrArray) holder = g_ptr_array_new_with_free_func (mode_free);
    Mode *mode = mode_copy (original);
    g_ptr_array_add (holder, mode);
    if (settings->has_brightness && mode->flags & FLAG_HAS_BRIGHTNESS)
        mode->brightness = clamp_value (settings->brightness, mode->brightness_min, mode->brightness_max);
    if (settings->has_speed && mode->flags & FLAG_HAS_SPEED)
        mode->speed = clamp_value (settings->speed, mode->speed_min, mode->speed_max);
    guint32 value = 0;
    gboolean color = settings->color && *settings->color;
    if (color) {
        if (!color_from_hex (settings->color, &value)) {
            g_set_error (error, RGB_ERROR, 0, "invalid literal for int() with base 16: '%s'", settings->color);
            return FALSE;
        }
        if (mode->flags & FLAG_HAS_MODE_SPECIFIC_COLOR) {
            guint count = MAX (MAX (mode->colors->len, mode->colors_min), 1);
            if (mode->colors_max)
                count = MIN (count, mode->colors_max);
            mode->color_mode = COLORS_MODE_SPECIFIC;
            g_array_set_size (mode->colors, 0);
            for (guint i = 0; i < count; i++)
                g_array_append_val (mode->colors, value);
        } else if (mode->flags & FLAG_HAS_PER_LED_COLOR) {
            mode->color_mode = COLORS_PER_LED;
        }
    }
    if (!update_mode (device->index, (gint) index, mode, error))
        return FALSE;
    if (color && mode->color_mode == COLORS_PER_LED && device->leds)
        return update_leds (device->index, value, device->leds, error);
    return TRUE;
}

/* what was applied to a device kept for it: its mode's name, the color, brightness and speed given */
static void
remember (Device *device, const Applied *settings, JsonObject *given)
{
    gint64 index = settings->mode >= 0 ? settings->mode : device->active_mode;
    Mode *mode = mode_at (device, index);
    if (!mode)
        return;
    g_autofree gchar *key = device_key (device);
    JsonObject *all = state_devices ();
    JsonNode *node = member (all, key);
    if (!node || !JSON_NODE_HOLDS_OBJECT (node)) {
        json_object_set_object_member (all, key, json_object_new ());
        node = member (all, key);
    }
    JsonObject *stored = json_node_get_object (node);
    json_object_set_string_member (stored, "mode", mode->name);
    const gchar *keys[] = {"color", "brightness", "speed"};
    for (guint i = 0; i < 3; i++)
        if (present (given, keys[i]))
            json_object_set_member (stored, keys[i], json_node_copy (member (given, keys[i])));
    json_object_set_null_member (state, "profile");
}

/* an Applied from JSON settings; with_mode: "mode" is an index or null (kept settings have its name instead) */
static gboolean
applied_from (JsonObject *settings, gboolean with_mode, Applied *out, GError **error)
{
    *out = (Applied) {-1, NULL, FALSE, FALSE, 0, 0};
    if (with_mode && present (settings, "mode")) {
        JsonNode *node = member (settings, "mode");
        GType type = JSON_NODE_HOLDS_VALUE (node) ? json_node_get_value_type (node) : G_TYPE_INVALID;
        if (type != G_TYPE_INT64 && type != G_TYPE_BOOLEAN) {
            g_set_error_literal (error, RGB_ERROR, 0, "mode: not an index");
            return FALSE;
        }
        out->mode = type == G_TYPE_BOOLEAN ? json_node_get_boolean (node) : json_node_get_int (node);
        if (out->mode < 0)
            out->mode = G_MAXINT;   /* out of range, as a negative index is */
    }
    if (truthy (settings, "color")) {
        if (!text_of (settings, "color")) {
            g_set_error_literal (error, RGB_ERROR, 0, "color: not text");
            return FALSE;
        }
        out->color = g_strdup (text_of (settings, "color"));
    }
    if (present (settings, "brightness")) {
        if (!number (settings, "brightness", &out->brightness, error))
            return FALSE;
        out->has_brightness = TRUE;
    }
    if (present (settings, "speed")) {
        if (!number (settings, "speed", &out->speed, error))
            return FALSE;
        out->has_speed = TRUE;
    }
    return TRUE;
}

static gboolean
switch_off (GPtrArray *which, GError **error)
{
    for (guint i = 0; i < which->len; i++) {
        Device *device = which->pdata[i];
        gint index = color_mode_index (device, TRUE);
        if (index < 0)
            continue;
        Applied applied = {index, NULL, FALSE, FALSE, 0, 0};
        g_autofree gchar *name = g_utf8_strdown (mode_at (device, index)->name, -1);
        if (!g_str_equal (name, "off"))
            applied.color = g_strdup ("#000000");
        gboolean ok = apply (device, &applied, error);
        applied_clear (&applied);
        if (!ok)
            return FALSE;
    }
    return TRUE;
}

static gboolean
apply_all_settings (Device *device, JsonObject *settings, gboolean was_off, GError **error);

static gboolean
restore_device (Device *device, GError **error)
{
    if (truthy (state, "off")) {
        g_autoptr (GPtrArray) one = g_ptr_array_new ();
        g_ptr_array_add (one, device);
        return switch_off (one, error);
    }
    g_autofree gchar *key = device_key (device);
    JsonNode *saved = member (state_devices (), key);
    JsonObject *settings = saved && JSON_NODE_HOLDS_OBJECT (saved) ? json_node_get_object (saved) : NULL;
    if (settings && json_object_get_size (settings)) {
        Applied applied;
        if (!applied_from (settings, FALSE, &applied, error))
            return FALSE;
        /* the mode is kept by its name */
        applied.mode = -1;
        const gchar *name = text_of (settings, "mode");
        for (guint i = 0; name && i < device->modes->len; i++)
            if (g_str_equal (((Mode *) device->modes->pdata[i])->name, name)) {
                applied.mode = i;
                break;
            }
        gboolean ok = apply (device, &applied, error);
        applied_clear (&applied);
        return ok;
    }
    JsonNode *all = member (state, "all");
    if (all && JSON_NODE_HOLDS_OBJECT (all) && json_object_get_size (json_node_get_object (all)) &&
        !truthy (state, "profile"))
        /* a device not seen before gets what was last chosen for all devices */
        return apply_all_settings (device, json_node_get_object (all), FALSE, error);
    return TRUE;
}

static void
emit_devices_changed (void)
{
    if (bus)
        g_dbus_connection_emit_signal (bus, NULL, OBJECT_PATH, INTERFACE, "DevicesChanged", NULL, NULL);
}

/* devices that turned up since the last look get the saved settings */
static void
check_devices (void)
{
    GHashTable *keys = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, NULL);
    for (guint i = 0; i < devices->len; i++)
        g_hash_table_add (keys, device_key (devices->pdata[i]));
    GHashTable *known = known_keys;
    known_keys = keys;
    if (!known)
        return;
    gboolean same = g_hash_table_size (known) == g_hash_table_size (keys);
    GHashTableIter iter;
    gpointer key;
    g_hash_table_iter_init (&iter, keys);
    while (same && g_hash_table_iter_next (&iter, &key, NULL))
        same = g_hash_table_contains (known, key);
    if (same) {
        g_hash_table_unref (known);
        return;
    }
    g_autoptr (GPtrArray) added = g_ptr_array_new ();
    for (guint i = 0; i < devices->len; i++) {
        g_autofree gchar *device = device_key (devices->pdata[i]);
        if (!g_hash_table_contains (known, device))
            g_ptr_array_add (added, devices->pdata[i]);
    }
    g_hash_table_unref (known);
    if (added->len && client.fd >= 0) {
        g_autoptr (GError) error = NULL;
        gboolean ok = TRUE;
        for (guint i = 0; i < added->len && ok; i++)
            ok = restore_device (added->pdata[i], &error);
        if (ok) {
            save_state ();
            GPtrArray *found = controllers (&error);
            if (found) {
                g_ptr_array_unref (devices);
                devices = found;
            } else {
                ok = FALSE;
            }
        }
        if (!ok)
            set_error_text (error->message);
    }
    emit_devices_changed ();
}

static void
refresh (void)
{
    if (ensure_connected ()) {
        g_autoptr (GError) error = NULL;
        GPtrArray *found = controllers (&error);
        g_ptr_array_unref (devices);
        if (found) {
            devices = found;
        } else {
            set_error_text (error->message);
            devices = g_ptr_array_new_with_free_func (device_free);
        }
    }
    check_devices ();
}

/* the saved settings (or the saved OpenRGB profile) applied once OpenRGB is reachable; FALSE without an error: not
 * reachable (yet) */
static gboolean
restore (GError **error)
{
    if (!ensure_connected ())
        return FALSE;
    gboolean ok = TRUE;
    if (truthy (state, "off")) {
        ok = switch_off (devices, error);
    } else if (json_object_get_size (state_devices ())) {
        for (guint i = 0; i < devices->len && ok; i++) {
            g_autofree gchar *key = device_key (devices->pdata[i]);
            if (json_object_has_member (state_devices (), key))
                ok = restore_device (devices->pdata[i], error);
        }
    } else if (text_of (state, "profile") && truthy (state, "profile")) {
        ok = load_profile_packet (text_of (state, "profile"), error);
    }
    if (!ok)
        return FALSE;
    refresh ();
    return TRUE;
}

static gboolean
not_running (GError **error)
{
    if (ensure_connected ())
        return FALSE;
    g_set_error_literal (error, RGB_ERROR, 0, error_text ? error_text : "the RGB server is not running");
    return TRUE;
}

static gboolean
set_device (guint index, JsonObject *settings, GError **error)
{
    if (not_running (error))
        return FALSE;
    Device *device = NULL;
    for (guint i = 0; i < devices->len && !device; i++)
        if (((Device *) devices->pdata[i])->index == index)
            device = devices->pdata[i];
    if (!device) {
        g_set_error_literal (error, RGB_ERROR, 0, "unknown device");
        return FALSE;
    }
    Applied applied;
    if (!applied_from (settings, TRUE, &applied, error))
        return FALSE;
    if (applied.color && applied.mode < 0) {
        Mode *mode = device->modes->len ? mode_at (device, device->active_mode) : NULL;
        if (!mode || !(mode->flags & FLAG_HAS_COLOR)) {
            gint chosen = color_mode_index (device, FALSE);
            applied.mode = chosen;   /* -1 (None): the active mode */
            json_object_set_int_member (settings, "mode", chosen);
            if (chosen < 0)
                json_object_set_null_member (settings, "mode");
        }
    }
    gboolean ok = apply (device, &applied, error);
    if (ok) {
        remember (device, &applied, settings);
        json_object_set_boolean_member (state, "off", FALSE);
        json_object_set_null_member (state, "effect");
        save_state ();
        refresh ();
    }
    applied_clear (&applied);
    return ok;
}

static gboolean
apply_all_settings (Device *device, JsonObject *settings, gboolean was_off, GError **error)
{
    g_autofree gchar *key = device_key (device);
    JsonNode *saved = member (state_devices (), key);
    JsonObject *stored = saved && JSON_NODE_HOLDS_OBJECT (saved) ? json_node_get_object (saved) : NULL;
    const gchar *effect = truthy (settings, "effect") ? text_of (settings, "effect") : NULL;
    gint64 index;
    if (truthy (settings, "effect")) {
        index = effect ? effect_mode_index (device, effect) : -1;
    } else if (truthy (settings, "color")) {
        Mode *current = device->modes->len ? mode_at (device, device->active_mode) : NULL;
        gboolean keep = current && (current->flags & FLAG_HAS_COLOR) && !was_off;
        index = keep ? device->active_mode : color_mode_index (device, FALSE);
    } else {
        index = device->active_mode;
    }
    Mode *mode = index >= 0 ? mode_at (device, index) : NULL;
    if (!mode)
        return TRUE;
    g_autoptr (JsonObject) given = json_object_new ();
    Applied applied = {index, NULL, FALSE, FALSE, 0, 0};
    const gchar *color = truthy (settings, "color") ? text_of (settings, "color")
                         : truthy (stored, "color") ? text_of (stored, "color")
                                                    : NULL;
    if (color && *color && mode->flags & FLAG_HAS_COLOR) {
        applied.color = g_strdup (color);
        json_object_set_string_member (given, "color", color);
    }
    if (present (settings, "brightness") && mode->flags & FLAG_HAS_BRIGHTNESS) {
        gdouble brightness;
        if (!number (settings, "brightness", &brightness, error)) {
            applied_clear (&applied);
            return FALSE;
        }
        gdouble low = mode->brightness_min, high = mode->brightness_max;
        applied.brightness = rint (low + (high - low) * clamp_value (brightness, 0, 100) / 100);
        applied.has_brightness = TRUE;
        json_object_set_int_member (given, "brightness", (gint64) applied.brightness);
    }
    gboolean ok = apply (device, &applied, error);
    if (ok)
        remember (device, &applied, given);
    applied_clear (&applied);
    return ok;
}

/* settings for every device: off, on (back to before), a color, an effect and/or a brightness (0-100) */
static gboolean
set_all (JsonObject *settings, GError **error)
{
    if (not_running (error))
        return FALSE;
    if (truthy (settings, "off")) {
        /* the settings stay, so switching on brings them back */
        if (!switch_off (devices, error))
            return FALSE;
        json_object_set_boolean_member (state, "off", TRUE);
        save_state ();
        refresh ();
        return TRUE;
    }
    gboolean was_off = truthy (state, "off");
    json_object_set_boolean_member (state, "off", FALSE);
    g_autoptr (JsonObject) instead = NULL;
    if (truthy (settings, "on") && was_off) {
        save_state ();
        refresh ();
        if (json_object_get_size (state_devices ()) || truthy (state, "profile")) {
            GError *failed = NULL;
            restore (&failed);
            if (failed) {
                g_propagate_error (error, failed);
                return FALSE;
            }
            return TRUE;
        }
        instead = json_object_new ();
        json_object_set_string_member (instead, "effect", "static");
        json_object_set_string_member (instead, "color", "#ffffff");
        settings = instead;
    }
    if (truthy (settings, "effect"))
        json_object_set_member (state, "effect", json_node_copy (member (settings, "effect")));
    JsonObject *remembered = json_object_new ();
    JsonNode *all = member (state, "all");
    if (all && JSON_NODE_HOLDS_OBJECT (all)) {
        g_autoptr (GList) keys = json_object_get_members (json_node_get_object (all));
        for (GList *k = keys; k; k = k->next)
            json_object_set_member (remembered, k->data,
                                    json_node_copy (json_object_get_member (json_node_get_object (all), k->data)));
    }
    const gchar *keys[] = {"effect", "color", "brightness"};
    for (guint i = 0; i < 3; i++)
        if (present (settings, keys[i]))
            json_object_set_member (remembered, keys[i], json_node_copy (member (settings, keys[i])));
    json_object_set_object_member (state, "all", remembered);
    for (guint i = 0; i < devices->len; i++)
        if (!apply_all_settings (devices->pdata[i], settings, was_off, error))
            return FALSE;
    save_state ();
    refresh ();
    return TRUE;
}

static gboolean
load_profile (const gchar *name, GError **error)
{
    if (not_running (error))
        return FALSE;
    if (!load_profile_packet (name, error))
        return FALSE;
    json_object_unref (state);
    state = json_object_new ();
    json_object_set_object_member (state, "devices", json_object_new ());
    json_object_set_string_member (state, "profile", name);
    json_object_set_boolean_member (state, "off", FALSE);
    json_object_set_null_member (state, "effect");
    json_object_set_null_member (state, "all");
    save_state ();
    refresh ();
    return TRUE;
}

static JsonNode *
get_state (void)
{
    refresh ();
    g_autoptr (GPtrArray) names = NULL;
    if (client.fd >= 0)
        names = profiles (NULL);
    g_autoptr (JsonBuilder) b = json_builder_new ();
    json_builder_begin_object (b);
    json_builder_set_member_name (b, "connected");
    json_builder_add_boolean_value (b, client.fd >= 0);
    json_builder_set_member_name (b, "error");
    if (error_text)
        json_builder_add_string_value (b, error_text);
    else
        json_builder_add_null_value (b);
    json_builder_set_member_name (b, "devices");
    json_builder_begin_array (b);
    for (guint i = 0; i < devices->len; i++) {
        Device *device = devices->pdata[i];
        Mode *active = mode_at (device, device->active_mode);
        json_builder_begin_object (b);
        json_builder_set_member_name (b, "index");
        json_builder_add_int_value (b, device->index);
        json_builder_set_member_name (b, "name");
        json_builder_add_string_value (b, device->name);
        json_builder_set_member_name (b, "vendor");
        json_builder_add_string_value (b, device->vendor);
        json_builder_set_member_name (b, "type");
        json_builder_add_string_value (b, device->type);
        json_builder_set_member_name (b, "active_mode");
        json_builder_add_int_value (b, device->active_mode);
        json_builder_set_member_name (b, "modes");
        json_builder_begin_array (b);
        for (guint m = 0; m < device->modes->len; m++) {
            Mode *mode = device->modes->pdata[m];
            json_builder_begin_object (b);
            json_builder_set_member_name (b, "index");
            json_builder_add_int_value (b, mode->index);
            json_builder_set_member_name (b, "name");
            json_builder_add_string_value (b, mode->name);
            const struct {
                const gchar *name;
                guint32 value;
            } fields[] = {{"flags", mode->flags}, {"color_mode", mode->color_mode}, {"colors_min", mode->colors_min},
                          {"colors_max", mode->colors_max}, {"speed_min", mode->speed_min},
                          {"speed_max", mode->speed_max}, {"brightness_min", mode->brightness_min},
                          {"brightness_max", mode->brightness_max}, {"speed", mode->speed},
                          {"brightness", mode->brightness}};
            for (guint f = 0; f < G_N_ELEMENTS (fields); f++) {
                json_builder_set_member_name (b, fields[f].name);
                json_builder_add_int_value (b, fields[f].value);
            }
            json_builder_end_object (b);
        }
        json_builder_end_array (b);
        json_builder_set_member_name (b, "color");
        g_autofree gchar *color = displayed_color (device);
        if (color)
            json_builder_add_string_value (b, color);
        else
            json_builder_add_null_value (b);
        json_builder_set_member_name (b, "effect");
        const gchar *effect = active ? mode_effect (active) : NULL;
        if (effect)
            json_builder_add_string_value (b, effect);
        else
            json_builder_add_null_value (b);
        json_builder_set_member_name (b, "brightness");
        if (active && active->flags & FLAG_HAS_BRIGHTNESS && active->brightness_max != active->brightness_min)
            json_builder_add_int_value (
                b, (gint64) rint (((gdouble) active->brightness - active->brightness_min) * 100 /
                                  ((gdouble) active->brightness_max - active->brightness_min)));
        else
            json_builder_add_null_value (b);
        json_builder_end_object (b);
    }
    json_builder_end_array (b);
    json_builder_set_member_name (b, "profiles");
    json_builder_begin_array (b);
    for (guint i = 0; names && i < names->len; i++)
        json_builder_add_string_value (b, names->pdata[i]);
    json_builder_end_array (b);
    const gchar *keys[] = {"profile", "off", "effect"};
    for (guint i = 0; i < 3; i++) {
        json_builder_set_member_name (b, keys[i]);
        JsonNode *node = member (state, keys[i]);
        json_builder_add_value (b, node ? json_node_copy (node) : json_node_new (JSON_NODE_NULL));
    }
    json_builder_end_object (b);
    return json_builder_get_root (b);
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

/* ---------- following the server: a changed device list, the end of the connection ---------- */

static gboolean
list_updated (gpointer unused)
{
    refresh_source = 0;
    refresh ();
    return G_SOURCE_REMOVE;
}

static gboolean
on_socket (gint fd, GIOCondition condition, gpointer unused)
{
    g_autoptr (GError) error = NULL;
    gboolean updated = FALSE;
    if (!(condition & (G_IO_HUP | G_IO_ERR | G_IO_NVAL)))
        updated = read_notifications (&error);
    if (condition & (G_IO_HUP | G_IO_ERR | G_IO_NVAL) || error || client.fd < 0) {
        watch_source = 0;
        client_close ();
        return G_SOURCE_REMOVE;
    }
    /* devices are often added one after another; look once they are all there */
    if (updated && !refresh_source)
        refresh_source = g_timeout_add (1000, list_updated, NULL);
    return G_SOURCE_CONTINUE;
}

static void
on_connected (void)
{
    if (!loop)
        return;   /* --dump */
    if (watch_source)
        g_source_remove (watch_source);
    watch_source = g_unix_fd_add (client.fd, G_IO_IN | G_IO_HUP | G_IO_ERR | G_IO_NVAL, on_socket, NULL);
}

/* settings that could not be applied are not tried again and again; the next reconnection tries once more */
static gboolean
restore_failed (GError *error)
{
    if (!error)
        return FALSE;
    g_printerr ("RGB settings not applied: %s\n", error->message);
    g_error_free (error);
    return TRUE;
}

static gboolean
reconnect (gpointer unused)
{
    GError *error = NULL;
    if (restore (&error) || restore_failed (error)) {
        reconnect_source = 0;
        return G_SOURCE_REMOVE;
    }
    return G_SOURCE_CONTINUE;
}

static void
on_closed (void)
{
    /* the watch must not outlive its socket */
    if (watch_source) {
        g_source_remove (watch_source);
        watch_source = 0;
    }
    if (loop && !reconnect_source)
        reconnect_source = g_timeout_add_seconds (3, reconnect, NULL);
}

static gboolean asked;                 /* GNOME Settings' RGB page used it: it stays for the session */

static void
on_method_call (GDBusConnection *connection, const gchar *sender, const gchar *path, const gchar *interface,
                const gchar *method, GVariant *parameters, GDBusMethodInvocation *invocation, gpointer unused)
{
    asked = TRUE;
    g_autoptr (GError) error = NULL;
    if (g_str_equal (method, "GetState")) {
        g_autoptr (JsonNode) node = get_state ();
        g_autofree gchar *text = to_text (node, FALSE);
        g_dbus_method_invocation_return_value (invocation, g_variant_new ("(s)", text));
        return;
    }
    gboolean ok;
    if (g_str_equal (method, "LoadProfile")) {
        const gchar *name;
        g_variant_get (parameters, "(&s)", &name);
        ok = load_profile (name, &error);
    } else {
        guint32 index = 0;
        const gchar *text;
        if (g_str_equal (method, "SetDevice"))
            g_variant_get (parameters, "(u&s)", &index, &text);
        else
            g_variant_get (parameters, "(&s)", &text);
        g_autoptr (JsonParser) parser = json_parser_new ();
        if (!json_parser_load_from_data (parser, text, -1, &error)) {
            ok = FALSE;
        } else if (!JSON_NODE_HOLDS_OBJECT (json_parser_get_root (parser))) {
            g_set_error_literal (&error, RGB_ERROR, 0, "settings must be an object");
            ok = FALSE;
        } else {
            JsonObject *settings = json_node_get_object (json_parser_get_root (parser));
            ok = g_str_equal (method, "SetDevice") ? set_device (index, settings, &error) : set_all (settings, &error);
        }
    }
    if (ok)
        g_dbus_method_invocation_return_value (invocation, NULL);
    else
        g_dbus_method_invocation_return_dbus_error (invocation, INTERFACE ".Error",
                                                    error ? error->message : "failed");
}

static const GDBusInterfaceVTable vtable = {on_method_call, NULL, NULL, {0}};

static void
on_bus_acquired (GDBusConnection *connection, const gchar *name, gpointer unused)
{
    bus = connection;
    g_autoptr (GDBusNodeInfo) node = g_dbus_node_info_new_for_xml (INTERFACE_XML, NULL);
    g_dbus_connection_register_object (connection, OBJECT_PATH, node->interfaces[0], &vtable, NULL, NULL, NULL);
}

static void
on_name_lost (GDBusConnection *connection, const gchar *name, gpointer unused)
{
    g_main_loop_quit (loop);
}

/* OpenRGB's server needs a few seconds to detect the devices after login */
static guint tries;

static gboolean
try_restore (gpointer unused)
{
    GError *error = NULL;
    tries++;
    if (restore (&error) || restore_failed (error) || tries >= 60)
        return G_SOURCE_REMOVE;
    return G_SOURCE_CONTINUE;
}

/* no RGB here (a computer without lit devices, a VM): the server's detection and this would wait all session */
static gboolean
nothing_to_do (gpointer unused)
{
    if (!asked && devices->len == 0 && !g_file_test (state_file, G_FILE_TEST_EXISTS)) {
        if (!g_getenv ("HOEEN_RGB_KEEP_SERVER")) {
            /* waited for: when this service ends, systemd ends what is left in its cgroup, systemctl too, before it
             * asked; --no-block: asked, not waited for the server to stop */
            const gchar *stop[] = {"systemctl", "--user", "--no-block", "stop", SERVER_UNIT, NULL};
            g_autoptr (GError) error = NULL;
            if (!g_spawn_sync (NULL, (gchar **) stop, NULL, G_SPAWN_SEARCH_PATH, NULL, NULL, NULL, NULL, NULL, &error))
                g_printerr ("could not stop %s: %s\n", SERVER_UNIT, error->message);
        }
        g_main_loop_quit (loop);
    }
    return G_SOURCE_REMOVE;
}

static gboolean
on_signal (gpointer unused)
{
    g_main_loop_quit (loop);
    return G_SOURCE_REMOVE;
}

static void
move_old_state (void)
{
    /* the folder of the earlier MacTahoe Hardware: moved over once */
    g_autofree gchar *old = g_build_filename (g_get_user_config_dir (), "mactahoe-rgb", NULL);
    g_autofree gchar *new = g_path_get_dirname (state_file);
    if (g_file_test (old, G_FILE_TEST_IS_DIR) && !g_file_test (new, G_FILE_TEST_EXISTS)) {
        g_mkdir_with_parents (g_get_user_config_dir (), 0700);
        if (g_rename (old, new) != 0)
            g_printerr ("could not move %s\n", old);
    }
}

int
main (int argc, char **argv)
{
    state_file = g_build_filename (g_get_user_config_dir (), "hoeen-rgb", "state.json", NULL);
    move_old_state ();
    gboolean dump = FALSE;
    for (int i = 1; i < argc; i++) {
        if (g_str_equal (argv[i], "--port") && i + 1 < argc)
            client.port = (guint16) atoi (argv[++i]);
        else if (g_str_equal (argv[i], "--dump"))
            dump = TRUE;
    }
    devices = g_ptr_array_new_with_free_func (device_free);
    load_state ();
    if (dump) {
        if (!ensure_connected ()) {
            g_printerr ("OpenRGB: %s\n", error_text);
            return 1;
        }
        g_autoptr (JsonNode) node = get_state ();
        g_autofree gchar *text = to_text (node, TRUE);
        g_print ("%s\n", text);
        return 0;
    }
    loop = g_main_loop_new (NULL, FALSE);
    client.on_close = on_closed;
    g_bus_own_name (G_BUS_TYPE_SESSION, BUS_NAME, G_BUS_NAME_OWNER_FLAGS_NONE, on_bus_acquired, NULL, on_name_lost,
                    NULL, NULL);
    GError *error = NULL;
    if (!restore (&error) && !restore_failed (error))
        g_timeout_add_seconds (2, try_restore, NULL);
    const gchar *nothing = g_getenv ("HOEEN_RGB_NOTHING_TO_DO");
    g_timeout_add_seconds (nothing ? (guint) atoi (nothing) : NOTHING_TO_DO_SEC, nothing_to_do, NULL);
    g_unix_signal_add (SIGTERM, on_signal, NULL);
    g_unix_signal_add (SIGINT, on_signal, NULL);
    g_main_loop_run (loop);
    return 0;
}
