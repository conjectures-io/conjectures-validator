# Data flow: source theorem → reward

How data moves through the validator, what each stage consumes, what it produces, and which values
are load-bearing for trust. Every number here was computed from the pinned repository state at
`8432eac998110a563e03df65a28c117e97c8c142`; the commands are reproducible from `data/catalog.json`
and `../conjectures-tasks/{allowlist.json,tiers/**/*.json}`.

Companion documents: [`SUBNET.md`](SUBNET.md) for the service contract,
[`../SECURITY.md`](../SECURITY.md) for the isolation boundary.

## Status legend

Roughly half of this pipeline exists as code and half as specification. Every stage below is tagged:

| Tag | Meaning |
| --- | --- |
| **BUILT** | Implemented, with a file reference. Behaviour described is what the code does. |
| **SPEC** | Described in [`SUBNET.md`](SUBNET.md), no implementation. Behaviour described is intended. |
| **OPEN** | Neither implemented nor decided. Listed in `SUBNET.md` "Decisions still required". |

The cut is clean and worth stating plainly: **everything from the upstream theorem to the immutable
verifier report is BUILT. Everything that moves money or weights is SPEC or OPEN.** The only chain
code in the repository is `conjectures_subnet/chain.py` — 38 lines, two classes, read-only.

## Two trust domains

Data crosses one hard boundary, and the direction of crossing is what makes the design work.

| | Generation domain | Verification domain |
| --- | --- | --- |
| Runs | Offline, once per dependency pin | Per submission, in a fresh container |
| Input trust | Trusted (upstream Lean source, human audit) | **Hostile** (miner-controlled bytes) |
| Network | Available | None |
| Secrets present | None needed | **None permitted** — no payment keys, no wallet keys, no DB credentials |
| Output | Immutable task bundles + digests | One immutable report |

Everything expensive, human, and judgement-based happens on the left. The right side receives only
a read-only task directory, bounded proof bytes, and an expected digest, and returns a verdict.
`SUBNET.md:113` states the rule; `SECURITY.md` defines the enforcement.

## The whole flow

```mermaid
flowchart TD
    subgraph GEN["GENERATION DOMAIN — offline, trusted, once per pin"]
        FC["Formal Conjectures @ 8432eac9<br/>1188 files · 5190 declarations"]
        EX["CatalogExtractor.lean<br/>Lean environment introspection"]
        CAT["data/catalog.json<br/>5190 declaration records"]
        POL["production_policy_violations<br/>10 deny-by-default rules"]
        AUD["HUMAN AUDIT<br/>one shared tier · complete statements + variants"]
        PICK["task target policy<br/>275 active asserted picks"]
        SEL["select_task_declarations<br/>re-verifies every pick mechanically"]
        GT["generate_task<br/>fcTypeOfName% type splice"]
        VAL["target_validator<br/>compile · isDefEq · policy recheck"]
        BUN["conjectures-tasks/pool/TIER/TASK_ID/<br/>7 frozen files"]
        ALLOW["conjectures-tasks/allowlist.json<br/>550 bundle digests · default DENY"]
    end

    subgraph SVC["SERVICE DOMAIN — online, holds keys and money"]
        API["POST /v1/submissions<br/>SPEC"]
        PAY["payment watcher<br/>0.5 TAO finalized<br/>SPEC"]
        OBJ["object store<br/>proof bytes by digest<br/>SPEC"]
        DB["Postgres<br/>lifecycle · audit · outbox<br/>SPEC"]
        WORK["verification worker<br/>SPEC"]
        REV["reward gating<br/>optional manual review<br/>SPEC"]
        RE["reward_events<br/>SPEC"]
        WB["epoch worker<br/>UID 121 = 100%<br/>BUILT"]
        CHAIN["Subnet 66<br/>epochs + SetWeights"]
    end

    subgraph VER["VERIFICATION DOMAIN — hostile input, no secrets"]
        LOAD["load_task_bundle<br/>rehash · regenerate · compare"]
        SUB["load_submission<br/>bounded UTF-8 · sha256"]
        STAT["check_submission<br/>static hostile-input policy"]
        BC["build Challenge + task_inspector<br/>recheck hashes against live Lean"]
        CMP["Comparator<br/>build · export · compare · axioms · kernel replay"]
        REP["VerificationReport<br/>19 fields · immutable"]
    end

    FC --> EX --> CAT
    CAT --> POL --> SEL
    CAT --> AUD --> PICK --> SEL
    SEL --> GT --> VAL --> BUN --> ALLOW

    MINER["miner"] -->|"0.5 TAO"| PAY
    ALLOW -.->|"task_id + bundle digest<br/>published"| MINER
    MINER -->|"Main.lean + digest + payment ref"| API
    API --> OBJ
    API --> DB
    PAY --> DB
    DB -->|"outbox job"| WORK
    OBJ -->|"proof bytes"| WORK
    ALLOW -->|"expected_task_sha256"| WORK
    BUN -->|"read-only mount"| WORK

    WORK --> LOAD --> SUB --> STAT --> BC --> CMP --> REP
    REP -->|"report bytes"| OBJ
    REP -->|"verdict + reason_code"| DB
    DB --> REV --> RE
    CHAIN -->|"epoch"| WB -->|"100% treasury weight"| CHAIN

    classDef built fill:#0f5132,stroke:#0f5132,color:#fff
    classDef spec fill:#664d03,stroke:#664d03,color:#fff
    classDef open fill:#842029,stroke:#842029,color:#fff
    classDef ext fill:#41464b,stroke:#41464b,color:#fff
    class FC,EX,CAT,POL,AUD,PICK,SEL,GT,VAL,BUN,ALLOW,LOAD,SUB,STAT,BC,CMP,REP,WB built
    class API,PAY,OBJ,DB,WORK,REV,RE spec
    class MINER,CHAIN ext
```

