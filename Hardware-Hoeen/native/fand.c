/* Hoeen fan service: drives the mainboard and graphics card fans by the curves set in GNOME Settings.
 *
 * Runs as root on the system bus. Fans set to "auto" stay with the BIOS (or the NVIDIA driver); every fan the service
 * took over is handed back when it stops. Safety rules: an unreadable sensor means 100 %, a CPU at 90 °C or a GPU at
 * 88 °C runs every controlled fan at 100 %, a fan slows down by at most 2 % a second. It stays only while it drives a
 * fan (a curve or a fixed speed set): else it ends two minutes after the last call, and GNOME Settings' fan page starts
 * it again (D-Bus; open, the page asks every second, so it stays while the page shows).
 *
 *   hoeen-fand                 the service (--session: on the session bus, --no-polkit: without asking polkit; tests)
 *   hoeen-fand --dump          what GetState says, once
 *   hoeen-fand --restore       every fan the service had taken handed back (after a crash: ExecStopPost)
 *   hoeen-fand --detect [--json]  the fan chip's driver searched and kept (hoeen-fan-detect, Python, runs once)
 * HOEEN_SYSFS (/sys/class/hwmon), STATE_DIRECTORY, RUNTIME_DIRECTORY: elsewhere, for tests; HOEEN_NO_NVML: the
 * graphics card left alone (tests that drive fans); HOEEN_FAND_IDLE: seconds before it ends with nothing to drive.
 *
 * Was Python (19 MB while it runs); in C with GLib about a megabyte. The rules, names and files are the Python one's. */

#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <math.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include <gio/gio.h>
#include <glib-unix.h>
#include <json-glib/json-glib.h>

#define BUS_NAME "io.github.rettungsreifen.Fans"
#define OBJECT_PATH "/io/github/rettungsreifen/Fans"
#define INTERFACE "io.github.rettungsreifen.Fans1"
#define POLKIT_ACTION "io.github.rettungsreifen.fans.configure"
#define DETECT "/usr/lib/hardware-hoeen/hoeen-fan-detect"

#define INTERVAL_MS 1000
#define IDLE_SEC 120                   /* without a fan to drive, it ends this long after the last call */
#define HISTORY 120                    /* seconds of temperatures and fan speeds kept for the charts */
#define RAMP_DOWN 2                    /* % per second a fan may slow down */
#define CPU_EMERGENCY 90
#define GPU_EMERGENCY 88

static const gchar *INTERFACE_XML =
    "<node><interface name='" INTERFACE "'>"
    "<method name='GetState'><arg type='s' name='state' direction='out'/></method>"
    "<method name='GetHistory'><arg type='s' name='history' direction='out'/></method>"
    "<method name='SetFan'><arg type='s' name='id' direction='in'/><arg type='s' name='settings' direction='in'/>"
    "</method></interface></node>";

typedef gint Point[2];             /* a curve's point: temperature, percent */
static const Point DEFAULT_POINTS[] = {{30, 30}, {50, 40}, {65, 60}, {80, 100}};
static const gchar *MODES[] = {"auto", "fixed", "curve", NULL};

/* sensors worth showing from chips with many inputs, with readable (English, translated by GNOME Settings) names; the
   processor's is "cpu" and the graphics card's "gpu", which fan curves start from. label NULL: an input without one */
typedef struct {
    const gchar *chip, *label, *id, *name;
} ChipSensor;
static const ChipSensor CHIP_SENSORS[] = {
    {"coretemp", "Package id 0", "cpu", "Processor"},
    {"k10temp", "Tctl", "cpu", "Processor"},
    {"k10temp", "Tdie", "cpu", "Processor"},
    {"zenpower", "Tdie", "cpu", "Processor"},
    {"zenpower", "Tctl", "cpu", "Processor"},
    {"amdgpu", "edge", "gpu", "Graphics Card"},
    {"amdgpu", "junction", NULL, "Graphics Card Hotspot"},
    {"nouveau", NULL, "gpu", "Graphics Card"},
    {"nvme", "Composite", NULL, "SSD"},
};
/* the fan and sensor chips of mainboards (Super I/O), laptops' embedded controllers and some coolers, by the start of
   their hwmon name */
static const gchar *FAN_CHIPS[] = {"it8", "nct6", "f71", "f81", "w83", "sch56", "dell_smm", "thinkpad", "asus",
                                   "corsaircpro", "nzxt", "kraken", "aquacomputer", "d5next", "quadro", "octo", NULL};
static const gchar *SHOWN_CHIPS[] = {"coretemp", "k10temp", "zenpower", "amdgpu", "nouveau", "nvme", "jc42", NULL};
/* what sensor chips label their inputs with, made readable; NULL: a value derived from another input, left out */
static const gchar *SENSOR_LABELS[][2] = {
    {"SYSTIN", "Motherboard"}, {"CPUTIN", "CPU Socket"}, {"PCH_CHIP_TEMP", "Chipset"}, {"PCH_CHIP_CPU_MAX_TEMP", NULL},
    {"PCH_CPU_TEMP", NULL}, {"PECI Agent 0", NULL}, {"PECI Agent 0 Calibration", NULL}, {"PECI Agent 1", NULL},
    {"TSI0_TEMP", NULL}, {"SMBUSMASTER 0", NULL}, {"Chipset", "Chipset"}, {"CPU", "CPU Socket"},
    {"Motherboard", "Motherboard"}, {"VRM", "Voltage Regulators"}, {"T_Sensor", "Temperature Probe"},
    {"Water_In", "Coolant In"}, {"Water_Out", "Coolant Out"},
};
/* what the inputs of a mainboard's fan chip are wired to (from the it87 driver's Gigabyte sensors configs); inputs left
   out are not connected and hidden */
typedef struct {
    const gchar *board, *chip, *input, *name;
} BoardLabel;
static const BoardLabel BOARD_LABELS[] = {
    {"B760M DS3H DDR4", "it8689", "temp1", "System 1"}, {"B760M DS3H DDR4", "it8689", "temp2", "Chipset"},
    {"B760M DS3H DDR4", "it8689", "temp3", "CPU Socket"}, {"B760M DS3H DDR4", "it8689", "temp4", "PCIe Slot"},
    {"B760M DS3H DDR4", "it8689", "temp5", "Voltage Regulators"}, {"B760M DS3H DDR4", "it8689", "temp6", "System 2"},
    {"B760M DS3H DDR4", "it8689", "pwm1", "CPU Fan"}, {"B760M DS3H DDR4", "it8689", "pwm2", "System Fan 1"},
    {"B760M DS3H DDR4", "it8689", "pwm3", "System Fan 2"}, {"B760M DS3H DDR4", "it8689", "pwm4", "System Fan 3"},
};

/* ---------- files ---------- */

static gchar *
read_text (const gchar *path)
{
    gchar *text = NULL;
    if (!g_file_get_contents (path, &text, NULL, NULL))
        return NULL;
    return g_strstrip (text);
}

