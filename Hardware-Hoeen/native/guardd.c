/* Hoeen guard: when memory runs out, the app that takes the most of it is closed, not the desktop.
 *
 * Without it, Fedora's systemd-oomd (or the kernel's OOM killer) ends whatever group of processes is under the most
 * pressure, often GNOME Shell itself, which ends the whole session: everything closes, the login screen comes. This
 * service, running in the user's session, acts first:
 *
 * - it sleeps until the kernel says memory is getting short (a pressure trigger, /proc/pressure/memory: any 100 ms in
 *   2 s in which every task waited for memory). Then it looks every two seconds how hard memory is
 *   pressed (the kernel's pressure stall information, /proc/pressure/memory, and how much memory and swap are left);
 *   when it stays an emergency for two looks, the app using the most memory is asked to quit (SIGTERM to its group),
 *   and killed five seconds later if it is still there and memory still pressed; a notification says which app it
 *   was and why. Half a minute without an emergency, it sleeps again. (Where the kernel gives no trigger, it looks
 *   every two seconds all the time, as it did before.)
 * - apps are what GNOME starts in groups of their own under app.slice (app-…scope: launched from the app grid, the
 *   dock, a Windows app; vte-spawn-…scope: a program run in the terminal). GNOME Shell, Xwayland, the session's
 *   services and this one are in session.slice and never chosen;
 * - the apps' processes are marked for the kernel's OOM killer (oom_score_adj 600, the session stays at its 100), in
 *   case memory runs out faster than it can act: each app when systemd starts its group, and all again when memory
 *   gets short;
 * - (with it, data/50-hoeen-session.conf: session.slice gets ten times the apps' share of the processor and disk when
 *   they are short, so the desktop stays smooth while an app keeps all cores busy, and systemd-oomd, which Fedora has
 *   watch every slice of the session, leaves it alone: in it, oomd would end GNOME Shell.)
 *
 * hoeen-guardd --status prints what it sees and would do; --dry-run runs without closing anything.
 * HOEEN_GUARD_ROOT: a fake /sys and /proc for tests.
 *
 * Was Python (17 MB at rest, a look every two seconds); in C with GLib, which every GNOME process has loaded already,
 * it is about a megabyte and asleep while memory is fine. */

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <gio/gdesktopappinfo.h>
#include <gio/gio.h>
#include <glib-unix.h>

#define INTERVAL 2             /* seconds between looks while memory is short */
#define EMERGENCY_LOOKS 2      /* looks in a row an emergency must last */
#define FULL_PRESSURE 20.0     /* % of the last ten seconds in which all tasks waited for memory, while less than */
#define PRESSED_AVAILABLE 0.15 /* of the memory is available (the average lags: an app just closed freed it already) */
#define AVAILABLE_LOW 0.03     /* of the memory, while swap is (nearly) full too */
#define SWAP_LOW 0.10
#define KILL_AFTER 5           /* seconds between asking an app to quit and killing it */
#define CALM_AFTER 10          /* seconds after closing an app before another may be chosen */
#define CALM_LOOKS 15          /* looks without an emergency (half a minute) before it sleeps again */
#define APP_OOM_SCORE 600
/* the kernel's trigger: 100 ms of a 2 s window in which every task waited for memory (2 s windows are what the kernel
   allows without privileges; the session's own cgroup file is root's, the system's open to everyone) */
#define TRIGGER "full 100000 2000000"

typedef struct {
    gint64 asked;              /* when it was asked to quit (monotonic, µs) */
    gboolean killed;
} Asked;

typedef struct {
    gchar *name;               /* the group, app-….scope */
    guint64 used;              /* bytes, memory and swap */
} App;

static const gchar *root = "";
static gchar *cgroup, *apps_dir, *proc;
static gboolean dry_run, german, polling;  /* polling: no kernel trigger, a look every two seconds always */
static GDBusConnection *session;
static GHashTable *asked;      /* group → Asked */
static guint looks, calm, look_source;
static gint64 last_action;
static GMainLoop *loop;

static const gchar *
words (const gchar *english, const gchar *german_words)
{
    return german ? german_words : english;
}

static gchar *
read_file (const gchar *path)
{
    gchar *text = NULL;
    if (!g_file_get_contents (path, &text, NULL, NULL))
        return NULL;
    return text;
}

static guint64
read_number (const gchar *path)
{
    g_autofree gchar *text = read_file (path);
    return text ? g_ascii_strtoull (text, NULL, 10) : 0;
}