---

# Stage by stage

## 1. Extraction — **BUILT**

`lean/CatalogExtractor.lean` → `data/catalog.json`

| | |
| --- | --- |
| **Primary source** | `vendor/formal-conjectures` at commit `8432eac9…`, a Lean 4 project |
| **Needs** | The pinned toolchain `leanprover/lean4:v4.27.0`, Mathlib `a3a10db0…`, a full compile |
| **Produces** | 5,201 declaration records over 1189 source files, plus `schema_version`, `repository_commit`, `lean_toolchain`, `mathlib_commit`, `extraction_duration_ms` |
| **Cost** | `extraction_duration_ms: 889692` — 14.8 minutes, once per pin |

The data does not come from parsing text. It comes from asking the compiled Lean environment about
each declaration, which is why fields like `depends_on_sorry` and `transitive_axioms` can be
trusted: they are the elaborator's answer, not a regex's guess.

**Trust-critical field produced here:**

- `type_hash` — SHA-256 over the declaration's elaborated type. This single value is the anchor for
  everything downstream. If the upstream statement changes by so much as an implicit binder, this
  changes, and every later stage notices.

Other fields consumed downstream: `category`, `classification`, `declaration_kind`, `is_prop`,
`depends_on_sorry`, `contains_sorry_in_type`, `contains_answer_annotation`, `formal_proof_kind`,
`formal_proof_link`, `transitive_axioms`, `module`, `source_path`, `theorem`, `type_pretty`.

## 2. Classification — **BUILT**

`verifier/classification.py` → the `classification` field, one of 11 `Classification` values.

This asks a shape question: *can a proof of this statement be checked mechanically without a human
deciding what the answer means?* The distribution over 3,267 declarations:

| Classification | Count | Usable as a paid task |
| --- | --- | --- |
| `DIRECT_PROP` | 2,605 | **yes** — statement is a closed proposition |
| `PROP_ANSWER_WRAPPER` | 306 | no — wraps an `answer` hole and requires an adapter |
| `POINTER_DECLARATION` | 211 | no — refers elsewhere |
| `GENERAL_VALUE_ANSWER` | 116 | no — needs an adapter |
| `NAT_ANSWER` | 20 | no for production — answer syntax |
| `UNSUPPORTED` | 8 | no |
| `DEFINITION_HOLE` | 1 | no |
| `BOOL_ANSWER`, `INT_ANSWER`, `FINITE_ANSWER`, `MULTIPLE_ANSWER_HOLES` | 0 each | — |