static gboolean
read_int (const gchar *path, gint64 *value)
{
    g_autofree gchar *text = read_text (path);
    if (!text || !*text)
        return FALSE;
    gchar *end;
    errno = 0;
    gint64 number = g_ascii_strtoll (text, &end, 10);
    if (errno || *end)
        return FALSE;
    *value = number;
    return TRUE;
}

static gboolean
write_int (const gchar *path, gint64 value, GError **error)
{
    g_autofree gchar *text = g_strdup_printf ("%" G_GINT64_FORMAT, value);
    FILE *file = fopen (path, "w");
    if (!file || fputs (text, file) < 0 || fclose (file) != 0) {
        int saved = errno;
        g_set_error (error, G_IO_ERROR, g_io_error_from_errno (saved), "[Errno %d] %s: '%s'", saved,
                     g_strerror (saved), path);
        return FALSE;
    }
    return TRUE;
}

/* the service runs as root, for whom access() says yes to anything: the file's own mode tells */
static gboolean
writable (const gchar *path)
{
    struct stat st;
    return stat (path, &st) == 0 && (st.st_mode & 0200);
}

/* Python's round(): halves to the even neighbour */
static gint64
py_round (gdouble value)
{
    return (gint64) rint (value);
}

/* ---------- names ---------- */

/* Frank Crawford's it87 driver adds the Gigabyte board id to the name: "it8689_90040607" */
static gchar *
chip_name (const gchar *name)
{
    if (name && g_str_has_prefix (name, "it") && strchr (name, '_'))
        return g_strndup (name, strchr (name, '_') - name);
    return g_strdup (name);
}

static gboolean
is_fan_chip (const gchar *name)
{
    for (const gchar **prefix = FAN_CHIPS; *prefix; prefix++)
        if (g_str_has_prefix (name, *prefix))
            return TRUE;
    return FALSE;
}

static gchar *board;

/* the board's wiring for this chip: TRUE when there is one (then *name is the input's, NULL when not wired) */
static gboolean
board_wired (const gchar *chip, const gchar *input, const gchar **name)
{
    gboolean known = FALSE;
    *name = NULL;
    for (guint i = 0; i < G_N_ELEMENTS (BOARD_LABELS); i++) {
        if (g_strcmp0 (BOARD_LABELS[i].board, board) == 0 && g_str_equal (BOARD_LABELS[i].chip, chip)) {
            known = TRUE;
            if (g_str_equal (BOARD_LABELS[i].input, input))
                *name = BOARD_LABELS[i].name;
        }
    }
    return known;
}

/* SENSOR_LABELS: 0 not listed, 1 listed with a name, 2 listed to be left out */
static gint
sensor_label (const gchar *label, const gchar **name)
{
    for (guint i = 0; label && i < G_N_ELEMENTS (SENSOR_LABELS); i++)
        if (g_str_equal (SENSOR_LABELS[i][0], label)) {
            *name = SENSOR_LABELS[i][1];
            return *name ? 1 : 2;
        }
    return 0;
}

/* Python's str.title() of a label with "_" made spaces */
static gchar *
title (const gchar *label)
{
    gchar *out = g_strdelimit (g_strdup (label), "_", ' ');
    gboolean after_letter = FALSE;
    for (gchar *p = out; *p; p++) {
        if (g_ascii_isalpha (*p)) {
            *p = after_letter ? g_ascii_tolower (*p) : g_ascii_toupper (*p);
            after_letter = TRUE;
        } else {
            after_letter = FALSE;
        }
    }
    return out;
}

/* ---------- NVIDIA's management library ---------- */

typedef struct {
    unsigned version, fan, speed;
} FanSpeedInfo;

static struct {
    void *lib, *handle;
    unsigned fans, min_speed;
    int (*temperature) (void *, int, unsigned *);
    int (*speed) (void *, unsigned, unsigned *);
    int (*rpm) (void *, FanSpeedInfo *);
    int (*set_speed) (void *, unsigned, unsigned);
    int (*set_default) (void *, unsigned);
} nvml = {.min_speed = 30};

static void
nvml_open (void)
{
    if (g_getenv ("HOEEN_NO_NVML"))
        return;
    void *lib = dlopen ("libnvidia-ml.so.1", RTLD_NOW | RTLD_LOCAL);
    if (!lib)
        return;
    int (*init) (void) = dlsym (lib, "nvmlInit_v2");
    int (*by_index) (unsigned, void **) = dlsym (lib, "nvmlDeviceGetHandleByIndex_v2");
    int (*num_fans) (void *, unsigned *) = dlsym (lib, "nvmlDeviceGetNumFans");
    int (*min_max) (void *, unsigned *, unsigned *) = dlsym (lib, "nvmlDeviceGetMinMaxFanSpeed");
    nvml.temperature = dlsym (lib, "nvmlDeviceGetTemperature");
    nvml.speed = dlsym (lib, "nvmlDeviceGetFanSpeed_v2");
    nvml.rpm = dlsym (lib, "nvmlDeviceGetFanSpeedRPM");         /* drivers from 555 on */
    nvml.set_speed = dlsym (lib, "nvmlDeviceSetFanSpeed_v2");
    nvml.set_default = dlsym (lib, "nvmlDeviceSetDefaultFanSpeed_v2");
    void *handle = NULL;
    if (!init || !by_index || !nvml.temperature || !nvml.speed || !nvml.set_speed || !nvml.set_default ||
        init () != 0 || by_index (0, &handle) != 0) {
        dlclose (lib);
        return;
    }
    unsigned fans = 0, low = 0, high = 0;
    if (num_fans)
        num_fans (handle, &fans);
    if (min_max && min_max (handle, &low, &high) == 0)
        nvml.min_speed = low;
    nvml.lib = lib;
    nvml.handle = handle;
    nvml.fans = fans;
}

static gboolean
nvml_temperature (gdouble *temp)
{
    unsigned value;
    if (nvml.temperature (nvml.handle, 0, &value) != 0)
        return FALSE;
    *temp = value;
    return TRUE;
}

static gboolean
nvml_speed (gint64 *percent)
{
    unsigned value;
    if (!nvml.fans || nvml.speed (nvml.handle, 0, &value) != 0)
        return FALSE;
    *percent = value;
    return TRUE;
}

static gboolean
nvml_rpm (gint64 *rpm)
{
    if (!nvml.rpm)
        return FALSE;
    guint64 sum = 0;
    unsigned count = 0;
    for (unsigned fan = 0; fan < nvml.fans; fan++) {
        FanSpeedInfo info = {sizeof (FanSpeedInfo) | (1 << 24), fan, 0};
        if (nvml.rpm (nvml.handle, &info) == 0) {
            sum += info.speed;
            count++;
        }
    }
    if (!count)
        return FALSE;
    *rpm = py_round ((gdouble) sum / count);
    return TRUE;
}

static gboolean
nvml_set (gint64 percent, GError **error)
{
    for (unsigned fan = 0; fan < nvml.fans; fan++)
        if (nvml.set_speed (nvml.handle, fan, (unsigned) percent) != 0) {
            g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_FAILED, "NVIDIA driver refused the fan speed");
            return FALSE;
        }
    return TRUE;
}

