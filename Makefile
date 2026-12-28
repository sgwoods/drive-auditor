PYTHON ?= python3
BIN := .venv/bin

.PHONY: setup dev build test run

setup:
	cd backend && $(PYTHON) -c 'import sys; sys.exit(sys.version_info < (3, 12) and "Python 3.12 or newer is needed.")'
	cd backend && $(PYTHON) -m venv .venv
	cd backend && $(BIN)/pip install --quiet --require-hashes -r requirements.lock
	cd backend && $(BIN)/pip install --quiet --no-deps -e .
	cd frontend && npm ci --no-fund

build:
	cd frontend && npm run build

test:
	cd backend && $(BIN)/python -m pytest

run:
	@test -f backend/static/index.html || $(MAKE) build
	cd backend && $(BIN)/drive-auditor serve

# Live reload while working on the page: http://127.0.0.1:5173
dev:
	@trap 'kill 0' EXIT; (cd backend && $(BIN)/drive-auditor serve --no-browser) & cd frontend && npm run dev
