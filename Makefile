.PHONY: bootstrap install constraints-check constraints-refresh dev test-postgres-smoke lint lint-fix format format-check type-check architecture-check pages-build pages-check package-check release-check hygiene-check audit clean docker-build docker-up docker-down docker-logs container-check demo-prepare check

ROOT_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
VENV ?= $(ROOT_DIR)/.venv
PYTHON_BOOTSTRAP ?= python3.14
PYTHON_PATCH := 3.14.7
PYTHON := $(VENV)/bin/python
RUFF := $(VENV)/bin/ruff
BANDIT := $(VENV)/bin/bandit
PIP_AUDIT := $(VENV)/bin/pip-audit
BUILD_CONSTRAINTS := $(ROOT_DIR)/constraints/python314-build.txt
RUNTIME_CONSTRAINTS := $(ROOT_DIR)/constraints/python314-runtime.txt
DEV_CONSTRAINTS := $(ROOT_DIR)/constraints/python314-dev.txt
RELEASE_TAG ?= v0.4.0-alpha.1
CHECK_PATHS := src migrations scripts

bootstrap:
	"$(PYTHON_BOOTSTRAP)" -c 'import sys; reference = tuple(int(part) for part in "$(PYTHON_PATCH)".split(".")); found = sys.version.split()[0]; assert sys.version_info[:2] == reference[:2], f"CPython {reference[0]}.{reference[1]} is required, found {found}"; sys.version_info[:3] == reference or print(f"warning: CI and the container use CPython $(PYTHON_PATCH); found {found}", file=sys.stderr)'
	"$(PYTHON_BOOTSTRAP)" -m venv "$(VENV)"
	"$(PYTHON)" -m pip install --constraint "$(BUILD_CONSTRAINTS)" --upgrade pip

install: bootstrap
	PIP_BUILD_CONSTRAINT="$(BUILD_CONSTRAINTS)" "$(PYTHON)" -m pip install --constraint "$(DEV_CONSTRAINTS)" -e ".[dev]"

constraints-check:
	"$(PYTHON)" scripts/check_constraints.py

constraints-refresh:
	"$(PYTHON)" scripts/refresh_constraints.py
	"$(PYTHON)" scripts/check_constraints.py

dev:
	"$(PYTHON)" -m uvicorn escalane.web.main:app --reload --port 8080 --no-access-log --no-proxy-headers

test-postgres-smoke:
	@test -n "$(TEST_POSTGRES_URL)" || { echo "TEST_POSTGRES_URL is required. It must name a disposable test database; DATABASE_URL is never used." >&2; exit 2; }
	@test -n "$(YELK_IP_ALLOWLIST)" || { echo "YELK_IP_ALLOWLIST is required for the PostgreSQL smoke test." >&2; exit 2; }
	@DATABASE_URL="$(TEST_POSTGRES_URL)" "$(PYTHON)" -m alembic upgrade head
	@DATABASE_URL="$(TEST_POSTGRES_URL)" "$(PYTHON)" -m alembic current --check-heads
	@DATABASE_URL="$(TEST_POSTGRES_URL)" "$(PYTHON)" -c 'import os; from psycopg import connect; url = os.environ["DATABASE_URL"].replace("+asyncpg", "").replace("+psycopg", "").replace("ssl=", "sslmode="); connection = connect(url); cursor = connection.cursor(); cursor.execute("SELECT to_regclass('"'"'public.alarm_event_outbox'"'"')"); assert cursor.fetchone()[0] == "alarm_event_outbox"; cursor.execute("INSERT INTO sites (id, name) VALUES ('"'"'postgres-smoke'"'"', '"'"'PostgreSQL smoke'"'"') RETURNING id"); assert cursor.fetchone()[0] == "postgres-smoke"; connection.rollback(); cursor.close(); connection.close()'

lint:
	"$(RUFF)" format --check $(CHECK_PATHS)
	"$(RUFF)" check $(CHECK_PATHS)

lint-fix:
	"$(RUFF)" format $(CHECK_PATHS)
	"$(RUFF)" check --fix $(CHECK_PATHS)