static void
nvml_release (void)
{
    for (unsigned fan = 0; fan < nvml.fans; fan++)
        nvml.set_default (nvml.handle, fan);
}

/* ---------- the hardware ---------- */

static const gchar *sysfs;

typedef struct {
    gchar *key, *name, *path, *device;
} Chip;

typedef struct {
    gchar *id, *kind, *pwm, *enable, *tach, *default_name;
    gint64 min_percent;
} Fan;

typedef struct {
    gchar *id, *label;
    gboolean has_temp;
    gdouble temp;
} Sensor;

static GPtrArray *chips;               /* Chip */
static GPtrArray *fans;                /* Fan, in the order GNOME Settings shows them */

static gint
by_name_and_device (gconstpointer a, gconstpointer b)
{
    const Chip *x = *(Chip **) a, *y = *(Chip **) b;
    gint by_name = g_strcmp0 (x->name, y->name);
    return by_name ? by_name : g_strcmp0 (x->device, y->device);
}

/* a key that survives reboots and driver changes: the chip name, numbered when there are several */
static void
find_chips (void)
{
    chips = g_ptr_array_new ();
    g_autoptr (GDir) dir = g_dir_open (sysfs, 0, NULL);
    const gchar *entry;
    while (dir && (entry = g_dir_read_name (dir))) {
        g_autofree gchar *path = g_build_filename (sysfs, entry, NULL);
        g_autofree gchar *name_path = g_build_filename (path, "name", NULL);
        g_autofree gchar *raw = read_text (name_path);
        g_autofree gchar *name = chip_name (raw);
        if (!name || !*name)
            continue;
        Chip *chip = g_new0 (Chip, 1);
        chip->name = g_steal_pointer (&name);
        chip->path = g_strdup (path);
        g_autofree gchar *device = g_build_filename (path, "device", NULL);
        char resolved[PATH_MAX];
        if (realpath (device, resolved))
            chip->device = g_strdup (resolved);
        else if (realpath (path, resolved))
            chip->device = g_build_filename (resolved, "device", NULL);
        else
            chip->device = g_strdup (device);
        g_ptr_array_add (chips, chip);
    }
    g_ptr_array_sort (chips, by_name_and_device);
    for (guint i = 0; i < chips->len; i++) {
        Chip *chip = chips->pdata[i];
        guint same = 0, index = 0;
        for (guint j = 0; j < chips->len; j++)
            if (g_str_equal (((Chip *) chips->pdata[j])->name, chip->name)) {
                if (j == i)
                    index = same;
                same++;
            }
        chip->key = same == 1 ? g_strdup (chip->name) : g_strdup_printf ("%s-%u", chip->name, index + 1);
    }
}

static gint
by_number_after (gconstpointer a, gconstpointer b, gpointer prefix_length)
{
    const gchar *x = *(const gchar **) a, *y = *(const gchar **) b;
    gsize skip = GPOINTER_TO_SIZE (prefix_length);
    gint64 nx = g_ascii_strtoll (x + skip, NULL, 10), ny = g_ascii_strtoll (y + skip, NULL, 10);
    return nx < ny ? -1 : nx > ny;
}

static gboolean
all_digits (const gchar *text, gsize length)
{
    if (!length)
        return FALSE;
    for (gsize i = 0; i < length; i++)
        if (!g_ascii_isdigit (text[i]))
            return FALSE;
    return TRUE;
}

static void
sensor_free (gpointer data)
{
    Sensor *sensor = data;
    g_free (sensor->id);
    g_free (sensor->label);
    g_free (sensor);
}

static Sensor *
find_sensor (GPtrArray *sensors, const gchar *id)
{
    for (guint i = 0; i < sensors->len; i++)
        if (g_str_equal (((Sensor *) sensors->pdata[i])->id, id))
            return sensors->pdata[i];
    return NULL;
}

/* a sensor set (a key given again keeps its place, as a Python dict) */
static void
put_sensor (GPtrArray *sensors, const gchar *id, const gchar *label, gboolean has_temp, gdouble temp)
{
    Sensor *sensor = find_sensor (sensors, id);
    if (!sensor) {
        sensor = g_new0 (Sensor, 1);
        sensor->id = g_strdup (id);
        g_ptr_array_add (sensors, sensor);
    }
    g_free (sensor->label);
    sensor->label = g_strdup (label);
    sensor->has_temp = has_temp;
    sensor->temp = temp;
}

static GPtrArray *
read_sensors (void)
{
    GPtrArray *sensors = g_ptr_array_new_with_free_func (sensor_free);
    if (nvml.lib) {
        gdouble temp = 0;
        gboolean has = nvml_temperature (&temp);
        put_sensor (sensors, "gpu", "Graphics Card", has, temp);
    }
    for (guint c = 0; c < chips->len; c++) {
        Chip *chip = chips->pdata[c];
        if (!g_strv_contains (SHOWN_CHIPS, chip->name) && !is_fan_chip (chip->name))
            continue;
        g_autoptr (GPtrArray) entries = g_ptr_array_new_with_free_func (g_free);
        g_autoptr (GDir) dir = g_dir_open (chip->path, 0, NULL);
        const gchar *entry;
        while (dir && (entry = g_dir_read_name (dir)))
            if (g_str_has_prefix (entry, "temp") && g_str_has_suffix (entry, "_input"))
                g_ptr_array_add (entries, g_strdup (entry));
        g_ptr_array_sort_with_data (entries, by_number_after, GSIZE_TO_POINTER (4));
        gboolean special = FALSE;
        for (guint i = 0; i < G_N_ELEMENTS (CHIP_SENSORS); i++)
            special |= g_str_equal (CHIP_SENSORS[i].chip, chip->name);
        for (guint n = 0; n < entries->len; n++) {
            const gchar *file = entries->pdata[n];
            g_autofree gchar *base = g_strndup (file, strlen (file) - strlen ("_input"));
            const gchar *wired_name;
            gboolean wired = board_wired (chip->name, base, &wired_name);
            if (wired && !wired_name)
                continue;
            g_autofree gchar *label_path = g_strdup_printf ("%s/%s_label", chip->path, base);
            g_autofree gchar *label = read_text (label_path);
            const ChipSensor *known = NULL;
            for (guint i = 0; special && i < G_N_ELEMENTS (CHIP_SENSORS); i++)
                if (g_str_equal (CHIP_SENSORS[i].chip, chip->name) && g_strcmp0 (CHIP_SENSORS[i].label, label) == 0)
                    known = &CHIP_SENSORS[i];
            if (special && !known)
                continue;
            const gchar *label_name = NULL;
            gint listed = sensor_label (label, &label_name);
            if (listed == 2)
                continue;   /* a value derived from another input, or the processor's again */
            g_autofree gchar *input_path = g_build_filename (chip->path, file, NULL);
            gint64 milli;
            gboolean has_temp = read_int (input_path, &milli);
            gdouble temp = has_temp ? milli / 1000.0 : 0;
            if (has_temp && !(-40 < temp && temp < 127))
                continue;   /* unused input on the chip */
            if (has_temp && temp <= 0 && is_fan_chip (chip->name))
                continue;   /* unconnected inputs of Super I/O chips read 0 */
            const gchar *sensor_id = known ? known->id : NULL;
            const gchar *name = known ? known->name : NULL;
            /* an NVIDIA card's sensor comes from its driver library */
            if (g_strcmp0 (sensor_id, "gpu") == 0 && (find_sensor (sensors, "gpu") || nvml.lib))
                sensor_id = NULL;
            if (g_strcmp0 (sensor_id, "cpu") == 0 && find_sensor (sensors, "cpu"))
                sensor_id = NULL;
            g_autofree gchar *made = NULL;
            if (!name && wired)
                name = wired_name;
            if (!name && listed == 1)
                name = label_name;
            if (!name) {
                if (g_str_equal (chip->name, "jc42")) {
                    const gchar *dash = strrchr (chip->key, '-');
                    made = dash ? g_strdup_printf ("Memory %s", dash + 1) : g_strdup ("Memory");
                } else if (label && *label && is_fan_chip (chip->name)) {
                    made = title (label);
                } else {
                    made = g_strdup_printf ("Motherboard %u", n + 1);
                }
                name = made;
            }
            g_autofree gchar *id = sensor_id ? g_strdup (sensor_id) : g_strdup_printf ("%s/%s", chip->key, base);
            put_sensor (sensors, id, name, has_temp, temp);
        }
    }
    return sensors;
}

