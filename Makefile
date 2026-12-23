.PHONY: all toolchain toolchain-dev toolchain-release test install clean
.DELETE_ON_ERROR:

all: bin/git-cinch

toolchain: .tools/cinch

toolchain-dev toolchain-release:
	./scripts/toolchain.sh $(@:toolchain-%=%)

.tools/cinch: scripts/toolchain.sh
	./scripts/toolchain.sh

.tools/reference/git-inn: scripts/reference.sh
	./scripts/reference.sh

native := bin/linux.o bin/sqlite.o bin/terminal.o
# A removed import disappears from wildcard results. Track its directory too.
module_dirs := $(addprefix src/,platform storage domain cli booking pool terminal)
application := src/main.cinch src/create.cinch $(module_dirs) \
	$(wildcard $(addsuffix /*.cinch,$(module_dirs)))

bin/%.o: src/native/%.c Makefile
	mkdir -p bin
	$(CC) -std=c11 -Wall -Wextra -Werror -c $< -o $@

# Import the same mark predicate directly, without the named Unicode tables.
src/build/width.cinch: .tools/cinch Makefile
	mkdir -p $(@D)
	sed 's|^import data/unicode (unicode-is-mark-code)$$|import data/unicode/kernel (unicode-is-mark-code)|' \
		".tools/$$(readlink .tools/cinch | cut -d/ -f1)/packages/terminal-ui/src/terminal-ui/width.cinch" > $@

client_inputs := $(application) $(native) .tools/cinch src/build/width.cinch Makefile
.PHONY: client-inputs
client-inputs: $(client_inputs)

bin/git-cinch: $(client_inputs)
	mkdir -p bin
	.tools/cinch build --deny-todo src/main.cinch $(addprefix --native-object ,$(native)) \
		--native-object "$$($(CC) -print-file-name=libsqlite3.so)" -o $@
	test -x $@ && touch $@

.PHONY: uninstall package test-release
export PREFIX TAG
install: bin/git-cinch
	@test -n "$$PREFIX" || { echo 'Set PREFIX to the installation directory.' >&2; exit 2; }
	install -DTm755 -- "$<" "$$PREFIX/bin/git-cinch"

uninstall:
	@test -n "$$PREFIX" || { echo 'Set PREFIX to the installation directory.' >&2; exit 2; }
	@cmp -s -- bin/git-cinch "$$PREFIX/bin/git-cinch" || { echo 'Installed binary differs or is missing.' >&2; exit 1; }
	rm -- "$$PREFIX/bin/git-cinch"

package: bin/git-cinch
	bash scripts/package.sh "$$TAG"

test-release: package .tools/reference/git-inn
	python3 tests/release.py

test: verify probes compare test-recovery test-pools test-schema test-handoff test-sync
	python3 tests/cli.py

.PHONY: test-fast
test-fast: test-recovery test-domain
	python3 tests/cli.py CliTest

.PHONY: test-cli test-completions test-reference
test-reference: .tools/reference/git-inn bin/pause.so
	python3 comparison/ci_tests.py 0 1 --reference

test-cli: bin/git-cinch .tools/reference/git-inn
	python3 tests/cli.py

test-completions: bin/git-cinch
	bash tests/completions.sh

.PHONY: test-ssh
test-ssh: bin/git-cinch .tools/reference/git-inn
	bash tests/ssh.sh

.PHONY: test-recovery
test-recovery: bin/git-cinch bin/pause.so
	python3 comparison/test_recovery.py

.PHONY: test-pools
pool-suites := pool-setup pool-maintenance pool-sources pool-transport
.PHONY: $(pool-suites)
test-pools: $(pool-suites)
$(pool-suites): bin/git-cinch bin/pause.so .tools/reference/git-inn

pool-setup:
	python3 comparison/test_selection.py
	python3 comparison/test_expand.py
	python3 comparison/test_register.py
	python3 comparison/test_policy.py
	python3 comparison/test_import.py

pool-maintenance:
	python3 comparison/test_maintenance.py
	python3 comparison/test_removal.py
	python3 comparison/test_approval.py

pool-sources:
	python3 comparison/test_discovery.py
	python3 comparison/test_locations.py
	python3 comparison/test_room_address.py
	python3 comparison/test_local_sources.py

pool-transport:
	python3 comparison/test_transport.py

.PHONY: test-schema
test-schema: bin/git-cinch bin/pause.so .tools/reference/git-inn
	python3 comparison/test_schema.py
	python3 comparison/test_schema_pool.py

.PHONY: test-handoff
test-handoff: bin/git-cinch .tools/reference/git-inn
	python3 comparison/test_handoff.py

.PHONY: test-sync
test-sync: bin/git-cinch .tools/reference/git-inn
	python3 comparison/test_sync.py
	python3 comparison/test_fetch_race.py

# This library is only loaded by the process-death tests.
bin/pause.so: tests/pause.c Makefile
	mkdir -p bin
	$(CC) -std=c11 -O2 -Wall -Wextra -Werror -fPIC -shared $< -ldl -o $@

.PHONY: verify verify-proofs
verify: verify-proofs verify-concurrency

verify-proofs: test-domain
	.tools/cinch check --deny-todo src/phase-codec.cinch
	python3 tests/proofs.py

.PHONY: verify-concurrency
MODEL_TESTS ?= tests/concurrency.py
verify-concurrency: .tools/cinch
	.tools/cinch check --deny-todo src/concurrency.cinch
	python3 $(MODEL_TESTS)

.PHONY: test-domain
test-domain: bin/domain-tests
	./bin/domain-tests

bin/domain-tests: src/domain-tests.cinch src/domain $(wildcard src/domain/*.cinch) .tools/cinch Makefile
	mkdir -p bin
	.tools/cinch build --deny-todo $< -o $@
	test -x $@ && touch $@

clean:
	rm -rf bin src/build probes/build build

.PHONY: probes
bin/probe: probes/platform.cinch probes/native.c .tools/cinch Makefile
	mkdir -p bin
	$(CC) -std=c11 -Wall -Wextra -Werror -c probes/native.c -o bin/native.o
	.tools/cinch build --deny-todo $< --native-object bin/native.o \
		--native-object "$$($(CC) -print-file-name=libsqlite3.so)" -o $@
	test -x $@ && touch $@

probes: bin/probe
	.tools/cinch check --deny-todo probes/model.cinch
	.tools/cinch model inspect probes/model.cinch LockProbe --json --model-fail-on-capped
	python3 tests/probes.py

.PHONY: compare compare-lifecycle compare-commands compare-views
compare: compare-commands compare-views

compare-commands: compare-lifecycle
	python3 comparison/test_compare.py
	python3 comparison/test_bench.py
	python3 comparison/test_compile.py
	python3 comparison/test_results.py
	python3 comparison/test_help.py
	python3 comparison/test_public.py
	python3 comparison/test_create.py
	python3 comparison/test_booking.py
	python3 comparison/test_booking_terminal.py
	python3 comparison/test_pool_terminal.py

compare-views: bin/git-cinch .tools/reference/git-inn
	python3 comparison/test_views.py
	python3 comparison/test_tables.py
	python3 comparison/test_watch.py
	python3 comparison/test_diagnostics.py

compare-lifecycle: bin/git-cinch .tools/reference/git-inn
	python3 comparison/compare.py ./bin/git-cinch --history
