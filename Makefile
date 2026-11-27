PREFIX ?= $(HOME)/.local
SIZES = 16 24 32 48 64 128 256

all:
	@echo "make install    copies shelf, its icon and a menu entry under $(PREFIX)"
	@echo "make uninstall  removes them again (your library in ~/.local/share/shelf stays)"
	@echo "make check      runs the tests"

install:
	install -Dm755 shelf $(PREFIX)/bin/shelf
	for s in $(SIZES); do \
		install -d $(PREFIX)/share/icons/hicolor/$${s}x$${s}/apps; \
		./shelf --icon $(PREFIX)/share/icons/hicolor/$${s}x$${s}/apps/shelf.png $$s; \
	done
	install -Dm644 shelf.desktop $(PREFIX)/share/applications/shelf.desktop

uninstall:
	rm -f $(PREFIX)/bin/shelf $(PREFIX)/share/applications/shelf.desktop
	for s in $(SIZES); do rm -f $(PREFIX)/share/icons/hicolor/$${s}x$${s}/apps/shelf.png; done

check:
	python3 tests/shelf_test.py

.PHONY: all install uninstall check