static void
find_fans (void)
{
    fans = g_ptr_array_new ();
    for (guint c = 0; c < chips->len; c++) {
        Chip *chip = chips->pdata[c];
        /* a fan the service can set: its power and its control mode can be written (some chips are read-only, nct6683
           on most boards; drivers of other chips have no control mode, those stay with their firmware) */
        g_autoptr (GPtrArray) pwms = g_ptr_array_new_with_free_func (g_free);
        g_autoptr (GDir) dir = g_dir_open (chip->path, 0, NULL);
        const gchar *entry;
        while (dir && (entry = g_dir_read_name (dir))) {
            if (!g_str_has_prefix (entry, "pwm") || !all_digits (entry + 3, strlen (entry + 3)))
                continue;
            g_autofree gchar *pwm = g_build_filename (chip->path, entry, NULL);
            g_autofree gchar *enable = g_strconcat (pwm, "_enable", NULL);
            if (writable (pwm) && writable (enable))
                g_ptr_array_add (pwms, g_strdup (entry));
        }
        g_ptr_array_sort_with_data (pwms, by_number_after, GSIZE_TO_POINTER (3));
        for (guint i = 0; i < pwms->len; i++) {
            const gchar *pwm = pwms->pdata[i];
            gint64 number = g_ascii_strtoll (pwm + 3, NULL, 10);
            const gchar *wired_name;
            gboolean wired = board_wired (chip->name, pwm, &wired_name);
            if (wired && !wired_name)
                continue;
            g_autofree gchar *label_path = g_strdup_printf ("%s/fan%" G_GINT64_FORMAT "_label", chip->path, number);
            g_autofree gchar *label = read_text (label_path);
            Fan *fan = g_new0 (Fan, 1);
            if (wired)
                fan->default_name = g_strdup (wired_name);
            else if (g_str_equal (chip->name, "amdgpu") || g_str_equal (chip->name, "nouveau"))
                fan->default_name = g_strdup ("Graphics Card");
            else if (label && *label)
                fan->default_name = g_strdup (label);
            else
                fan->default_name = number == 1 ? g_strdup ("CPU Fan")
                                                : g_strdup_printf ("System Fan %" G_GINT64_FORMAT, number - 1);
            fan->id = g_strdup_printf ("%s/%s", chip->key, pwm);
            fan->kind = g_strdup ("hwmon");
            fan->pwm = g_build_filename (chip->path, pwm, NULL);
            fan->enable = g_strconcat (fan->pwm, "_enable", NULL);
            fan->tach = g_strdup_printf ("%s/fan%" G_GINT64_FORMAT "_input", chip->path, number);
            g_autofree gchar *min_path = g_strconcat (fan->pwm, "_min", NULL);
            gint64 low = 0;
            fan->min_percent = read_int (min_path, &low) && low ? py_round (low * 100.0 / 255) : 0;
            g_ptr_array_add (fans, fan);
        }
    }
    if (nvml.lib && nvml.fans) {
        Fan *fan = g_new0 (Fan, 1);
        fan->id = g_strdup ("gpu");
        fan->kind = g_strdup ("nvml");
        fan->default_name = g_strdup ("Graphics Card");
        g_ptr_array_add (fans, fan);
    }
}

static Fan *
fan_by_id (const gchar *id)
{
    for (guint i = 0; i < fans->len; i++)
        if (g_str_equal (((Fan *) fans->pdata[i])->id, id))
            return fans->pdata[i];
    return NULL;
}

/* ---------- the service's state ---------- */

static gchar *config_file, *takeover_file;
static JsonObject *config;             /* fan id → its settings */
static JsonObject *takeover;           /* fan id → its original pwm_enable (null if unreadable), "default" for NVML */
static GHashTable *current;            /* fan id → the last applied percentage (GINT64 in a pointer box) */
static GHashTable *errors;             /* fan id → the last error */
static GHashTable *temps;              /* sensor id → its temperature (gdouble*) */
static GPtrArray *history_order[2];    /* keys in the order they came: [0] sensors, [1] fans */
static GHashTable *history[2];         /* key → GArray of gdouble (sensors) or gint64 (fans), at most HISTORY */

static JsonObject *
load_json (const gchar *path)
{
    g_autoptr (JsonParser) parser = json_parser_new ();
    if (json_parser_load_from_file (parser, path, NULL) && JSON_NODE_HOLDS_OBJECT (json_parser_get_root (parser)))
        return json_object_ref (json_node_get_object (json_parser_get_root (parser)));
    return json_object_new ();
}

/* keys from the driver-specific chip names ("it8689_90040607/pwm2") to the plain ones; a setting saved under the plain
   name wins */
static JsonObject *
migrate (JsonObject *object)
{
    JsonObject *migrated = json_object_new ();
    g_autoptr (GList) keys = json_object_get_members (object);
    for (GList *key = keys; key; key = key->next) {
        const gchar *slash = strchr (key->data, '/');
        g_autofree gchar *plain = NULL;
        if (slash && slash[1]) {
            g_autofree gchar *chip = g_strndup (key->data, slash - (const gchar *) key->data);
            g_autofree gchar *name = chip_name (chip);
            plain = g_strconcat (name, slash, NULL);
        } else {
            plain = g_strdup (key->data);
        }
        if (g_str_equal (plain, key->data) || !json_object_has_member (object, plain))
            json_object_set_member (migrated, plain, json_node_copy (json_object_get_member (object, key->data)));
    }
    json_object_unref (object);
    return migrated;
}