/* % of the last ten seconds in which every task waited for memory */
static gdouble
full_pressure (void)
{
    g_autofree gchar *path = g_build_filename (proc, "pressure", "memory", NULL);
    g_autofree gchar *text = read_file (path);
    const gchar *full = text ? strstr (text, "full avg10=") : NULL;
    return full ? g_ascii_strtod (full + strlen ("full avg10="), NULL) : 0.0;
}

/* the available share of the memory, the free share of swap (1 without swap) */
static void
memory (gdouble *available, gdouble *swap_free)
{
    g_autofree gchar *path = g_build_filename (proc, "meminfo", NULL);
    g_autofree gchar *text = read_file (path);
    guint64 total = 0, avail = 0, swap_total = 0, swap_left = 0;
    gboolean have_available = FALSE;
    if (text) {
        g_auto (GStrv) lines = g_strsplit (text, "\n", -1);
        for (gchar **line = lines; *line; line++) {
            gchar *colon = strchr (*line, ':');
            if (!colon)
                continue;
            guint64 value = g_ascii_strtoull (colon + 1, NULL, 10);
            *colon = '\0';
            if (g_str_equal (*line, "MemTotal"))
                total = value;
            else if (g_str_equal (*line, "MemAvailable"))
                avail = value, have_available = TRUE;
            else if (g_str_equal (*line, "SwapTotal"))
                swap_total = value;
            else if (g_str_equal (*line, "SwapFree"))
                swap_left = value;
        }
    }
    if (total == 0)
        total = 1;
    *available = have_available ? (gdouble) avail / total : 1.0;
    *swap_free = swap_total ? (gdouble) swap_left / swap_total : 1.0;
}

static gboolean
emergency (gdouble *pressure, gdouble *available)
{
    gdouble swap_free;
    memory (available, &swap_free);
    *pressure = full_pressure ();
    return (*pressure >= FULL_PRESSURE && *available < PRESSED_AVAILABLE) ||
           (*available <= AVAILABLE_LOW && swap_free <= SWAP_LOW);
}

static gboolean
is_app_group (const gchar *name)
{
    return (g_str_has_prefix (name, "app-") || g_str_has_prefix (name, "vte-spawn-")) &&
           g_str_has_suffix (name, ".scope") && strlen (name) > strlen ("app-.scope");
}

static void
app_free (gpointer data)
{
    App *app = data;
    g_free (app->name);
    g_free (app);
}

static gint
by_size (gconstpointer a, gconstpointer b)
{
    const App *x = *(App **) a, *y = *(App **) b;
    return x->used < y->used ? 1 : x->used > y->used ? -1 : g_strcmp0 (x->name, y->name);
}

/* the apps, the largest first */
static GPtrArray *
list_apps (void)
{
    GPtrArray *apps = g_ptr_array_new_with_free_func (app_free);
    g_autoptr (GDir) dir = g_dir_open (apps_dir, 0, NULL);
    const gchar *name;
    while (dir && (name = g_dir_read_name (dir))) {
        if (!is_app_group (name))
            continue;
        g_autofree gchar *current = g_build_filename (apps_dir, name, "memory.current", NULL);
        g_autofree gchar *swap = g_build_filename (apps_dir, name, "memory.swap.current", NULL);
        App *app = g_new0 (App, 1);
        app->name = g_strdup (name);
        app->used = read_number (current) + read_number (swap);
        g_ptr_array_add (apps, app);
    }
    g_ptr_array_sort (apps, by_size);
    return apps;
}

static GArray *
group_pids (const gchar *group)
{
    GArray *pids = g_array_new (FALSE, FALSE, sizeof (gint));
    g_autofree gchar *path = g_build_filename (apps_dir, group, "cgroup.procs", NULL);
    g_autofree gchar *text = read_file (path);
    g_auto (GStrv) lines = text ? g_strsplit (text, "\n", -1) : NULL;
    for (gchar **line = lines; line && *line; line++) {
        gint pid = (gint) g_ascii_strtoll (*line, NULL, 10);
        if (pid > 0)
            g_array_append_val (pids, pid);
    }
    return pids;
}

/* \xNN in systemd's unit names back to the character */
static gchar *
unescape (const gchar *text)
{
    GString *out = g_string_new (NULL);
    for (const gchar *p = text; *p; p++) {
        if (p[0] == '\\' && p[1] == 'x' && g_ascii_isxdigit (p[2]) && g_ascii_isxdigit (p[3])) {
            g_string_append_c (out, (gchar) (g_ascii_xdigit_value (p[2]) * 16 + g_ascii_xdigit_value (p[3])));
            p += 3;
        } else {
            g_string_append_c (out, *p);
        }
    }
    return g_string_free (out, FALSE);
}

