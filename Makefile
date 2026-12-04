PYTHON ?= python3
PYTEST ?= pytest
CALIBRE_CUSTOMIZE ?= /Applications/calibre.app/Contents/MacOS/calibre-customize
CALIBRE_DEBUG ?= /Applications/calibre.app/Contents/MacOS/calibre-debug
DIST_ZIP := dist/calibre-crosspoint-sync.zip

.PHONY: all build install test verify-calibre clean

all: test build

build:
	$(PYTHON) scripts/build_zip.py

install: build
	$(CALIBRE_CUSTOMIZE) -a $(DIST_ZIP)

test:
	PYTHONPATH=. $(PYTEST) -v

verify-calibre: build
	$(CALIBRE_DEBUG) -c "import importlib; from calibre.customize.ui import load_plugin; p = load_plugin('$(DIST_ZIP)'); mod_name, cls_name = p.actual_plugin.split(':'); cls = getattr(importlib.import_module(mod_name), cls_name); from calibre_plugins.crosspoint_sync import config; print('Verified:', p.name, p.version, cls.__name__, config.ConfigWidget.__name__)"

clean:
	rm -rf dist build .pytest_cache
	find . -type d -name __pycache__ -exec rm -rf {} +