static void
store_json (const gchar *path, JsonObject *object)
{
    g_autofree gchar *folder = g_path_get_dirname (path);
    g_mkdir_with_parents (folder, 0755);
    g_autoptr (JsonGenerator) generator = json_generator_new ();
    g_autoptr (JsonNode) root = json_node_new (JSON_NODE_OBJECT);
    json_node_set_object (root, object);
    json_generator_set_root (generator, root);
    json_generator_set_pretty (generator, TRUE);
    json_generator_set_indent (generator, 2);
    g_autofree gchar *text = json_generator_to_data (generator, NULL);
    g_file_set_contents (path, text, -1, NULL);   /* written to a temporary file and renamed */
}

/* the fan's settings: the defaults, with what was set over them */
static JsonObject *
settings_of (Fan *fan)
{
    JsonObject *settings = json_object_new ();
    json_object_set_string_member (settings, "mode", "auto");
    json_object_set_int_member (settings, "percent", 50);
    json_object_set_string_member (settings, "sensor", g_str_equal (fan->kind, "nvml") ? "gpu" : "cpu");
    JsonArray *points = json_array_new ();
    for (guint i = 0; i < G_N_ELEMENTS (DEFAULT_POINTS); i++) {
        JsonArray *point = json_array_new ();
        json_array_add_int_element (point, DEFAULT_POINTS[i][0]);
        json_array_add_int_element (point, DEFAULT_POINTS[i][1]);
        json_array_add_array_element (points, point);
    }
    json_object_set_array_member (settings, "points", points);
    JsonNode *saved = json_object_get_member (config, fan->id);
    if (saved && JSON_NODE_HOLDS_OBJECT (saved)) {
        g_autoptr (GList) keys = json_object_get_members (json_node_get_object (saved));
        for (GList *key = keys; key; key = key->next)
            json_object_set_member (settings, key->data,
                                    json_node_copy (json_object_get_member (json_node_get_object (saved), key->data)));
    }
    return settings;
}

static gdouble
number_of (JsonNode *node, gboolean *ok)
{
    *ok = node && JSON_NODE_HOLDS_VALUE (node);
    if (!*ok)
        return 0;
    GType type = json_node_get_value_type (node);
    if (type == G_TYPE_INT64)
        return json_node_get_int (node);
    if (type == G_TYPE_DOUBLE)
        return json_node_get_double (node);
    if (type == G_TYPE_STRING) {
        gchar *end;
        const gchar *text = json_node_get_string (node);
        gint64 value = g_ascii_strtoll (text, &end, 10);
        *ok = *text && !*end;
        return value;
    }
    *ok = FALSE;
    return 0;
}

static gint
by_point (gconstpointer a, gconstpointer b)
{
    const gint *x = a, *y = b;
    return x[0] != y[0] ? (x[0] < y[0] ? -1 : 1) : (x[1] < y[1] ? -1 : x[1] > y[1]);
}

/* the points of a curve, sorted (temperature, percent); n set to how many */
static Point *
curve_points (JsonNode *node, guint *n)
{
    *n = 0;
    if (!node || !JSON_NODE_HOLDS_ARRAY (node))
        return NULL;
    JsonArray *array = json_node_get_array (node);
    guint length = json_array_get_length (array);
    Point *points = g_new0 (Point, length ? length : 1);
    for (guint i = 0; i < length; i++) {
        JsonNode *point = json_array_get_element (array, i);
        if (!JSON_NODE_HOLDS_ARRAY (point) || json_array_get_length (json_node_get_array (point)) < 2)
            continue;
        gboolean ok_t, ok_p;
        gdouble t = number_of (json_array_get_element (json_node_get_array (point), 0), &ok_t);
        gdouble p = number_of (json_array_get_element (json_node_get_array (point), 1), &ok_p);
        if (ok_t && ok_p) {
            points[*n][0] = (gint) t;
            points[*n][1] = (gint) p;
            (*n)++;
        }
    }
    qsort (points, *n, sizeof *points, by_point);
    return points;
}

static gdouble
interpolate (Point *points, guint n, gdouble temp)
{
    if (!n)
        return 100;
    if (temp <= points[0][0])
        return points[0][1];
    for (guint i = 0; i + 1 < n; i++) {
        gint t1 = points[i][0], p1 = points[i][1], t2 = points[i + 1][0], p2 = points[i + 1][1];
        if (temp <= t2)
            return p1 + (p2 - p1) * (temp - t1) / MAX (t2 - t1, 0.001);
    }
    return points[n - 1][1];
}

/* what SetFan may set, checked: name, mode, percent, sensor, points */
static JsonObject *
validate (JsonObject *settings, GPtrArray *sensors, GError **error)
{
    JsonObject *clean = json_object_new ();
    JsonNode *node;
    gboolean ok;
    if ((node = json_object_get_member (settings, "name"))) {
        /* an empty name goes back to the default one */
        g_autofree gchar *text = JSON_NODE_HOLDS_VALUE (node) && json_node_get_value_type (node) == G_TYPE_STRING
                                     ? g_strstrip (g_strdup (json_node_get_string (node)))
                                     : g_strdup ("");
        g_autofree gchar *cut = g_utf8_substring (text, 0, MIN (g_utf8_strlen (text, -1), 40));
        json_object_set_string_member (clean, "name", cut);
    }
    if ((node = json_object_get_member (settings, "mode"))) {
        const gchar *mode = JSON_NODE_HOLDS_VALUE (node) && json_node_get_value_type (node) == G_TYPE_STRING
                                ? json_node_get_string (node)
                                : NULL;
        if (!mode || !g_strv_contains (MODES, mode))
            goto bad_mode;
        json_object_set_string_member (clean, "mode", mode);
    }
    if ((node = json_object_get_member (settings, "percent"))) {
        gdouble percent = number_of (node, &ok);
        if (!ok)
            goto bad_number;
        json_object_set_int_member (clean, "percent", CLAMP ((gint64) percent, 0, 100));
    }
    if ((node = json_object_get_member (settings, "sensor"))) {
        const gchar *sensor = JSON_NODE_HOLDS_VALUE (node) && json_node_get_value_type (node) == G_TYPE_STRING
                                  ? json_node_get_string (node)
                                  : NULL;
        if (!sensor || !find_sensor (sensors, sensor)) {
            g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT, "unknown sensor");
            json_object_unref (clean);
            return NULL;
        }
        json_object_set_string_member (clean, "sensor", sensor);
    }
    if ((node = json_object_get_member (settings, "points"))) {
        guint n = 0;
        if (!JSON_NODE_HOLDS_ARRAY (node))
            goto bad_points;
        JsonArray *array = json_node_get_array (node);
        n = json_array_get_length (array);
        if (n < 2 || n > 8)
            goto bad_points;
        Point *points = g_new0 (Point, n);
        for (guint i = 0; i < n; i++) {
            JsonNode *point = json_array_get_element (array, i);
            gboolean ok_t = FALSE, ok_p = FALSE;
            gdouble t = 0, p = 0;
            if (JSON_NODE_HOLDS_ARRAY (point) && json_array_get_length (json_node_get_array (point)) == 2) {
                t = number_of (json_array_get_element (json_node_get_array (point), 0), &ok_t);
                p = number_of (json_array_get_element (json_node_get_array (point), 1), &ok_p);
            }
            if (!ok_t || !ok_p) {
                g_free (points);
                goto bad_number;
            }
            points[i][0] = CLAMP ((gint) t, 0, 110);
            points[i][1] = CLAMP ((gint) p, 0, 100);
        }
        qsort (points, n, sizeof *points, by_point);
        JsonArray *out = json_array_new ();
        for (guint i = 0; i < n; i++) {
            JsonArray *point = json_array_new ();
            json_array_add_int_element (point, points[i][0]);
            json_array_add_int_element (point, points[i][1]);
            json_array_add_array_element (out, point);
        }
        g_free (points);
        json_object_set_array_member (clean, "points", out);
    }
    return clean;