Only `DIRECT_PROP` survives into production. The reason is narrow and worth stating: for anything
with an answer hole, "correct" depends on what value the miner supplied, so acceptance would need a
policy about answers. `DIRECT_PROP` has no such freedom — either the proposition is proved or it is
not.

## 3. Curation — **BUILT** code, **HUMAN** input

This is the stage most people assume is automatic. It is not, and it is the most important stage in
the pipeline.

### The measured funnel

| Step | Rule | Remaining |
| --- | --- | --- |
| 0 | All declarations at the pinned commit | **5,190** |
| 1 | `category == "research open"` | **1,426** |
| 2 | `classification == DIRECT_PROP` | **1,274** |
| 3 | remaining exact-proposition safety rules | **1,274** |
| 4 | module under `ErdosProblems/` | **540** over 346 files |
| 5 | audited candidate selection | **176** targets from 154 files (151 Erdős over 132 files, 25 Green over 22) |
| 6 | active after dependency and semantic-fidelity retirements | **168** targets from 147 files (145 Erdős over 127 files, 23 Green over 20) |
| 7 | active after retiring settled or literature-solved targets | **162** targets from 141 files (142 Erdős over 124 files, 20 Green over 17) |
| 8 | active after maintainer-request withdrawals | **159** targets from 139 files (139 Erdős over 122 files, 20 Green over 17) |
| 9 | plus 50 reviewed Erdős targets admitted separately | **209** targets from 182 files (189 Erdős over 166 files, 20 Green over 17) |
| 10 | active after retiring a target under an active upstream correction | **208** targets from 181 files (189 Erdős over 165 files, 19 Green over 16) |
| 11 | September 8 review: six live withdrawals and 57 additions | **259** targets from 223 files (235 Erdős, 24 Green) |
| 12 | September 10: reinstate Erdős 96 with its original bounty age | **260** targets from 224 files (236 Erdős, 24 Green) |
| 13 | September 10: retire Green 44 for a prior external formalization | **259** targets from 223 files (236 Erdős, 23 Green) |
| 14 | September 21: admit 36 audited classical targets | **295** targets from 257 files (238 Erdős, 24 Green, 32 Wikipedia, 1 Millennium) |
| 15 | September 30: withdraw 18 open Green targets at author request; preserve solved entries | **277** targets from 242 files (238 Erdős, 6 Green, 32 Wikipedia, 1 Millennium) |
| 16 | October candidate, with the Lean 4.35 repin: retire 3 externally solved targets and 11 owner-accepted publication closures; hold 5 for review | **258** targets from 224 files (219 Erdős, 6 Green, 32 Wikipedia, 1 Millennium) |
| 17 | October candidate: admit 17 reviewed package-authored research targets (activation pending owner approval) | **275** targets from 226 files (219 Erdős, 6 Green, 32 Wikipedia, 1 Millennium, 17 research) |

The remaining exact-proposition checks currently remove nothing after the category and
classification filters. Those rules are defence in depth
against a future upstream revision, not live selection criteria — a useful thing to know before
anyone "optimises" them away, and a useful thing to re-measure after every pin bump, because the day
one of them starts firing is the day upstream changed something that matters.

### Retired theorems

`../conjectures-tasks/tiers/tier-1/retired-source-theorems.json` records source theorems and
canonical types that must not be offered again, committed by both `theorem` name **and**
`source_type_sha256` — so retiring survives a rename. An audited target may explicitly supersede a
prior theorem-name retirement; all remaining retirement entries are checked by name *or* type hash at
selection time.

### Held theorems