/* what the user calls it: the app's name from its launcher, else its largest program's */
static gchar *
app_name (const gchar *group)
{
    if (g_str_has_prefix (group, "app-")) {
        g_autoptr (GRegex) regex = g_regex_new ("^app-(?:gnome-|flatpak-)?(.+?)(?:-\\d+)?\\.scope$", 0, 0, NULL);
        g_autoptr (GMatchInfo) match = NULL;
        if (regex && g_regex_match (regex, group, 0, &match)) {
            g_autofree gchar *escaped = g_match_info_fetch (match, 1);
            g_autofree gchar *id = unescape (escaped);
            g_autofree gchar *dotted = g_strdelimit (g_strdup (id), "-", '.');
            const gchar *candidates[] = {id, dotted};
            for (guint i = 0; i < G_N_ELEMENTS (candidates); i++) {
                g_autofree gchar *desktop = g_strconcat (candidates[i], ".desktop", NULL);
                g_autoptr (GDesktopAppInfo) info = g_desktop_app_info_new (desktop);
                if (info)
                    return g_strdup (g_app_info_get_name (G_APP_INFO (info)));
            }
        }
    }
    g_autoptr (GArray) pids = group_pids (group);
    guint64 largest = 0;
    gchar *name = NULL;
    for (guint i = 0; i < pids->len; i++) {
        gint pid = g_array_index (pids, gint, i);
        g_autofree gchar *status_path = g_strdup_printf ("%s/%d/status", proc, pid);
        g_autofree gchar *status = read_file (status_path);
        const gchar *rss = status ? strstr (status, "VmRSS:") : NULL;
        guint64 kb = rss ? g_ascii_strtoull (rss + strlen ("VmRSS:"), NULL, 10) : 0;
        if (rss && (name == NULL || kb > largest)) {
            g_autofree gchar *comm_path = g_strdup_printf ("%s/%d/comm", proc, pid);
            g_autofree gchar *comm = read_file (comm_path);
            if (comm) {
                g_free (name);
                name = g_strdup (g_strstrip (comm));
                largest = kb;
            }
        }
    }
    if (name && g_str_has_prefix (group, "vte-spawn-")) {
        gchar *in_terminal = g_strdup_printf (words ("%s (in the terminal)", "%s (im Terminal)"), name);
        g_free (name);
        return in_terminal;
    }
    return name ? name : g_strdup (group);
}

/* an app's processes first for the kernel's OOM killer (raising one's own processes' score needs no rights) */
static void
mark_group (const gchar *group)
{
    g_autoptr (GArray) pids = group_pids (group);
    for (guint i = 0; i < pids->len; i++) {
        g_autofree gchar *path = g_strdup_printf ("%s/%d/oom_score_adj", proc, g_array_index (pids, gint, i));
        g_autofree gchar *now = read_file (path);
        if (now && g_ascii_strtoll (now, NULL, 10) >= APP_OOM_SCORE)
            continue;
        int fd = open (path, O_WRONLY | O_CLOEXEC);
        if (fd < 0)
            continue;
        g_autofree gchar *value = g_strdup_printf ("%d", APP_OOM_SCORE);
        if (write (fd, value, strlen (value)) < 0) {
            /* the process went away, or isn't ours */
        }
        close (fd);
    }
}

static void
mark_apps (void)
{
    g_autoptr (GPtrArray) apps = list_apps ();
    for (guint i = 0; i < apps->len; i++)
        mark_group (((App *) apps->pdata[i])->name);
}

static void
notify (const gchar *title, const gchar *body)
{
    if (!session)
        return;
    GVariantBuilder hints;
    g_variant_builder_init (&hints, G_VARIANT_TYPE ("a{sv}"));
    g_variant_builder_add (&hints, "{sv}", "urgency", g_variant_new_byte (2));
    g_dbus_connection_call (session, "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                            "org.freedesktop.Notifications", "Notify",
                            g_variant_new ("(susssasa{sv}i)", "Hoeen", 0, "dialog-warning-symbolic", title, body, NULL,
                                           &hints, -1),
                            NULL, G_DBUS_CALL_FLAGS_NONE, 5000, NULL, NULL, NULL);
}

/* a signal to every process of the app's group, through the session's systemd */
static void
send_signal (const gchar *group, gint sig)
{
    g_print ("hoeen-guardd: %s to %s\n", sig == SIGKILL ? "SIGKILL" : "SIGTERM", group);
    if (dry_run || !session)
        return;
    g_dbus_connection_call (session, "org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                            "org.freedesktop.systemd1.Manager", "KillUnit",
                            g_variant_new ("(ssi)", group, "all", sig), NULL, G_DBUS_CALL_FLAGS_NONE, 10000, NULL,
                            NULL, NULL);
}