bad_mode:
    g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT, "unknown mode");
    json_object_unref (clean);
    return NULL;
bad_number:
    g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT, "not a number");
    json_object_unref (clean);
    return NULL;
bad_points:
    g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT, "a curve needs 2 to 8 points");
    json_object_unref (clean);
    return NULL;
}

static const gchar *
mode_of (JsonObject *settings)
{
    return json_object_get_string_member_with_default (settings, "mode", "auto");
}

/* a fan is set to a curve or a fixed speed, or one taken over isn't handed back yet */
static gboolean
drives (void)
{
    if (json_object_get_size (takeover))
        return TRUE;
    for (guint i = 0; i < fans->len; i++) {
        g_autoptr (JsonObject) settings = settings_of (fans->pdata[i]);
        if (!g_str_equal (mode_of (settings), "auto"))
            return TRUE;
    }
    return FALSE;
}

/* ---------- driving the fans ---------- */

static void
take (Fan *fan)
{
    if (json_object_has_member (takeover, fan->id))
        return;
    if (g_str_equal (fan->kind, "hwmon")) {
        gint64 original;
        if (read_int (fan->enable, &original))
            json_object_set_int_member (takeover, fan->id, original);
        else
            json_object_set_null_member (takeover, fan->id);
    } else {
        json_object_set_string_member (takeover, fan->id, "default");
    }
    store_json (takeover_file, takeover);
}

static gboolean
apply (Fan *fan, gint64 percent, GError **error)
{
    take (fan);
    if (g_str_equal (fan->kind, "nvml")) {
        if (percent < nvml.min_speed) {
            /* below its minimum the driver's own control keeps the fans stopped while cool */
            nvml_release ();
            return TRUE;
        }
        return nvml_set (percent, error);
    }
    gint64 mode;
    if (!(read_int (fan->enable, &mode) && mode == 1) && !write_int (fan->enable, 1, error))
        return FALSE;
    return write_int (fan->pwm, py_round (percent * 255 / 100.0), error);
}

static void
release (const gchar *fan_id)
{
    JsonNode *node = json_object_get_member (takeover, fan_id);
    gboolean had = node != NULL;
    gint64 original = 0;
    gboolean known = had && JSON_NODE_HOLDS_VALUE (node) && json_node_get_value_type (node) == G_TYPE_INT64;
    if (known)
        original = json_node_get_int (node);
    Fan *fan = fan_by_id (fan_id);
    if (fan) {
        g_autoptr (GError) error = NULL;
        if (g_str_equal (fan->kind, "nvml"))
            nvml_release ();
        else if (!write_int (fan->enable, known && original != 0 && original != 1 ? original : 2, &error))
            g_printerr ("Could not hand %s back: %s\n", fan_id, error->message);
    }
    if (had)
        json_object_remove_member (takeover, fan_id);
    g_hash_table_remove (current, fan_id);
    store_json (takeover_file, takeover);
}

static void
release_all (void)
{
    g_autoptr (GList) ids = json_object_get_members (takeover);
    for (GList *id = ids; id; id = id->next) {
        g_autofree gchar *copy = g_strdup (id->data);
        release (copy);
    }
}

static void
remember (gint kind, const gchar *key, gdouble value)
{
    GArray *values = g_hash_table_lookup (history[kind], key);
    if (!values) {
        values = g_array_new (FALSE, FALSE, sizeof (gdouble));
        g_hash_table_insert (history[kind], g_strdup (key), values);
        g_ptr_array_add (history_order[kind], g_strdup (key));
    }
    g_array_append_val (values, value);
    if (values->len > HISTORY)
        g_array_remove_index (values, 0);
}

/* what the charts show for a fan: its RPM, or its power where it has no tachometer */
static gboolean
fan_speed (Fan *fan, gint64 *value)
{
    if (g_str_equal (fan->kind, "nvml"))
        return nvml_rpm (value);
    if (g_file_test (fan->tach, G_FILE_TEST_EXISTS))
        return read_int (fan->tach, value);
    gint64 pwm;
    if (!read_int (fan->pwm, &pwm))
        return FALSE;
    *value = py_round (pwm * 100.0 / 255);
    return TRUE;
}

static gboolean
tick (gpointer unused)
{
    g_autoptr (GPtrArray) sensors = read_sensors ();
    g_hash_table_remove_all (temps);
    for (guint i = 0; i < sensors->len; i++) {
        Sensor *sensor = sensors->pdata[i];
        if (!sensor->has_temp)
            continue;
        gdouble *temp = g_new (gdouble, 1);
        *temp = sensor->temp;
        g_hash_table_insert (temps, g_strdup (sensor->id), temp);
        remember (0, sensor->id, rint (sensor->temp * 10) / 10);
    }
    for (guint i = 0; i < fans->len; i++) {
        gint64 speed;
        if (fan_speed (fans->pdata[i], &speed))
            remember (1, ((Fan *) fans->pdata[i])->id, speed);
    }
    gdouble *cpu = g_hash_table_lookup (temps, "cpu"), *gpu = g_hash_table_lookup (temps, "gpu");
    gboolean emergency = (cpu && *cpu >= CPU_EMERGENCY) || (gpu && *gpu >= GPU_EMERGENCY);
    for (guint i = 0; i < fans->len; i++) {
        Fan *fan = fans->pdata[i];
        g_autoptr (JsonObject) settings = settings_of (fan);
        const gchar *mode = mode_of (settings);
        if (g_str_equal (mode, "auto")) {
            if (json_object_has_member (takeover, fan->id))
                release (fan->id);
            continue;
        }
        gdouble target;
        gboolean ok;
        if (g_str_equal (mode, "fixed")) {
            target = number_of (json_object_get_member (settings, "percent"), &ok);
            if (!ok)
                target = 100;
        } else {
            const gchar *sensor = json_object_get_string_member_with_default (settings, "sensor", "cpu");
            gdouble *temp = g_hash_table_lookup (temps, sensor);
            guint n;
            g_autofree Point *points = curve_points (json_object_get_member (settings, "points"), &n);
            target = temp ? interpolate (points, n, *temp) : 100;   /* an unreadable sensor means 100 % */
        }
        if (emergency)
            target = 100;
        gpointer last;
        if (g_hash_table_lookup_extended (current, fan->id, NULL, &last) && target < *(gint64 *) last)
            target = MAX (target, *(gint64 *) last - RAMP_DOWN);
        gint64 percent = py_round (target);
        g_autoptr (GError) error = NULL;
        if (apply (fan, percent, &error)) {
            gint64 *stored = g_new (gint64, 1);
            *stored = percent;
            g_hash_table_insert (current, g_strdup (fan->id), stored);
            g_hash_table_remove (errors, fan->id);
        } else {
            g_hash_table_insert (errors, g_strdup (fan->id), g_strdup (error->message));
        }
    }
    return G_SOURCE_CONTINUE;
}

