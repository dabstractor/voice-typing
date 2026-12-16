# Research: T11b hints path — coverage census, gaps, reproduced defect (VERIFIED at HEAD)

**Status:** Verified against live `voice_typing/prompt_engine.py`, `recorder_host.py`, `daemon.py`, the hint
tests in `tests/test_prompt_engine.py` / `tests/test_daemon_vocab.py`, and `architecture/t11_coverage_matrix.md`.
The rolling-path defect was REPRODUCED on the suite's own fakes (throwaway probe, no files written).
Load-bearing source for `P1M1T3S1/PRP.md`.

## 1. The hint path (code, with lines)

- Daemon `_start_probed` (daemon.py:3781-3838): `kw["hotwords"] = vocab_hints` built CONDITIONALLY (:3796-3805,
  only when `hints_total > 0 and vocab_hints`); the ack's `hotwords_state/applied/omitted` mirror into `_VocabSession`
  (:3816-3831) whose `rules` are handed to `stream.correction_rules` (:3040-3043) **regardless of state**.
- Host `set_prompt` → `("prime", {token, generation, text, hotwords: list(hotwords) if hotwords else None})`
  (recorder_host.py:577-578); ack mapping :609-611.
- Child handler (recorder_host.py:1576-1673): `hotwords` validated `list[str]` (non-str members filtered; a non-list
  → None) :1603-1605; installs on EVERY `_prompt_targets` executor with `kw={"hotwords": hints}` only when hints is
  not None :1627-1628; **counts are SUMS across lanes**, state = `applied` if any lane applied else `unavailable` if
  any unavailable else `none` :1640-1673; the except path logs the TYPE NAME only :1644-1647.
- Executor (`prompt_engine.py`): `_HINT_TOKEN_CAP = 96` (:196, "leaves >=127 of the 223-token window");
  `_supports_hotwords` :270 (name OR VAR_KEYWORD); `_fit_hotwords` :290-306 — `room = max(0, min(96, budget) -
  seed_tokens)`, hints fit IN ORDER (own first), returns `(applied, omitted_count)`; `_install_hotwords` :606-625
  (counts/state only in logs); `install_initial_prompt(text, *, hotwords=None)` :474 (tokenizer access :522-527;
  fit primitive `fit_initial_prompt` :567-571); **`set_prompt` :458-473 — `trim_prompt` WORD cap only** (`_PROMPT_
  TOKEN_CAP = 200` words :57); `prompt_token_budget` = `ml//2 - 1` = 223 (:199-213).

## 2. Coverage census — the five contract properties vs the existing assertions

| # | Contract property | Existing pin | Verdict |
|---|---|---|---|
| 1 | bounded hints on BOTH lanes | `test_hints_on_both_lanes_prompted_and_context_free` (executor: prompted + context-free lane) | **PARTIAL** — child-level two-lane SUM aggregation has NO test; the `_HINT_TOKEN_CAP` bound with NO seed has NO test |
| 2 | own terms first; omitted reported as COUNT never text | `test_hints_fit_drops_inherited_first_and_reports_omitted`; `test_hint_text_never_reaches_logs_or_result_repr` | **PINNED at the fit** — the own-before-inherited ORDER on the WIRE (store → daemon payload) is unpinned |
| 3 | `unavailable` → dictation AND corrections keep working | `test_unavailable_model_omits_kwarg_and_dictation_continues` (executor); `test_host_reports_hotwords_unavailable_arm_proceeds` (daemon arm) | **GAP** — no test asserts `--instead-of` corrections still land with hotwords unavailable |
| 4 | coexist with editor seed + rolling context, no seed clipping (joint overflow) | `test_seed_plus_hints_never_exceed_the_prompt_budget` (hints RODE; seed not asserted unclipped); `test_set_prompt_rolling_never_clears_hints` (hints survive rolling; JOINT bound not asserted) | **GAP + DEFECT** — see §3 |
| 5 | status/replies/logs counts & codes only | `test_hint_text_never_reaches_logs_or_result_repr` (prompt_engine logger only); `test_status_armed_vs_idle` (shape) | **GAP** — no end-to-end sweep (root logger at DEBUG incl. recorder_host; status snapshot; real status reply) |