static gboolean
look (gpointer unused)
{
    gint64 now = g_get_monotonic_time ();
    gdouble pressure, available;
    gboolean urgent = emergency (&pressure, &available);
    looks = urgent ? looks + 1 : 0;
    calm = urgent ? 0 : calm + 1;

    g_autoptr (GPtrArray) apps = list_apps ();
    g_autoptr (GHashTable) running = g_hash_table_new (g_str_hash, g_str_equal);
    for (guint i = 0; i < apps->len; i++)
        g_hash_table_add (running, ((App *) apps->pdata[i])->name);
    GHashTableIter iter;
    gpointer key, value;
    g_hash_table_iter_init (&iter, asked);
    while (g_hash_table_iter_next (&iter, &key, &value))
        if (!g_hash_table_contains (running, key))
            g_hash_table_iter_remove (&iter);

    if (looks < EMERGENCY_LOOKS) {
        /* calm for a while, nobody waiting to be killed: back to sleep until the kernel says otherwise */
        gboolean waiting = FALSE;
        g_hash_table_iter_init (&iter, asked);
        while (g_hash_table_iter_next (&iter, &key, &value))
            waiting |= !((Asked *) value)->killed;
        if (calm >= CALM_LOOKS && !waiting && look_source && !polling) {
            look_source = 0;
            return G_SOURCE_REMOVE;
        }
        return G_SOURCE_CONTINUE;
    }

    /* still pressed: an app asked before that hasn't quit is killed; otherwise, after a calm while, the largest app
       is asked (one asked or killed before and still listed isn't chosen again) */
    gboolean waiting = FALSE;
    g_hash_table_iter_init (&iter, asked);
    while (g_hash_table_iter_next (&iter, &key, &value)) {
        Asked *entry = value;
        if (!entry->killed && now - entry->asked >= KILL_AFTER * G_USEC_PER_SEC) {
            send_signal (key, SIGKILL);
            entry->asked = now;
            entry->killed = TRUE;
            last_action = now;
            return G_SOURCE_CONTINUE;
        }
        waiting |= !entry->killed;
    }
    if (waiting || now - last_action < CALM_AFTER * G_USEC_PER_SEC)
        return G_SOURCE_CONTINUE;
    const App *chosen = NULL;
    for (guint i = 0; i < apps->len && !chosen; i++)
        if (!g_hash_table_contains (asked, ((App *) apps->pdata[i])->name))
            chosen = apps->pdata[i];
    if (!chosen)
        return G_SOURCE_CONTINUE;
    g_autofree gchar *name = app_name (chosen->name);
    g_print ("hoeen-guardd: memory pressure %.0f %%, %.0f%% available: closing %s (%.1f GB)\n", pressure,
             available * 100, name, chosen->used / (gdouble) (1 << 30));
    send_signal (chosen->name, SIGTERM);
    Asked *entry = g_new0 (Asked, 1);
    entry->asked = now;
    g_hash_table_insert (asked, g_strdup (chosen->name), entry);
    last_action = now;
    g_autofree gchar *title = g_strdup_printf (words ("“%s” Was Closed", "„%s“ wurde beendet"), name);
    notify (title, words ("The memory was full. Hoeen closed the app that needed the most, so everything else keeps "
                          "running.",
                          "Der Arbeitsspeicher war voll. Hoeen hat die App mit dem größten Bedarf geschlossen, damit "
                          "alles andere weiterläuft."));
    return G_SOURCE_CONTINUE;
}

/* the kernel says memory is getting short: look every two seconds until it is calm again */
static void
wake (void)
{
    if (look_source)
        return;
    looks = calm = 0;
    mark_apps ();
    look_source = g_timeout_add_seconds (INTERVAL, look, NULL);
    look (NULL);
}

static gboolean
on_pressure (gint fd, GIOCondition condition, gpointer unused)
{
    if (condition & (G_IO_ERR | G_IO_NVAL)) {
        /* the cgroup went (the session ends): look on a timer from now on */
        g_printerr ("hoeen-guardd: the pressure trigger ended; looking every %d s\n", INTERVAL);
        polling = TRUE;
        if (!look_source)
            look_source = g_timeout_add_seconds (INTERVAL, look, NULL);
        return G_SOURCE_REMOVE;
    }
    wake ();
    return G_SOURCE_CONTINUE;
}