`../conjectures-tasks/tiers/tier-1/held-source-theorems.json` records targets withdrawn from admission
pending review — a statement or source discrepancy, or an unverified claim to resolve the exact
target. A hold is neither a solution nor a retirement, so it is a separate file with its own reason
codes (`HOLD_STATEMENT_SOURCE_DISCREPANCY`, `HOLD_UNVERIFIED_RESOLUTION_CLAIM`), its finding, and the
resolution required before re-admission. Selection refuses a held theorem by name or by any recorded
type hash, exactly like a retired one, and refuses to run at all if a theorem is both held and retired.

### Human picks, machine proves the pick is legal

The 275 active targets are explicitly recorded in one target file after source, statement,
prior-solution, and proof-claim review. The historical funnel below describes earlier snapshots;
its counts are not current catalog statistics. `select_task_declarations` then
refuses to accept any pick that is not simultaneously:

- present in the audited selection with matching `source_family`, `source_path`, and
  `source_problem_number`;
- present in the pinned catalog;
- passing all 10 production-eligibility rules;
- not retired by name and not retired by type hash;
- not held by name and not held by type hash;
- not a duplicate `type_hash` of an already-selected task;
- not under an excluded prefix.

Plus a floor: at least 219 selections must be Erdős tasks or the build fails. All four audit inputs must carry the same
`repository_commit` as the catalog, or the whole selection is rejected up front.

Why human judgement is unavoidable here: a source file can hold a parent statement, variants,
partial results, and restatements. The one active tier admits complete problems and only those
independently meaningful parts and variants that passed the semantic audit.

The audit record is not a rubber stamp either. Each selected entry carries `upstream_status`,
the family-specific `source_status`, `open_prs_touching_source`, `active_resolution_prs`, and
`feasibility_signals`. The selection audit pins the status source separately for the Erdős Problems
database and Green's Open Problems document. The file states its own limits:

> Plausibly attackable solver target; this is a comparative screen, not a claim that the conjecture
> is easy or guaranteed solvable.

## 4. Task generation — **BUILT**

`verifier/task_generator.py:213-346` → a bundle directory of exactly 7 files.

The central mechanism, and the thing that makes statement drift structurally impossible: the
generated `Challenge.lean` **never copies the statement text**. It asks Lean to splice the source
theorem's type in by name, via the custom elaborator `fcTypeOfName%` in `lean/TaskSupport.lean`.

A complete real bundle — `../conjectures-tasks/pool/tier-1/erdos-11-formalized/`:

```lean
-- Challenge.lean, 160 bytes, the entire task
import FormalConjectures.ErdosProblems.«11»
import TaskSupport

namespace Bounty

theorem target : fcTypeOfName% "Erdos11.erdos_11" := by
  sorry

end Bounty
```

The statement the miner must prove — never stored as text anywhere in the bundle:

```
∀ (n : ℕ), Odd n → 1 < n → ∃ k l, Squarefree k ∧ n = k + 2 ^ l
```

| File | Role |
| --- | --- |
| `Challenge.lean` | The task. Target theorem with `sorry`. |
| `SolutionHeader.lean.txt` | Prepended to the miner's proof — the imports and `namespace Bounty`. |
| `SolutionFooter.lean.txt` | Appended — `end Bounty`. |
| `manifest.json` | 25 fields; the task contract. |
| `source-metadata.json` | The catalog record for the source theorem, frozen. |
| `trusted-hashes.json` | Per-file SHA-256 of the 5 payload files. |
| `comparator-config.json` | What the Comparator must check. |

**Trust-critical manifest fields:**

