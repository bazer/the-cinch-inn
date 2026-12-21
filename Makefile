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

install: bin/git-cinch
	@test -n "$(PREFIX)" || { echo 'Set PREFIX to a temporary directory.' >&2; exit 2; }
	install -Dm755 $< "$(PREFIX)/bin/git-cinch"

test: bin/git-cinch .tools/reference/git-inn
	python3 tests/cli.py

clean:
	rm -rf bin src/build build
