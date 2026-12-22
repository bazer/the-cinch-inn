# Install and remove Git Cinch 0.1.0

This experimental release targets x86-64 Linux. The release build runs
on Ubuntu 24.04 with glibc 2.39. It uses the system SQLite library, Git
at `/usr/bin/git`, Bash, GNU core utilities, GNU findutils, util-linux
and time zone data. On Ubuntu, install `git libsqlite3-0 libgcc-s1 bash
coreutils findutils util-linux tzdata`. Add `openssh-client` for SSH.
The binary runs independently of the Cinch compiler and Git Inn.

## Install the release

Use Bash and curl. Download the executable and third-party notices to
a new directory and check both before installation. Keep the notices
with the download. The checksums detect damaged files. The release and
checksums come from the same GitHub account.

```sh
(
  set -eu
  base=https://github.com/bazer/the-cinch-inn/releases/download/v0.1.0
  asset=git-cinch-v0.1.0-linux-x86_64
  work=$(mktemp -d)
  cd "$work"
  for file in "$asset" NOTICES.txt SHA256SUMS; do
    curl -fsSL --proto '=https' "$base/$file" -o "$file"
  done
  sha256sum --strict -c SHA256SUMS
  target="$HOME/.local/bin/git-cinch"
  if [[ -e "$target" || -L "$target" ]]; then
    echo "Inspect the existing $target before installing." >&2
    exit 1
  fi
  install -DTm755 -- "$asset" "$target"
  echo "Saved release files in $work"
)
```

Add the directory to the current shell's path and check the version.

```sh
export PATH="$HOME/.local/bin:$PATH"
command -v git-cinch
git cinch --version --details
git cinch help
```

The version starts with `git-cinch 0.1.0` and lists the compiler revision
and schema 5. If Git Inn is installed, check `git inn --version` too.
No Git aliases or shell startup files are modified. Load
[shell completions](completions.md) separately if desired.

## Build from source

Follow the [build instructions](../README.md#build-and-try-it) and run
`make install PREFIX="$HOME/.local"` from the repository. This copies
only `bin/git-cinch`. Choose an empty prefix if a different build is
already installed. Keep the build for `make uninstall`.

## Start a private pool

Use a fresh [private directory](pool-creation.md#pool-locations) on a
local filesystem and a trusted repository with a `main` branch. Choose
a pool location outside existing repositories and pools. Give each
working clone one manager. See [handoff limits](handoff.md) before
testing another client. Even a read can upgrade a recognized old
registry. [Back up the pool](schema.md#rehearse-a-restore) first.

```sh
umask 077
mkdir -p "$HOME/projects"
pool="$HOME/projects/example-pool"
git cinch --pool "$pool" pool create "$HOME/repos/example.git" 2 --repo example
git cinch --pool "$pool" doctor --json
git cinch --pool "$pool" instructions --repo example
```

Replace the example source with your own trusted repository. The default
[policy](policy.md) fetches on booking. For a self-contained trial
with a local bare remote, see the [booking demo](booking.md#try-it).

## Agent example

Give each worker a stable, unique session. The generated instructions
use `CODEX_THREAD_ID` or `GIT_INN_SESSION` when `--session` is absent.
Use the same session in every shell. Always wait for a claimed room and
use the path returned by the client.

```sh
worker=example-agent-1
(
  set -eu
  git cinch --pool "$pool" book "Update example tests" --repo example --session "$worker" --json
  room=$(git cinch --pool "$pool" room --session "$worker" --path)
  git -C "$room" status --short --branch
  git cinch --pool "$pool" resume --session "$worker" --json
)
```

If the booking response is lost, repeat the identical request. Create
a task branch, save the work and stop background jobs. From outside the
room, run `git cinch --pool "$pool" leave --session "$worker" --json`
and check for `free`.

On interruption, preserve the reservation, files and locks. Check
`git cinch --pool "$pool" doctor --json` and the working tree. Wait for
the previous Git process to exit and resolve the cause. Then run
`git cinch --pool "$pool" retry --session "$worker" --json` and verify
the original operation completed. See [recovery](recovery.md).

## Remove

Finish or recover outstanding bookings first. If you installed the
release, verify the path and remove just that executable.

```sh
command -v git-cinch
rm -- "$HOME/.local/bin/git-cinch"
```

For a source installation run `make uninstall PREFIX="$HOME/.local"`
in the original checkout. It compares the installed file with the local
build and stops if they differ. Unload optional completions in any shell
that sourced them. Leave pools, repositories, Git configuration and
`git-inn` in place. If Git Inn was installed, verify it with
`git inn --version`.
