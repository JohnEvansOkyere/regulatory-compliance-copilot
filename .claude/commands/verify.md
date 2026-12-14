---
description: Run the definition-of-done gate and report real results only
---

Run `make check`. If the active milestone in `docs/PROGRESS.md` includes integration tests and Docker is available, also run `make up` then `make test-integration`.

Report each command's exact pass/fail counts. For failures, quote the relevant lines and propose a fix, but don't apply it unless I asked you to fix things. Never describe a test as passing unless you ran it in this session.
