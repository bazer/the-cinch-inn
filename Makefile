.PHONY: all toolchain test install clean
.DELETE_ON_ERROR:

all: bin/git-cinch

toolchain: .tools/cinch

.tools/cinch: scripts/toolchain.sh
	./scripts/toolchain.sh

.tools/reference/git-inn: scripts/reference.sh
	./scripts/reference.sh

bin/git-cinch: src/main.cinch .tools/cinch Makefile
	mkdir -p bin
	.tools/cinch build --deny-todo src/main.cinch -o $@
	test -x $@ && touch $@

install: bin/git-cinch
	@test -n "$(PREFIX)" || { echo 'Set PREFIX to a temporary directory.' >&2; exit 2; }
	install -Dm755 $< "$(PREFIX)/bin/git-cinch"

test: bin/git-cinch .tools/reference/git-inn probes
	python3 tests/cli.py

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