| Field | Value in this bundle | Purpose |
| --- | --- | --- |
| `source_type_hash` | `sha256:7e9596e7…a19ea738` | The upstream statement's identity |
| `generated_target_type_hash` | `sha256:7e9596e7…a19ea738` | The generated target's identity — **must be equal in formalized mode** |
| `forbidden_dependencies` | `["Erdos11.erdos_11"]` | The proof may not cite the source theorem |
| `permitted_axioms` | `propext`, `Quot.sound`, `Classical.choice` | Whitelist; `sorryAx` is absent |
| `theorem_names` | `["Bounty.target"]` | What must be proved and exported |
| `production_eligible` | `true` | Gates the strict path |
| `task_mode` | `formalized` | The only mode |
| `timeout_seconds` | `14400` | Default wall-clock budget (four hours). The Hilbert 12 Λ-geometric and Borger–de Smit Q4 counterexample tasks receive 16 hours in production. |
| `max_submission_bytes` | `31457280` | Default size cap for newly generated tasks; existing tasks retain their published limit |
| `trusted_file_hashes` | 5 entries | Must equal `trusted-hashes.json` |

Generation writes to a temp directory, validates, then publishes with `os.replace`; it refuses to
overwrite an existing bundle.

Note: `TaskManifest.max_submission_bytes` falls back to `5_000_000` when the key is absent
(`models.py:207`), while the generator's default is now `30 * 1024 * 1024`.
Production task loading requires this field explicitly. Existing pool manifests keep their
committed values until republished; see `docs/SUBMISSION_BUNDLE.md` for rollout requirements.

## 5. Generation-time audit — **BUILT**

`verifier/workspace.py:350-407`, `target_validator`

Before a bundle is allowed to exist, the generated Challenge is compiled and inspected. The task is
rejected unless the source hash is unchanged, the generated target is `isDefEq` to the source type,
and for formalized mode: `source_category == "research open"`, `declaration_kind == "theorem"`,
`depends_on_sorry` is true, `has_formal_proof` is false, the target contains no `sorry`, and the
axiom sets match.

This is why the pool policy records `compiled_target_validation: true` — eligibility is asserted
against a real Lean compile, not against JSON.

## 6. Commitment — **BUILT**

`../conjectures-tasks/allowlist.json`, schema version 9, `default: "DENY"`, enforced by
`task_registry.py` `assert_bundle`.

275 `allowed_source_theorems` and 550 `allowed_task_bundles`. Each bundle entry pins `task_id`,
`source_path`, `theorems`, `target_type_sha256s`, and:

- `task_bundle_sha256` — the whole-bundle digest, e.g.
  `sha256:31687f89…c903ef7d`

The bundle digest is computed by `sha256_named_bytes` (`verifier/hashing.py`), which
**length-prefixes each filename and each content block** so bytes cannot be shuffled between files
to collide.

The `tier-1` policy additionally commits to a hash of every audit input, so the allowlist cannot be
combined with a tampered audit file:

| Commitment | Covers |
| --- | --- |
| `selection_audit_sha256` | the tier's selected human reviews |
| `retired_source_theorems_sha256` | every source-theorem retirement and every retired canonical type hash |
| `held_source_theorems_sha256` | every hold, its reason, finding and required resolution, and every held type hash |
| `task_targets_sha256` | the tier's exact targets and per-target reward identities |
| `task_groups_sha256` | the group policy (currently empty) |

The tier policy records its scope, exact target count, proof/refutation modes, and the
`stable-theorem-target-v1` reward rule. The one active tier has `multi_target_tasks: 0` and contains
all 275 active targets across five source families. The `research-targets` family is admitted
only for the 17 theorems in `ACTIVATED_RESEARCH_TARGETS`, which the version-2 decision matrix must
name exactly; every other research target stays staged.

**This file's integrity comes from being a hash-pinned file in an immutable image.** It should not
move into the database. A row is mutable by anything holding app credentials, and the attack it
enables is direct: add a task you already have a proof for.

---

## 7. Task publication — **SPEC**

The miner needs `task_id` and `task_bundle_sha256` to submit. Nothing publishes them yet; there is
no task-listing endpoint in the minimum API (`SUBNET.md:118-136`).

## 8. Payment — **SPEC**, with **OPEN** parameters

The miner transfers 0.5 TAO before submitting. The watcher confirms against *finalized* chain state,
checking recipient, asset, exact amount, sender policy, and uniqueness of the payment reference.