/* ---------- what the service tells ---------- */

static JsonNode *
state (void)
{
    g_autoptr (GPtrArray) sensors = read_sensors ();
    g_autoptr (JsonBuilder) b = json_builder_new ();
    json_builder_begin_object (b);
    json_builder_set_member_name (b, "sensors");
    json_builder_begin_array (b);
    for (guint i = 0; i < sensors->len; i++) {
        Sensor *sensor = sensors->pdata[i];
        json_builder_begin_object (b);
        json_builder_set_member_name (b, "id");
        json_builder_add_string_value (b, sensor->id);
        json_builder_set_member_name (b, "label");
        json_builder_add_string_value (b, sensor->label);
        json_builder_set_member_name (b, "temp");
        if (sensor->has_temp)
            json_builder_add_double_value (b, sensor->temp);
        else
            json_builder_add_null_value (b);
        json_builder_end_object (b);
    }
    json_builder_end_array (b);
    json_builder_set_member_name (b, "fans");
    json_builder_begin_array (b);
    for (guint i = 0; i < fans->len; i++) {
        Fan *fan = fans->pdata[i];
        gint64 rpm = 0, percent = 0, pwm;
        gboolean has_rpm, has_percent;
        if (g_str_equal (fan->kind, "nvml")) {
            has_rpm = nvml_rpm (&rpm);
            has_percent = nvml_speed (&percent);
        } else {
            has_rpm = g_file_test (fan->tach, G_FILE_TEST_EXISTS) && read_int (fan->tach, &rpm);
            has_percent = read_int (fan->pwm, &pwm);
            percent = has_percent ? py_round (pwm * 100.0 / 255) : 0;
        }
        json_builder_begin_object (b);
        json_builder_set_member_name (b, "id");
        json_builder_add_string_value (b, fan->id);
        json_builder_set_member_name (b, "kind");
        json_builder_add_string_value (b, fan->kind);
        json_builder_set_member_name (b, "default_name");
        json_builder_add_string_value (b, fan->default_name);
        json_builder_set_member_name (b, "rpm");
        if (has_rpm)
            json_builder_add_int_value (b, rpm);
        else
            json_builder_add_null_value (b);
        json_builder_set_member_name (b, "percent");
        if (has_percent)
            json_builder_add_int_value (b, percent);
        else
            json_builder_add_null_value (b);
        json_builder_set_member_name (b, "min_percent");
        json_builder_add_int_value (b, g_str_equal (fan->kind, "nvml") ? nvml.min_speed : fan->min_percent);
        json_builder_set_member_name (b, "error");
        const gchar *error = g_hash_table_lookup (errors, fan->id);
        if (error)
            json_builder_add_string_value (b, error);
        else
            json_builder_add_null_value (b);
        json_builder_set_member_name (b, "settings");
        JsonObject *settings = settings_of (fan);
        JsonNode *node = json_node_new (JSON_NODE_OBJECT);
        json_node_take_object (node, settings);
        json_builder_add_value (b, node);
        json_builder_end_object (b);
    }
    json_builder_end_array (b);
    json_builder_set_member_name (b, "emergency");
    json_builder_begin_object (b);
    json_builder_set_member_name (b, "cpu");
    json_builder_add_int_value (b, CPU_EMERGENCY);
    json_builder_set_member_name (b, "gpu");
    json_builder_add_int_value (b, GPU_EMERGENCY);
    json_builder_end_object (b);
    json_builder_end_object (b);
    return json_builder_get_root (b);
}

static JsonNode *
get_history (void)
{
    g_autoptr (JsonBuilder) b = json_builder_new ();
    json_builder_begin_object (b);
    const gchar *kinds[] = {"sensors", "fans"};
    for (gint kind = 0; kind < 2; kind++) {
        json_builder_set_member_name (b, kinds[kind]);
        json_builder_begin_object (b);
        for (guint i = 0; i < history_order[kind]->len; i++) {
            const gchar *key = history_order[kind]->pdata[i];
            GArray *values = g_hash_table_lookup (history[kind], key);
            json_builder_set_member_name (b, key);
            json_builder_begin_array (b);
            for (guint j = 0; j < values->len; j++) {
                gdouble value = g_array_index (values, gdouble, j);
                if (kind == 0)
                    json_builder_add_double_value (b, value);
                else
                    json_builder_add_int_value (b, (gint64) value);
            }
            json_builder_end_array (b);
        }
        json_builder_end_object (b);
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

static gboolean
set_fan (const gchar *fan_id, const gchar *settings_json, GError **error)
{
    Fan *fan = fan_by_id (fan_id);
    if (!fan) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT, "unknown fan");
        return FALSE;
    }
    g_autoptr (JsonParser) parser = json_parser_new ();
    if (!json_parser_load_from_data (parser, settings_json, -1, error))
        return FALSE;
    if (!JSON_NODE_HOLDS_OBJECT (json_parser_get_root (parser))) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT, "settings must be an object");
        return FALSE;
    }
    g_autoptr (GPtrArray) sensors = read_sensors ();
    g_autoptr (JsonObject) clean = validate (json_node_get_object (json_parser_get_root (parser)), sensors, error);
    if (!clean)
        return FALSE;
    JsonNode *saved = json_object_get_member (config, fan_id);
    if (!saved || !JSON_NODE_HOLDS_OBJECT (saved)) {
        json_object_set_object_member (config, fan_id, json_object_new ());
        saved = json_object_get_member (config, fan_id);
    }
    JsonObject *entry = json_node_get_object (saved);
    g_autoptr (GList) keys = json_object_get_members (clean);
    for (GList *key = keys; key; key = key->next)
        json_object_set_member (entry, key->data, json_node_copy (json_object_get_member (clean, key->data)));
    if (g_strcmp0 (json_object_get_string_member_with_default (entry, "name", NULL), "") == 0)
        json_object_remove_member (entry, "name");
    store_json (config_file, config);
    /* a change made by hand applies at once, without the slow ramp down */
    g_hash_table_remove (current, fan_id);
    tick (NULL);
    return TRUE;
}

/* ---------- the service ---------- */

static GMainLoop *loop;
static gint64 last_call;
static gint idle_sec = IDLE_SEC;       /* HOEEN_FAND_IDLE: shorter, for tests */
static gboolean use_polkit = TRUE;

typedef struct {
    GDBusMethodInvocation *invocation;
    gchar *fan_id, *settings;
} Pending;