Matrix rows matching these `?`s: L58 ("coexist … `? per case`"), L59 ("prioritized … `?`"), L60 ("unavailable … `?`"),
L73 ("entries and seeds are not logged `?`"), L83 ("terms/seeds absent from logs and status metadata | — | ?").

## 3. REPRODUCED DEFECT — rolling-path joint overflow (the RED test)

Probe on the suite's fakes (`tests/test_prompt_engine.py::_warm_executor(_hw_warm_model())`):
```
install_initial_prompt("short seed", hotwords=[alpha,beta,gamma,delta]) → hotwords_state=applied, applied=4, hint_tokens=26
set_prompt("word " * 300)  →  rolling_prompt_tokens=999  hint_tokens=26  JOINT=1025  OVERFLOW=True (budget=223)
hints kept verbatim: 'alpha, beta, gamma, delta'
control (no hints, same text): rolling_prompt_tokens=999  within budget=False   ← the fake tokenizer is ~3.3 tok/word
```
Root cause: `_fit_hotwords` protects the EDITOR SEED at install (hints carve from a 96-token sub-window), but
`set_prompt` replaces the prompt with only a WORD cap and reserves nothing for hints; faster-whisper's `get_prompt`
then trims the PROMPT oldest-first to make room for the hotwords — the rolling context silently loses its oldest
sentences and the bound is enforced by an upstream internal, not by us. **Fix (confined to prompt_engine.py):** in
`set_prompt`, when `self._hotwords` is set, fit the trimmed text with `fit_initial_prompt` to
`max(1, budget − hint_tokens)` (reusing install's accessors :522-527 / primitive :567-571). No-op on the hint-free
path (assert byte-identity with `trim_prompt(text)`). The discriminating RED fixture: grow the rolling text until it
fits ALONE (`alone ≤ budget`) but not WITH hints (`alone + hint_tokens > budget`) — compute in TOKENS via `_encode_ids`.

## 4. Design facts the tests must respect

- `room = min(96, budget) − seed_tokens`: a seed ≥ 96 tokens leaves ZERO hint room BY DESIGN (all omitted, counted).
  The seed-unclipped test uses a ~50-60-token seed (room > 0, fit non-vacuous) and asserts `prompt`/`tokens`
  identical with and without hints.
- Fake tokenizer ≈ 3.3 tokens/word → size every fixture in tokens via `_encode_ids`, never in words.
- Corrections are DAEMON-side (`_apply_vocabulary` :3045 via `stream.correction_rules`); the executor knows nothing
  about rules → the unavailable+corrections test must go through `d.on_final(...)` (mirror `test_daemon_vocab_final.py`).
- Child aggregation semantics (applied > unavailable > none; counts summed) are EXISTING behavior → pin, don't redesign.
- Privacy: the prime PAYLOAD legitimately carries hint text to the child (IPC to the model); the guarantee is about
  logs/status/replies/acks. Sweep the ROOT logger at DEBUG (covers `voice_typing.prompt_engine`, `.recorder_host`,
  `.daemon`) + `status_snapshot()` + `_vocab_status()` + a real ControlServer `status` reply on a tmp_path socket.

## 5. Parallel / scope

- T2.S1 (store/CLI, implementing) edits matrix **L10-53** + `tests/test_vocabulary_store.py` (+ `vocabulary.py`/`ctl.py`
  only if a defect forces it) and declares: "The T11b/T11c tables (L54+) are left byte-identical (P1.M1.T3 / P1.M2
  own them)"; `EffectiveVocabulary.hints/.rules` stay byte-identical. This task edits matrix **L54-83 only** — same
  file, disjoint line ranges. No `vocabulary.py` edits here (the own-first ORDER lives in `EffectiveVocabulary.hints`;
  if the wire-order pin is RED, record it as a store finding for T2.S1).
- `--instead-of` matching rows (L61-72) are T3.S2's — untouched. `rules` hand-off interface untouched (T3.S2's input).
- Verify: `timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py tests/test_recorder_host.py
  tests/test_daemon_vocab_hints.py tests/test_daemon_vocab.py tests/test_context_prompt_refresh.py -q` → green;
  `tests/test_daemon.py` FAILED-NAME set-diff vs the G1 CPU addendum (no new names); conftest heavy-import blocker
  stays in force (no torch/CUDA/mic/live socket).
- Baselines at HEAD: `tests/test_prompt_engine.py` 60 tests, `tests/test_daemon_vocab.py` 24 — green.