format:
	"$(RUFF)" format $(CHECK_PATHS)

format-check:
	"$(RUFF)" format --check $(CHECK_PATHS)

type-check:
	"$(PYTHON)" -m mypy src migrations scripts

architecture-check:
	"$(PYTHON)" scripts/check_architecture.py

pages-build:
	"$(PYTHON)" scripts/build_pages.py

pages-check:
	"$(PYTHON)" scripts/validate_pages.py build/pages

package-check:
	@set -e; package_dir="$$(mktemp -d "$${TMPDIR:-/tmp}/escalane-package.XXXXXX")" || exit 1; trap 'rm -rf "$$package_dir"' EXIT; \
		rm -rf "$(ROOT_DIR)/src/escalane.egg-info" "$(ROOT_DIR)/build/lib"; \
		if test -d "$(ROOT_DIR)/build"; then find "$(ROOT_DIR)/build" -maxdepth 1 -type d -name 'bdist.*' -exec rm -rf {} +; fi; \
		PIP_BUILD_CONSTRAINT="$(BUILD_CONSTRAINTS)" "$(PYTHON)" -m build --wheel --outdir "$$package_dir"; \
		"$(PYTHON)" scripts/validate_wheel.py "$$package_dir"/escalane-*.whl; \
		"$(PYTHON)" -m venv "$$package_dir/venv"; \
		"$$package_dir/venv/bin/python" -m pip install --constraint "$(BUILD_CONSTRAINTS)" --upgrade pip; \
		"$$package_dir/venv/bin/python" -m pip install --constraint "$(RUNTIME_CONSTRAINTS)" "$$package_dir"/escalane-*.whl; \
		env -i HOME="$$HOME" PATH="$$package_dir/venv/bin:/usr/bin:/bin" PYTHONPATH="" "$$package_dir/venv/bin/python" "$(ROOT_DIR)/scripts/validate_wheel.py" --installed --constraints "$(RUNTIME_CONSTRAINTS)"

release-check:
	"$(PYTHON)" scripts/validate_release.py --tag "$(RELEASE_TAG)"

hygiene-check:
	git ls-files --cached --others --exclude-standard -z | "$(PYTHON)" scripts/verify_public_hygiene.py --null

audit:
	"$(BANDIT)" -q -r -x src/escalane/web/i18n.py src/escalane
	"$(BANDIT)" -q -ll -r scripts
	"$(PIP_AUDIT)"

check: constraints-check format-check lint type-check architecture-check pages-build pages-check package-check hygiene-check audit

# Every line starts in the repository, wherever make was called from.
clean:
	@test -f "$(ROOT_DIR)/pyproject.toml" && test -d "$(ROOT_DIR)/src/escalane" || { echo "clean: $(ROOT_DIR) is not the Escalane repository." >&2; exit 2; }
	cd "$(ROOT_DIR)" && rm -rf .pytest_cache .ruff_cache .mypy_cache htmlcov coverage reports scratch tmp build dist src/escalane.egg-info
	cd "$(ROOT_DIR)" && find . -path ./.git -prune -o -type f -name .DS_Store -delete
	cd "$(ROOT_DIR)" && find . -path ./.git -prune -o -type d -name .venv -prune -o -type d -name venv -prune -o -type d -name __pycache__ -prune -exec rm -rf {} +

docker-build:
	docker compose --env-file .env -f deploy/docker-compose.yml build

docker-up:
	docker compose --env-file .env -f deploy/docker-compose.yml up -d

docker-down:
	docker compose --env-file .env -f deploy/docker-compose.yml down

docker-logs:
	docker compose --env-file .env -f deploy/docker-compose.yml logs -f

# Build first, or the check would pass for an older image. The tag is not escalane:local,
# because the next `make docker-up` would start the tested checkout as the real stack.
container-check:
	docker build --tag escalane:container-check "$(ROOT_DIR)"
	bash "$(ROOT_DIR)/scripts/smoke_container.sh" escalane:container-check

demo-prepare:
	"$(PYTHON)" scripts/demo_prepare.py
