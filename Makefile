PYTHON ?= python3
BIN := .venv/bin
NEEDS := backend/requirements.lock backend/pyproject.toml frontend/package-lock.json

.PHONY: setup dev build test run update install-update restart stop

setup:
	cd backend && $(PYTHON) -c 'import sys; sys.exit(sys.version_info < (3, 12) and "Python 3.12 or newer is needed.")'
	cd backend && $(PYTHON) -m venv .venv
	cd backend && $(BIN)/pip install --quiet --require-hashes -r requirements.lock
	cd backend && $(BIN)/pip install --quiet --no-deps -e .
	cd frontend && npm ci --no-fund
	@cat $(NEEDS) > backend/.venv/installed

build:
	cd frontend && npm run build

test:
	cd backend && $(BIN)/python -m pytest

run:
	@test -f backend/static/index.html || $(MAKE) build
	cd backend && $(BIN)/drive-auditor serve

# Get the newest version and switch to it. If anything here fails, the version that's running stays as it is.
update:
	git pull --ff-only
	@$(MAKE) --no-print-directory install-update

install-update:
	@cat $(NEEDS) | cmp -s - backend/.venv/installed || $(MAKE) --no-print-directory setup
	cd frontend && npm run build -- --outDir ../backend/static.new
	@$(MAKE) --no-print-directory restart

restart:
	cd backend && $(BIN)/drive-auditor restart

stop:
	cd backend && $(BIN)/drive-auditor stop

# Live reload while working on the page: http://127.0.0.1:5173
dev:
	@trap 'kill 0' EXIT; (cd backend && $(BIN)/drive-auditor serve --no-browser) & cd frontend && npm run dev
