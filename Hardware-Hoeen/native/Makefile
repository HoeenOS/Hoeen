# Hoeen's always-running session services in C (they were Python): GLib and GIO, which every GNOME process has loaded,
# so each costs about a megabyte. `make`, `make install DESTDIR=… LIBDIR=/usr/lib/hardware-hoeen`, `make check`.
CC ?= cc
CFLAGS ?= -O2 -g
CFLAGS += -std=gnu11 -Wall -Wextra -Wno-unused-parameter -Werror=implicit-function-declaration
LIBDIR ?= /usr/lib/hardware-hoeen
PROGRAMS = hoeen-guardd hoeen-network-profile hoeen-update-notify hoeen-batteryd hoeen-fand hoeen-rgbd

GIO = $(shell pkg-config --cflags --libs gio-unix-2.0)
NM = $(shell pkg-config --cflags --libs libnm json-glib-1.0)
JSON = $(shell pkg-config --cflags --libs gio-2.0 json-glib-1.0)

all: $(PROGRAMS)

hoeen-guardd: guardd.c
	$(CC) $(CFLAGS) $(CPPFLAGS) -o $@ $< $(GIO) $(LDFLAGS)

hoeen-network-profile: network-profile.c
	$(CC) $(CFLAGS) $(CPPFLAGS) -o $@ $< $(NM) $(LDFLAGS)

hoeen-update-notify: update-notify.c
	$(CC) $(CFLAGS) $(CPPFLAGS) -o $@ $< $(JSON) $(LDFLAGS)

hoeen-batteryd: batteryd.c
	$(CC) $(CFLAGS) $(CPPFLAGS) -o $@ $< $(shell pkg-config --cflags --libs gio-unix-2.0 json-glib-1.0) -lm $(LDFLAGS)

hoeen-fand: fand.c
	$(CC) $(CFLAGS) $(CPPFLAGS) -o $@ $< $(shell pkg-config --cflags --libs gio-unix-2.0 json-glib-1.0) -ldl -lm $(LDFLAGS)

hoeen-rgbd: rgbd.c
	$(CC) $(CFLAGS) $(CPPFLAGS) -o $@ $< $(shell pkg-config --cflags --libs gio-unix-2.0 json-glib-1.0) -lm $(LDFLAGS)

install: all
	install -Dm755 -t "$(DESTDIR)$(LIBDIR)" $(PROGRAMS)

check: all
	./tests/run.sh

clean:
	rm -f $(PROGRAMS)

.PHONY: all install check clean
