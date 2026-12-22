# Complete commands in your shell

Run `make` and put the directory containing `git-cinch` on your `PATH`.
Use a trusted checkout. Keep the files in [completions](../completions)
together. The following examples load completions for this shell only,
from the root of that checkout.

| Shell | Before loading | Run |
| --- | --- | --- |
| Bash | Load Bash completion and Git's completion script | `source ./completions/git-cinch.bash` |
| Zsh | Run `autoload -Uz compinit && compinit` | `source ./completions/git-cinch.zsh` |
| Fish | Use Fish 3.5 or later | `source ./completions/git-cinch.fish` |

Try typing `git cinch room --pa` and pressing Tab. The result should
end in `--path`. Type `git-cinch pool set-sync on` and press Tab to
complete `on-book`. Git's normal completion stays available.

The [shared helper](../completions/candidates.bash) needs Bash 4 or
later, including for Zsh and Fish. It suggests static command names,
flags and fixed values. It receives completed arguments on standard
input and never runs the pool client. It cannot suggest private
repository names, paths, session names or branch tips.

## Enter a booked room in Bash

The optional [cinch-cd function](../completions/cinch-cd.bash) runs
`git cinch room --path` and changes the working directory on success.
It uses your existing booking. To try it in a disposable pool with an
active booking for `alice`, run the following from the checkout.

```bash
source ./completions/cinch-cd.bash
cinch-cd --pool "$pool" --session alice
```

## Verify

Run `make test-completions` with all three shells, Git's Bash completion
and util-linux `script`. Set `GIT_COMPLETION` if the stock script is
outside `/usr/share/bash-completion/completions/git`. The tests compare
the static options with `git-cinch help commands`, send real Tab keys
in Bash and Zsh and ask Fish for completions with `complete -C`.
They also test `cinch-cd` with two sessions and an independent local pool.
