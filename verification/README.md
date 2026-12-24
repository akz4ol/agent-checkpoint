# When Agent Checkpoint can reuse evidence

The merged verifier agreed with the AnTT model on all 31 decisions observed
in the regression suite. One especially useful case is a failed verification
followed by a file revert. Even if the original digest matches again, the
newer failure prevents reuse of that earlier pass.

## What was checked

[Policy.antt](src/Policy.antt) imports the exact [Rattle contract](rattle/specs/Lib.antt)
through the Kernel symlink. The proof works for arbitrary finite histories in
reverse append order. The timestamps do not order the evidence.

- **Issuing evidence** requires usable inputs, passing checks and equal
  fingerprints at both observations. A restart or empty claim cannot borrow
  prior references. Without an attempt, a task target suffices.
- **Auditing evidence** requires eligible, readable inputs. Skip unrelated
  tasks and completion markers. The first remaining entry must be a VERIFIED
  record attributed to verify.py with a matching fingerprint. An entry with
  missing evidence, a different author or a different status blocks fallback.
- **Recovery** is possible after a new valid claim and matching verification.

The two equivalences are `issue-exact` and `audit-exact`. The latter uses
`exact`, an induction relating the Rattle row scan to a proposition over events.
Six additional lemmas isolate task scope, completion, failure after revert,
changed inputs, new claims and recovery.

## Comparison

| Check | Result |
|---|---|
| Current 18 tests on [pre-fix verifier](https://github.com/akz4ol/agent-checkpoint/tree/e323ec0e3a6eafeaef09b11e2b0cbbf00023c34e) | 3 passed, 15 failed |
| Same tests on [merged verifier](https://github.com/akz4ol/agent-checkpoint/tree/961760caa8296f8d05f18159c550f1bcc986669c) | 18 passed |
| Decisions from 16 tests | 18 verification runs and 13 audits matched |
| Additional audits | 121 of 121 matched |
| AnTT | 25 model and proof declarations plus 152 observations, zero holes or rejections |
| Rust-compatible executable bodies | 152 matches |

[Per-test results](regressions.csv) and [individual decisions](comparison.csv)
count different things. One test can trigger multiple checks. The installer
and the explicit verification exemption exercise no evidence decision.
A successful no-log run can issue a result without persisting it. The next
audit still fails until the verifier records a fresh result.

[compare.py](compare.py) runs the original unittest cases, captures the
CLI task verdict and two direct Python calls, and constructs an equality for
each. It uses the production parsers and stub checker, independently assembles
the fixture fingerprint payload and maps matching and differing keys to 1
and 2. For additional coverage it calls the actual Python auditor on each
ordered pair of 11 event variants over a previously valid receipt.

## Scope

The formal argument assumes the log and verifier attribution are trusted.
It treats fingerprints as equality keys and readiness and check outcomes as
inputs. It does not establish log authenticity, Python or parser correctness,
or atomic file reads. Comparing snapshots cannot detect a transient change
that is undone between reads. A task marked verify-none is exempt.

AnTT checked the specification. The Rust smoke test strips contracts from
[lib.rt](rattle/src/lib.rt). Native Rattle verification of this implementation
requires a separate successful Bazel build on x86-64 Linux with AVX2.

## GitHub Actions

[AnTT](../.github/workflows/antt.yml) runs on pull requests to main and pushes
to main. It compares fresh observations with the checked-in table and checks
the proof without using the AnTT cache. If a policy change affects the table,
review each difference before updating it.

[Rattle](../.github/workflows/rattle.yml) runs on changes to the crate, bootstrap
script or compiler workflow in a pull request. Both workflows also support
manual runs. The Linux build caches compiler binaries by upstream revision and
bootstrap script hash. A retry of the same run can reuse partial stage 1 work.
The final two compiler stages must match byte for byte before the compiler is
cached. The proof target runs even on a compiler cache hit.

## Reproduction

From this checkout's root, with Python 3, rustup, rustc and a C compiler:

```sh
git clone https://github.com/anthropics/rattle.git rattle-src
git -C rattle-src checkout --detach 3237c1496bb7566637d2bacf51c67d8c984d4e56
(cd rattle-src/antt && cargo build --locked -p antt)
ANTT="$PWD/rattle-src/antt/target/debug/antt" python3 verification/compare.py
```

To repeat the historical comparison with the same tests:

```sh
old=$(mktemp -d)
git archive e323ec0 verify.py install.sh | tar -x -C "$old"
cp -R tests "$old"
(cd "$old" && python3 -m unittest discover -s tests -v)
```

For the native compiler check, use the pinned checkout above on supported
Linux with Bazelisk and the upstream build dependencies:

```sh
(cd rattle-src/antt && rustup target add x86_64-unknown-linux-musl)
(cd rattle-src/rattle && ./bootstrap.sh)
(cd verification/rattle && bazel build --jobs=2 --define checked=off //:checkpoint)
```

The flag disables reuse of precomputed proof archives. The proved library
rule retains its default verification requirement.