/* the kernel's trigger on memory pressure; FALSE where it has none (then it looks on a timer; also in tests, whose
   /proc is files) */
static gboolean
set_trigger (void)
{
    if (g_getenv ("HOEEN_GUARD_POLL") || *root) {
        g_printerr ("hoeen-guardd: no trigger asked for; looking every %d s\n", INTERVAL);
        return FALSE;
    }
    g_autofree gchar *path = g_build_filename (proc, "pressure", "memory", NULL);
    int fd = open (path, O_RDWR | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) {
        g_printerr ("hoeen-guardd: %s: %s; looking every %d s\n", path, g_strerror (errno), INTERVAL);
        return FALSE;
    }
    if (write (fd, TRIGGER, strlen (TRIGGER) + 1) < 0) {
        g_printerr ("hoeen-guardd: no pressure trigger (%s); looking every %d s\n", g_strerror (errno), INTERVAL);
        close (fd);
        return FALSE;
    }
    g_unix_fd_add (fd, G_IO_PRI | G_IO_ERR, on_pressure, NULL);
    return TRUE;
}

/* a new app: its processes marked for the kernel's OOM killer, once systemd has put them in its group */
static gboolean
mark_later (gpointer data)
{
    mark_group (data);
    return G_SOURCE_REMOVE;
}

static void
on_unit_new (GDBusConnection *connection, const gchar *sender, const gchar *path, const gchar *interface,
             const gchar *signal_name, GVariant *parameters, gpointer unused)
{
    const gchar *unit;
    g_variant_get (parameters, "(&s&o)", &unit, NULL);
    if (is_app_group (unit))
        g_timeout_add_seconds_full (G_PRIORITY_LOW, 1, mark_later, g_strdup (unit), g_free);
}

static void
watch_new_apps (void)
{
    g_dbus_connection_signal_subscribe (session, "org.freedesktop.systemd1", "org.freedesktop.systemd1.Manager",
                                        "UnitNew", "/org/freedesktop/systemd1", NULL, G_DBUS_SIGNAL_FLAGS_NONE,
                                        on_unit_new, NULL, NULL);
    /* systemd sends its signals only to who asked for them */
    g_dbus_connection_call (session, "org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                            "org.freedesktop.systemd1.Manager", "Subscribe", NULL, NULL, G_DBUS_CALL_FLAGS_NONE, -1,
                            NULL, NULL, NULL);
}

static int
status (void)
{
    gdouble pressure, available, swap_free;
    gboolean urgent = emergency (&pressure, &available);
    memory (&available, &swap_free);
    g_print ("memory pressure (full, avg10): %.1f %%   available: %.0f%%   swap free: %.0f%%   emergency: %s\n",
             pressure, available * 100, swap_free * 100, urgent ? "yes" : "no");
    g_autoptr (GPtrArray) apps = list_apps ();
    for (guint i = 0; i < apps->len && i < 8; i++) {
        const App *app = apps->pdata[i];
        g_autofree gchar *name = app_name (app->name);
        g_print ("%9.0f MB  %s  [%s]\n", app->used / (gdouble) (1 << 20), name, app->name);
    }
    return 0;
}

static gboolean
on_quit (gpointer unused)
{
    g_main_loop_quit (loop);
    return G_SOURCE_REMOVE;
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

    if (g_getenv ("HOEEN_GUARD_ROOT"))
        root = g_getenv ("HOEEN_GUARD_ROOT");
    guint uid = getuid ();
    cgroup = g_strdup_printf ("%s/sys/fs/cgroup/user.slice/user-%u.slice/user@%u.service", root, uid, uid);
    apps_dir = g_build_filename (cgroup, "app.slice", NULL);
    proc = g_strdup_printf ("%s/proc", root);

    for (int i = 1; i < argc; i++) {
        if (g_str_equal (argv[i], "--status"))
            return status ();
        if (g_str_equal (argv[i], "--dry-run"))
            dry_run = TRUE;
    }

    asked = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, g_free);
    session = g_bus_get_sync (G_BUS_TYPE_SESSION, NULL, NULL);
    loop = g_main_loop_new (NULL, FALSE);
    if (session)
        watch_new_apps ();
    mark_apps ();
    if (!set_trigger ()) {
        polling = TRUE;
        look_source = g_timeout_add_seconds (INTERVAL, look, NULL);
    }
    g_unix_signal_add (SIGTERM, on_quit, NULL);
    g_unix_signal_add (SIGINT, on_quit, NULL);
    g_main_loop_run (loop);
    return 0;
}