static void
finish_set (Pending *pending, gboolean authorized)
{
    if (!authorized) {
        g_dbus_method_invocation_return_dbus_error (pending->invocation, INTERFACE ".NotAuthorized", "Not authorized");
    } else {
        g_autoptr (GError) error = NULL;
        if (set_fan (pending->fan_id, pending->settings, &error))
            g_dbus_method_invocation_return_value (pending->invocation, NULL);
        else
            g_dbus_method_invocation_return_dbus_error (pending->invocation, INTERFACE ".Error", error->message);
    }
    g_free (pending->fan_id);
    g_free (pending->settings);
    g_free (pending);
}

static void
authorized_cb (GObject *source, GAsyncResult *result, gpointer data)
{
    g_autoptr (GVariant) reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, NULL);
    gboolean authorized = FALSE;
    if (reply)
        g_variant_get (reply, "((bb@a{ss}))", &authorized, NULL, NULL);
    finish_set (data, authorized);
}

static void
on_method_call (GDBusConnection *connection, const gchar *sender, const gchar *path, const gchar *interface,
                const gchar *method, GVariant *parameters, GDBusMethodInvocation *invocation, gpointer unused)
{
    last_call = g_get_monotonic_time ();
    if (g_str_equal (method, "GetState") || g_str_equal (method, "GetHistory")) {
        g_autoptr (JsonNode) node = g_str_equal (method, "GetState") ? state () : get_history ();
        g_autofree gchar *text = to_text (node, FALSE);
        g_dbus_method_invocation_return_value (invocation, g_variant_new ("(s)", text));
        return;
    }
    Pending *pending = g_new0 (Pending, 1);
    pending->invocation = invocation;
    g_variant_get (parameters, "(ss)", &pending->fan_id, &pending->settings);
    if (!use_polkit) {
        finish_set (pending, TRUE);
        return;
    }
    GVariantBuilder subject;
    g_variant_builder_init (&subject, G_VARIANT_TYPE ("a{sv}"));
    g_variant_builder_add (&subject, "{sv}", "name", g_variant_new_string (sender));
    GVariantBuilder details;
    g_variant_builder_init (&details, G_VARIANT_TYPE ("a{ss}"));
    g_dbus_connection_call (connection, "org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
                            "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization",
                            g_variant_new ("((sa{sv})sa{ss}us)", "system-bus-name", &subject, POLKIT_ACTION, &details,
                                           1, ""),
                            G_VARIANT_TYPE ("((bba{ss}))"), G_DBUS_CALL_FLAGS_NONE, -1, NULL, authorized_cb, pending);
}

static const GDBusInterfaceVTable vtable = {on_method_call, NULL, NULL, {0}};

static void
on_bus_acquired (GDBusConnection *connection, const gchar *name, gpointer unused)
{
    g_autoptr (GDBusNodeInfo) node = g_dbus_node_info_new_for_xml (INTERFACE_XML, NULL);
    g_dbus_connection_register_object (connection, OBJECT_PATH, node->interfaces[0], &vtable, NULL, NULL, NULL);
}

static void
on_name_lost (GDBusConnection *connection, const gchar *name, gpointer unused)
{
    g_main_loop_quit (loop);
}

static gboolean
stop (gpointer unused)
{
    g_main_loop_quit (loop);
    return G_SOURCE_REMOVE;
}

/* nothing to drive and nobody asking: out (every fan is the BIOS' or the driver's then) */
static gboolean
idle (gpointer unused)
{
    if (!drives () && g_get_monotonic_time () - last_call > (gint64) idle_sec * G_USEC_PER_SEC) {
        g_main_loop_quit (loop);
        return G_SOURCE_REMOVE;
    }
    return G_SOURCE_CONTINUE;
}

static void
start (void)
{
    sysfs = g_getenv ("HOEEN_SYSFS") ? g_getenv ("HOEEN_SYSFS") : "/sys/class/hwmon";
    const gchar *state_dir = g_getenv ("STATE_DIRECTORY") ? g_getenv ("STATE_DIRECTORY") : "/var/lib/hoeen-fand";
    const gchar *runtime_dir = g_getenv ("RUNTIME_DIRECTORY") ? g_getenv ("RUNTIME_DIRECTORY") : "/run/hoeen-fand";
    config_file = g_build_filename (state_dir, "config.json", NULL);
    takeover_file = g_build_filename (runtime_dir, "takeover.json", NULL);
    board = read_text ("/sys/class/dmi/id/board_name");
    if (!board)
        board = g_strdup ("");
    nvml_open ();
    find_chips ();
    find_fans ();
    config = migrate (load_json (config_file));
    takeover = migrate (load_json (takeover_file));
    current = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, g_free);
    errors = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, g_free);
    temps = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, g_free);
    for (gint kind = 0; kind < 2; kind++) {
        history_order[kind] = g_ptr_array_new_with_free_func (g_free);
        history[kind] = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, (GDestroyNotify) g_array_unref);
    }
}

int
main (int argc, char **argv)
{
    gboolean session = FALSE;
    for (int i = 1; i < argc; i++) {
        if (g_str_equal (argv[i], "--detect")) {
            /* the driver search: Python, run once (it loads kernel modules one after the other) */
            argv[0] = (char *) DETECT;
            for (int j = i; j + 1 < argc; j++)
                argv[j] = argv[j + 1];
            argv[argc - 1] = NULL;
            execv (DETECT, argv);
            g_printerr ("%s: %s\n", DETECT, g_strerror (errno));
            return 1;
        }
        if (g_str_equal (argv[i], "--session"))
            session = TRUE;
        if (g_str_equal (argv[i], "--no-polkit"))
            use_polkit = FALSE;
    }
    start ();
    for (int i = 1; i < argc; i++) {
        if (g_str_equal (argv[i], "--restore")) {
            /* after a crash: hand every fan the service had taken back to the BIOS / driver */
            release_all ();
            return 0;
        }
        if (g_str_equal (argv[i], "--dump")) {
            g_autoptr (JsonNode) node = state ();
            g_autofree gchar *text = to_text (node, TRUE);
            g_print ("%s\n", text);
            return 0;
        }
    }
    loop = g_main_loop_new (NULL, FALSE);
    last_call = g_get_monotonic_time ();
    g_bus_own_name (session ? G_BUS_TYPE_SESSION : G_BUS_TYPE_SYSTEM, BUS_NAME, G_BUS_NAME_OWNER_FLAGS_NONE,
                    on_bus_acquired, NULL, on_name_lost, NULL, NULL);
    g_unix_signal_add (SIGTERM, stop, NULL);
    g_unix_signal_add (SIGINT, stop, NULL);
    tick (NULL);
    g_timeout_add (INTERVAL_MS, tick, NULL);
    if (g_getenv ("HOEEN_FAND_IDLE"))
        idle_sec = MAX (1, atoi (g_getenv ("HOEEN_FAND_IDLE")));
    g_timeout_add_seconds (MIN (30, MAX (1, idle_sec / 2)), idle, NULL);
    g_main_loop_run (loop);
    release_all ();
    return 0;
}