**Needs:** a chain transaction/extrinsic reference. **Produces:** a `payments` row — unique chain
reference, expected and observed sender and recipient, amount **as an integer in RAO**
(500,000,000 — never a float, `SUBNET.md:168`), asset and network, observed and finalized block,
confirmation state, linked submission, reconciliation timestamps.

The API must accept a payment *reference*, never a client-provided `paid: true`.

**OPEN:** which address receives the TAO, how many finalized blocks are required, and whether a
Lean-invalid proof consumes the payment or is refundable.

## 9. Submission intake — **SPEC**

`POST /v1/submissions`, idempotency key required.

**Needs from the miner:** idempotency key, authenticated identity, `task_id`, exact
`task_bundle_sha256`, payment reference, and the candidate `Main.lean`.

**Produces:** proof bytes in the object store keyed by content digest, plus one transaction writing
`artifacts`, `submissions`, and an outbox job.

**Write order matters and is not optional:** blob first, then the database transaction. A crash
between them leaves an orphan blob, which a reaper sweeps. Reversed, a crash leaves a paid
submission whose proof cannot be read.

The miner-supplied digest is a real gate — it must match an entry in the allowlist. A submission
naming a `task_bundle_sha256` that is not allowlisted must be refused before any Lean work happens.

Reusing an idempotency key with the same canonical request returns the original submission; reusing
it with different task, proof, miner, or payment data is a conflict.

## 10. Verification — **BUILT**

`verifier/verification.py` `verify()`, reached through
`verifier/service_adapter.py` `ProductionVerifierAdapter.verify_bytes`.

**Needs exactly four things**, and nothing else: a read-only task directory, the proof bytes, the
`expected_task_sha256`, and a fresh disposable workspace. No secrets, no network, no database.
`expected_task_sha256` is a **required** argument and is validated by `is_sha256`.

Ordered gates, each with a stable `reason_code`:

| # | Gate | Rejects with |
| --- | --- | --- |
| 1 | Bundle digest equals `expected_task_sha256` | `TASK_COMMITMENT_MISMATCH` |
| 2 | Task is production-eligible | `INELIGIBLE_TASK` |
| 3 | Dependency pins intact; FC commit matches manifest and checkout | `REPOSITORY_COMMIT_MISMATCH` |
| 4 | Per-file hashes match; payloads **regenerate byte-identically** | `TRUSTED_FILE_MODIFIED` |
| 5 | Proof is one regular non-symlink `.lean`, ≤ 30 MiB, valid UTF-8, no NUL | `SUBMISSION_TOO_LARGE`, `SUBMISSION_NOT_UTF8`, `SUBMISSION_POLICY_VIOLATION` |
| 6 | Static policy: no forbidden dependency, no attributes, no top-level `#` commands | `SUBMISSION_POLICY_VIOLATION` |
| 7 | Live Landlock ≥ ABI 4 + seccomp probe passes | `INSECURE_SANDBOX` |
| 8 | Challenge builds | `CHALLENGE_BUILD_FAILED` |
| 9 | Source hash **recomputed from live Lean** equals the frozen hash | `SOURCE_TYPE_CHANGED` |
| 10 | Target hash matches manifest and `isDefEq` holds | `STATEMENT_MISMATCH` |
| 11 | Comparator: build, decl-filtered export, compare, axiom check, kernel replay | `SOLUTION_BUILD_FAILED`, `STATEMENT_MISMATCH`, `UNPERMITTED_AXIOM`, `LEAN_KERNEL_REJECTED` |
| 12 | Deadline not exceeded | `TIMEOUT` |

Gates 9 and 10 are the subtle ones. The manifest's hashes are not merely trusted from disk — they
are **recomputed against the compiled Lean environment on every single submission**. A bundle that
was valid when generated but whose upstream statement has since shifted fails here rather than
silently verifying the wrong theorem.

Gate 4 is stronger than a hash check: `load_task_bundle` re-runs the pure generator and compares the
result byte-for-byte (`task_loader.py:495-503`).

**Produces** a `VerificationReport` — 19 fields, of which the trust-critical ones are:

| Field | Meaning |
| --- | --- |
| `task_bundle_sha256` | Which exact task |
| `submission_sha256` | Which exact bytes — `sha256_bytes(raw)`, `submission.py:58` |
| `accepted` | The verdict |
| `reason_code` | One of 30 stable strings, the public API contract |
| `stage` | Where it stopped |
| `sandbox_mode` | Must be `landrun+seccomp` to be a production result |
| `checks` | 14 named booleans |
| `permitted_axioms` | The 3 allowed axioms |
| `repository_commit` | Which pin decided this |

Bulk fields — `stdout_tail`, `stderr_tail`, `theorem_names`, `duration_ms`,
`comparator_exit_code`, `workspace_retained`, `schema_version` — are diagnostic. Workspace paths are
sanitised out of both tails before the report is built.

The authoritative verdict comes only from the Comparator. **A successful `lake build` is never an
accepted result** — the miner controls the proof file, and `lake build` alone would accept a file
that builds while proving something else, or proves the target via `sorryAx`. Acceptance requires
the exported statement to match and the kernel to replay the proof term.

`nanoda` — an independent second kernel — exists in the pins but is `enabled: false`.

## 11. Report persistence — **SPEC**

Report bytes to the object store under their digest; one `verification_runs` row: submission ID,
attempt number, task and proof digests, verifier version and **immutable container digest**, start
and finish timestamps, verdict, reason code, stage, report artifact digest, retry metadata.

"Artifact" and "proof bytes" are not different kinds of thing. An artifact is any immutable blob
stored under its content digest; this system has exactly two — the miner's proof and the verifier's
report. The `artifacts` table is an *index* (digest → object key, length, media type, retention
state); it holds no bytes.

The distinction that matters is **terminal policy rejection vs. retryable infrastructure failure**.
`CONFIGURATION_REASONS` (17 of the 30 codes) already encodes this: those are operator faults, and a
worker must retry them rather than burn the miner's submission. `exit_code_for` maps accepted → 0,
policy rejection → 1, configuration fault → 2.

## 12. Reward gating — **SPEC**

Lean-valid proofs hit the captured review policy. The flag `MANUAL_REWARD_REVIEW_ENABLED` is global,
but each submission **captures the effective value and policy version** when it reaches gating, so
flipping the live flag cannot retroactively change an in-flight submission.

Enabled → `MANUAL_REVIEW_PENDING`, reward worker must ignore it, only an audited approval releases
it. Disabled → straight to `REWARD_ELIGIBLE`, still recorded as an automatic policy decision.

`review_decisions` is append-only: corrections create a superseding row. Review may weigh novelty,
duplication, eligibility, or abuse — it may **not** rewrite the Lean verdict.

**OPEN:** what criteria may reject a Lean-valid proof, whether there is an appeal, and whether
review is configured globally, per task, or per submission.

## 13. Reward event — **IMPLEMENTED SCHEMA AND CHAIN RECONCILIATION**

`reward_events` records the submission, eligibility reason, actual integer payout amount,
dynamic-pricing policy version and inputs, destination, attempt state, and finalized chain
evidence. The live policy reads the finalized bounty-wallet balance, durable target ages, and the set of
targets without a successful reward claim. Each new target starts at 1/40 of uncommitted funds
(targets opened before V044 keep 1/20) and
reaches the 1/8 maximum linearly over 15 elapsed days. Acceptance stores the quote as the immutable
conditional amount-of-record, and later payout generation copies it without repricing.

The Discord notifier creates `PENDING` and sends the reviewed multisig call to both human signers.
The read-only payout watcher then derives state from runtime events: a matching
`StakeTransferred` on the best chain is `SUBMITTED`, the same event in a finalized block
is `CONFIRMED`, and a pre-finality reorganization returns it to `PENDING`. It pairs the transfer
event with that call's `StakeAdded` event because the former reports TAO-equivalent value while the
latter carries the exact Alpha amount frozen in `reward_events.amount_rao`.

### What the remaining bounty payout mechanism needs

