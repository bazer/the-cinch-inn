# Third-party notices

The command and option wording in [the CLI catalog](src/cli/catalog.cinch),
[GitHub address handling](src/platform/github.cinch), [room tests](comparison/test_room_address.py),
[shell completions](completions), [shell tests](tests/completions.sh),
[completion checks](tests/completions.py), [schema definitions](src/storage/layout.cinch),
[upgrade SQL](src/storage/upgrade.cinch), [migration fixtures](comparison/test_schema.py)
and [pool upgrade tests](comparison/test_schema_pool.py) are adapted from [The Git Inn 0.8.0](https://github.com/bazer/the-git-inn/tree/v0.8.0).
Its license follows.

```text
MIT License

Copyright (c) 2026 Sebastian Öberg

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Cinch and Unicode tables

The executable links the [Cinch](https://github.com/iand675/cinch/tree/65ea4eeaa34be0b5844f7129146261ee3b74182a)
runtime, standard library and terminal width implementation. The release
includes the [Apache 2.0 license with LLVM exceptions](https://github.com/iand675/cinch/blob/65ea4eeaa34be0b5844f7129146261ee3b74182a/LICENSE)
and the [notice for the Go Unicode tables](https://github.com/iand675/cinch/blob/65ea4eeaa34be0b5844f7129146261ee3b74182a/tooling/data/unicode17-BSD-LICENSE.txt)
in `NOTICES.txt`.

## Rust

The Cinch runtime uses the [Rust standard library](https://github.com/rust-lang/rust/tree/main/library),
distributed under the [MIT license](https://github.com/rust-lang/rust/blob/main/LICENSE-MIT)
or Apache 2.0. The MIT terms above also apply to this component with the
following credits.

```text
Copyright 2006-2009 Graydon Hoare
Copyright 2009-2012 Mozilla Foundation
Copyright 2012-2025 The Rust Project Developers (https://thanks.rust-lang.org)
```
