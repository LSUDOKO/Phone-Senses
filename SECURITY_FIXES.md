# Security fixes (Phase 0)

Every issue below has a regression test in `tests/test_security_regressions.py`. That file only uses
APIs that already existed at commit `bcfb297` (the state before the review), so it was run there first to
show each bug reproducing, then on branch `kinward-foundation` after the fixes.

| Run | Result |
|---|---|
| `bcfb297` (before) | 21 failed, 7 passed, 1 xfailed |
| `081f419` (baseline commit, bugs 1–3 already fixed in this session) | 12 failed, 16 passed, 1 xfailed |
| `ab0fb64` (after Phase 0) | 28 passed, 1 xfailed; full suite 294 passed, 1 xfailed |

Reproduce the "before" run:

```bash
git worktree add /tmp/ps-old bcfb297
cp tests/test_security_regressions.py /tmp/ps-old/tests/
cd /tmp/ps-old && python -m pytest tests/test_security_regressions.py
```

## Reviewed issues

Since Phase 1 the parsers and the tripwire live in `plugin/kinward_core/` (`plugin/parsers/x.py` below is now
`plugin/kinward_core/parsers/x.py`). To rerun the "before" check, use the test file as of `a6de245`:
`git show a6de245:tests/test_security_regressions.py > /tmp/ps-old/tests/test_security_regressions.py`.


| # | Issue | Severity | Reproduced | Fix | Tests |
|---|---|---|---|---|---|
| 1 | **OTP oracle.** `phone_sms_list` `query` (and `sms` watch rules) matched the unmasked body, so a search for `482913` or `"482913 is your otp"` confirmed a hidden code. | High | Yes, on `bcfb297` | Normalised SMS carry the masked body; search and watch rules match only masked text (`plugin/tools.py`: `_norm_sms`, `phone_sms_list`) | `test_sms_search_cannot_confirm_a_hidden_otp`, `test_watch_rule_cannot_confirm_a_hidden_otp` |
| 2 | **Time zone.** `_parse_time` used `time.mktime` in the Hermes host's zone. With the phone on India time and Hermes on UTC, a live scam read as `clear`. | High | Yes, on `bcfb297`, under `TZ=UTC` and `TZ=America/New_York` with the helper on `TZ=Asia/Kolkata` | Signed helper replies carry `tz_offset_s`; the plugin parses Termux's local strings with `calendar.timegm − offset` (epoch, UTC internally) and shows times in the phone's zone | `test_scam_in_progress_is_seen_whatever_the_hermes_time_zone[UTC]`, `[America/New_York]` (helper and plugin in separate processes) |
| 3 | **Rate limit before auth.** Unsigned requests used up the shared bucket and locked out the paired client. | Medium | Yes, on `bcfb297` | Signature checked first; unsigned pings and failed signatures use their own `anon` bucket (`phone_helper/helper.py`: `App._handle`) | `test_unsigned_flood_cannot_lock_out_the_paired_client` |
| 4 | **Money parser ignored "otp".** Real debit alerts carrying safety advice ("Never share OTP/PIN", "Bank never asks for OTP", "Do not share your OTP") were dropped as OTP messages: lost transactions, and a lost debit signal for the scam tripwire. | Medium | Yes: Axis, Kotak and Paytm-style samples dropped; HDFC, SBI and ICICI samples without the advice were fine | Advice clauses are cut before the OTP check (`plugin/parsers/money.py`: `ADVICE`); real OTP messages are still ignored | `test_debit_alerts_that_mention_otp_are_kept` (6 samples), `test_otp_messages_are_still_not_transactions` (3 samples) |
| 5a | **OTP misses.** Spaced codes (`4 8 2 9 1 3`, `482 913`), "log in" codes, Hindi wording (missed at `bcfb297`); Bengali and Tamil wording (missed on the baseline too). | Medium | Yes | Candidate pattern covers spaced codes; keywords add "log in"/"sign in" and the words for OTP/code in Devanagari, Bengali, Tamil, Telugu, Gujarati, Kannada and Malayalam | `test_otps_that_must_be_hidden` (6 cases) |
| 5b | **OTP false hits.** Next to an OTP word, an account or card's last 4 digits, a postal PIN code and a year after a month name were masked. | Low (fails safe: hides a harmless number) | Yes | `ACCOUNT_BEFORE`, `POSTAL_BEFORE`, `MONTH_BEFORE` exclusions in `plugin/parsers/otp.py` | `test_numbers_that_are_not_otps_stay_visible` (6 cases) |
| 5c | **Known limit, not fixed.** A keyword more than 60 characters from the code is not linked to it. Widening the window raises false hits. | Low | Yes | None; documented | `test_known_limit_far_keyword` (marked `xfail`, strict) |

## Other findings from the audit (item 6)

| # | Finding | Severity | Status | Tests |
|---|---|---|---|---|
| 6a | **Nonce window.** A request is accepted for up to 2 × 60 s (a client clock up to a minute ahead), during which the rate limit allows 1,200 signed requests; the replay cache held 1,000. A captured request could in theory be replayed once its nonce was evicted. | Low (needs a captured request, a skewed client clock and a sustained burst) | Fixed: `NONCE_CACHE` is derived from the rate and window (2,400) | `test_nonce_cache_covers_every_request_the_clock_window_allows` |
| 6b | **Slow clients.** `BaseHTTPRequestHandler` had no socket timeout: a client announcing a body and never sending it held a thread forever (thread exhaustion on the phone). | Medium | Fixed: 15 s socket timeout per connection (also bounds the TLS handshake) | `test_slow_clients_cannot_hold_a_helper_thread_forever` |
| 6c | **Bad `Content-Length`.** A non-numeric value raised inside the handler and dropped the connection. | Low | Fixed in the baseline commit: 400 | `tests/test_helper.py::test_bad_content_length_is_rejected` |
| 6d | **Plain HTTP when openssl is missing.** Without a certificate the link is unencrypted on Wi-Fi. | Medium | Mitigated: `--pair` makes a pinned certificate when `openssl` exists and says so plainly when it does not; Tailscale is recommended | `tests/test_helper.py::test_https_with_a_pinned_certificate` |
| 6e | **Receipts grow without limit** in the plugin data folder. | Low | Open: no retention yet; receipts are dispute records, so the retention period is a product decision | none |
| 6f | **Receipts are tamper-evident, not tamper-proof.** Someone with access to the data folder can rewrite the whole hash chain. | Low | Open by design; documented in the README. Anchoring the chain head on the phone is a Phase 4 item | `tests/test_approvals.py::test_receipts_are_tamper_evident` |
| 6g | **Signature edge cases** (missing headers, bad timestamp, skew, reused nonce, long nonce, wrong secret, tampered body or path). | None found | Already covered | `tests/test_helper.py` auth tests |
| 6h | **Unbounded inputs.** Bodies are capped at 64 KB; text fields have length caps; `limit`/`offset` are range-checked; the gate's amount scan stops at 4,000 characters and 50 list items. No unbounded input found that reaches a `termux-*` command. | None found | — | `tests/test_helper.py` validation tests |

## What was not checked

- The fixes were tested against the mock helper and synthetic SMS only. The SMS formats are realistic but
  synthetic; real bank wording changes over time and must be re-checked against current alerts.
- The OTP keywords in Telugu, Gujarati, Kannada and Malayalam are the transliterated word "OTP"; only the
  Hindi, Bengali and Tamil forms have tests.