| Required input | Status |
| --- | --- |
| Per-task value signal | **Implemented for payouts.** `bounty_tasks.opened_at` drives a linear 15-day ramp from the target's stored starting share (1/40 for new targets) to 1/8 of uncommitted funds; no subjective difficulty score is used |
| Payout proof-of-inclusion returned to the miner | **Implemented.** Owner responses carry the canonical event reference and finalized block |
| Automated bounty transfer and reconciliation | **Partial.** Transfer signing remains human multisig; best/finalized event reconciliation is automatic |

The payout rule is deterministic and its inputs are persisted. Subnet emissions are independent:
`emissions_worker` sends one 100% weight to treasury UID 121 after every observed epoch. Executing
the individual bounty transfer remains a human multisig operation; returning and maintaining its
proof-of-inclusion is automatic.

---

# Trust-critical value lineage

One chain of custody, from upstream Lean to the paid verdict. Each arrow is an equality that some
piece of code enforces.

```
Lean elaborated type of Erdos11.erdos_11
  │  CatalogExtractor.lean
  ▼
catalog.type_hash ─────────────── sha256:7e9596e7…a19ea738
  │  task_generator (formalized mode requires equality, task_generator.py:293)
  ▼
manifest.source_type_hash == manifest.generated_target_type_hash
  │  sha256_named_bytes over 7 length-prefixed files
  ▼
bundle.sha256 ─────────────────── sha256:31687f89…c903ef7d
  │  committed externally
  ▼
allowlist.allowed_task_bundles[].task_bundle_sha256
  │  passed in by the worker; required argument
  ▼
verify(expected_task_sha256=…) ── must equal recomputed bundle.sha256
  │  AND re-derived from live Lean per submission
  ▼
inspection.source_hash == manifest.source_type_hash     (gate 9)
inspection.target_hash == manifest.generated_target_type_hash, isDefEq  (gate 10)
  │
  ▼
VerificationReport.task_bundle_sha256 + .submission_sha256
```

The proof side is one hop: raw bytes → `sha256_bytes(raw)` → `Submission.sha256` →
`VerificationReport.submission_sha256` → object key. Store `raw`, never a re-encoded string; the
digest is over bytes, and a round trip through `str` risks a digest that no longer matches what was
verified. Because the key *is* the digest, `PUT` is idempotent, identical proofs deduplicate, and
re-hashing on read is a free integrity check.

---

# Known gaps

Ordered by how much they matter, not by where they appear above.

1. **Payout signing is not automated.** Approval creates the idempotent payout instruction and
   notifies both signers. They still submit the multisig call; reconciliation after that is driven
   automatically from best and finalized chain events.
2. **No task publication path.** Miners cannot discover `task_id` + digest, so no submission can be
   well-formed. This blocks the whole right-hand side.
3. **Group tasks commit only the primary target hash.** `task_generator.py:495` sets
   `generated_target_type_hash` from `generated_hashes[0]`, so a multi-source task would not commit
   its secondary targets. Currently latent: `../conjectures-tasks/tiers/tier-1/task-groups.json` has 0 groups and
   `tier_policies.tier-1.multi_target_tasks` is 0. Closing it needs a manifest schema bump.
4. **`nanoda` is pinned but disabled.** The second independent kernel is one config flag away and is
   the cheapest available increase in kernel-level assurance.
5. **8 of 10 production-policy rules currently select nothing.** Correct as defence in depth, but
   re-measure the funnel after every pin bump — one of them firing means upstream changed something
   that matters.
6. **No database, object store, event history, or queue.** Everything in stages 7–13 marked SPEC.

# Reproducing the numbers

Every count above comes from `data/catalog.json` and
`../conjectures-tasks/{allowlist.json,tiers/**/*.json}` at the pinned commit. The funnel
is `category == "research open"` then `classification == "DIRECT_PROP"`, then the remaining
`production_policy_violations` rules from `verifier/task_policy.py:53-82`, then the prefix and
audit-set intersections. Set membership for retirement is by `theorem` **or** `source_type_sha256`.
