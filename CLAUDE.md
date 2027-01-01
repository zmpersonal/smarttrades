# SmartTrades.AI

Six screening engines behind one dashboard. Nightly GitHub Action runs the
engines, writes `data/*.json`, posts Slack alerts, and publishes to Pages.

**What is public is an allow-list.** The deploy job publishes only the files
named in `scripts/build_site.py`. Boards and indicator code go to a private
Supabase bucket (`scripts/private_store.py`), which members' pages read through
`IWAuth.file()`. Never add a board or a `pine/` file to the public list. The
store needs `supabaseUrl` and `supabaseKey` in `config.js` (both public) and the
`SUPABASE_SECRET_KEY` Actions secret; without them the deploy fails on purpose.



```
screeners.html              dashboard (fetches data/*.json, falls back to embedded sample)
run_all.py                  orchestrator — cadence, per-engine isolation, Slack dispatch
alerts.py                   Slack: transition-only BTC alerts + biweekly digest
engines/
  finra_darkpool.py         off-exchange accumulation
  screeners.py              dividends, recovery, quality-value
  capitol_flow.py           congressional disclosures
  btc_cycle.py              halving cycle, RSI, regime-gated dip buy
  recession.py              HY OAS, curve probit, lead-vs-stress split
  indicators.py             MACD/RSI/StochRSI/OBV/Z, MFI, ATR, MVRV, entry ladders
  free_sources.py           the $0 data layer — every loader, no paid keys
data/                       engine output, status.json, alert_state.json (all committed)
```

## Non-obvious decisions — do not silently reverse these

These were reasoned through and cost real work to get right. If a change
requires breaking one, say so explicitly and explain why rather than quietly
changing it.

**Gates run before scores, everywhere.** A gate failure disqualifies a name no
matter how well it scores. Never "soften" a gate to let an attractive name
through — that inverts the design. Gate failures are surfaced with reasons, not
hidden.

**High DPI reads bullish.** Off-exchange prints marked short are mostly market
makers facilitating a *buyer*, so high DPI means absorbed demand, not bearish
positioning. The main false positive is heavily shorted names where real short
initiation inflates it; the signal is damped above 15% short interest. Anyone
"fixing" this to treat high short volume as bearish has broken the engine.

**FINRA has two feeds with very different latency.** The ATS transparency
report (true per-dark-pool volume) is weekly and 2–4 weeks late by design — it
can never be a trigger, only a slow confirming overlay. The daily off-exchange
short volume file posts by 6pm ET same day and is the actual signal.

**ETFs are excluded from the dark pool board.** Off-exchange short volume in
an ETF is creation/redemption and market-maker inventory, not a buyer being
absorbed, so DPI does not mean the same thing there. They were 6 of the top 20
on the 11 Sep 2026 session (FTCB, VTES, SPYG, SPYI, FNDA, FNDE). The list comes
from Nasdaq Trader's symbol directory, which flags ETFs across all exchanges,
and `load_etf_symbols()` raises on a missing or implausibly short list rather
than silently letting them back in. Exclusion runs before the per-symbol tape
fetch, which it also shortens by ~5,700 calls.

**Only SIC 6798 is a REIT.** 6500-6599 is real-estate SERVICES — operators,
developers, brokers, agents. Labelling that block `reit` handed CBRE-shaped
businesses the trust allowances in `dividend_gates` (payout 85% vs 65%, FCF
payout 90% vs 70%, net debt 6.0x vs 3.5x) and a 6.5% cost of capital, which
made them EASIER to pass than a comparable industrial for no reason that
describes the business. Measured before the fix on 1,449 names: 9 such
operators existed, none cleared the gates, and none would have passed on the
allowance — so the mislabel created nothing yet and was still wrong. Only the
SIC range changed; `altman_exempt` still exempts 6500-6599 on the raw SIC,
which deserves the same scrutiny and has not been touched.

**No REIT has ever reached the dividend board, and the caps are not why.**
Across 62 trusts: zero gate-clean, zero published. The caps bind on 52 of
them, but only 2 fail on the caps ALONE — the rest fail on things a relaxed
cap cannot reach: a 0-year increase streak (19), an unverifiable DPS record
(17), capex never tagged (16), a cut inside 10 years (21). The median trust
shows a 103.8% EPS payout, above even the 85% allowance, because REIT net
income is depressed by depreciation — EPS payout is the wrong denominator for
a trust whatever the cap, and FFO/AFFO is the right one. So making the
dividend screen's valuation component sector-aware would change nothing: the
gates stop every REIT long before `ev_ebit_percentile_10y` or `fcf_yield` is
reached. A REIT screen needs its own gates and its own anchors, which is what
the Scope table already says.

**Politicians rank on replicable alpha, not raw alpha.** The STOCK Act's 45-day
window means what the member earned (entry at trade date) and what a follower
earns (entry at filing date) differ enormously. Only the second is available to
you. Ranking on raw alpha flatters members who file on day 44.

**BTC: weekly grants permission, daily pulls the trigger.** Weekly alone fires
2–3 times a cycle, too rarely to time anything. Daily alone fires all the way
down a bear market. The characteristic daily failure is an oversold print early
in a downtrend — the demo series' one loser fired three weeks after the cycle
top. The weekly gate exists to remove exactly that case. Never let the dip-buy
rule fire outside a confirmed regime.

**RSI bands adapt to regime, not fixed 30/70.** RSI lives ~40–80 in an uptrend
and ~20–60 in a downtrend (Cardwell). Fixed 30 under-fires in bull markets and
over-fires in bear markets. See `RSI_BANDS` in `btc_cycle.py`.

**RSI divergence: the oversold print is the anchor, not the signal.** It opens
the sequence. Divergence appears later at the highs of pushes 2 and 3, where
price makes a higher high and RSI does not. Push 1 must exceed RSI 65 or the
sequence lacks the momentum for its decay to mean anything.

**Alerts fire on transitions only.** A rule that messages whenever a condition
is *true* will send seven messages during one oversold week and the channel
gets muted. Everything in `alerts.py` fires on entering a state, with a
per-key cooldown, against `data/alert_state.json`.

**`data/alert_state.json` must stay committed.** It is what remembers what was
already sent. Gitignore it and every run looks like a first run and re-sends
everything.

**Cron cannot express "every two weeks."** The Sunday job runs weekly and
`alerts.digest_due()` decides, counting weeks from a fixed epoch. Do NOT switch
this to `isocalendar().week % 2`: in a 53-week ISO year (2026 is one) weeks 53
and 1 are both odd, so the cadence skips a fortnight — a 3-week gap and one
missed digest. Counting from a fixed date is immune. A regression test walks
every Sunday from 2026 to 2032 and asserts the gap is always exactly 2.

**HY OAS is a confirmer, not a predictor.** Spreads stay tight until trouble is
visible, then widen violently. In June 2007 HY OAS sat near 250bp and passed
900bp within eighteen months. It therefore carries most of the STRESS score and
almost none of the LEAD score. Anyone "improving" the recession engine by
weighting OAS into the lead score has reintroduced the exact error the split
exists to prevent.

**The recession engine returns two scores, never one.** Lead and stress do not
share a time horizon, and averaging them destroys the only information that
matters. The gap between them is the output. Do not collapse it into a single
recession probability.

**CCC-BB dispersion turns before headline HY OAS.** An index dominated by
well-bid BB paper looks calm while the low-quality tail reprices. Dispersion is
the early line inside credit; momentum beats level for both.

**FRED serves only a rolling three-year window for ICE BofA series** as of April
2026. Percentile ranks against three years are near-meaningless for a
cycle-scale question. Either license history from ICE Data Indices or append
every daily pull to `data/oas_history.csv` and build it forward. Do not present
a 3-year percentile as though it were a cycle percentile.

**State the base rate.** The US is in recession ~15% of months, so a model that
always says "no" is right 85% of the time. Every lead-time claim rests on eight
recessions since 1976. Prefer a late high-confidence signal to an early noisy
one — calling ten of the last three recessions means sitting in cash through the
expansion that pays for everything.

**Correlated indicators are one signal, not several.** MACD, RSI and StochRSI
are all momentum derivatives of close; on real data they correlate 0.6-0.9. The
detail page groups them as one vote with three readings, with OBV (flow) and
Z-Score (mean reversion) as the two genuinely independent inputs. Same for BTC:
MVRV Z-Score and the realized price oscillator share the numerator
(price - realized price) and agree by construction. `independence_report()`
measures this rather than asserting it — run it before adding any indicator to
a panel, and drop anything correlating above 0.8 with something already there.

**Entry ladder tier 3 has a confirmation gate, not just a lower price.** A price
that good usually means the thesis broke, and price alone cannot separate
"cheap" from "impaired". Tier 3 requires solvency intact plus either insider
buying or estimates not collapsing. Without it the tier renders as a falling
knife warning. Do not remove the gate to make the ladder look cleaner.

**Never fabricate news headlines for real tickers.** The news panel ships
category placeholders labelled PLACEHOLDER for exactly this reason. When wired,
tag each item by whether it confirms or contradicts a stated trigger — an
untagged feed is noise.

**Bull and bear cases must have checkable triggers.** The bear case is the bull
case failing at its own trigger points, not a separate list of generic risks. A
risk you cannot check is decoration; an inverted trigger is a monitor.

**Engines return a `components` dict.** The UI shows why each name ranks, not
just that it ranks. Any new scoring function keeps this contract.

**The free path is the default and should stay that way.** `run_all.py` binds
every loader to `free_sources.py`. Do not swap in a paid provider unless asked.

**SEC EDGAR gives point-in-time for free, and better than cheap paid APIs.**
Every XBRL fact carries its `filed` date, so `extract_series(as_of=...)` returns
what was knowable then. It also keeps first-reported values rather than
restatements, which budget providers overwrite. Never "simplify" that to take
the latest value — it reintroduces lookahead silently.

**Free STH-MVRV does not exist.** `load_sth_mvrv()` returns AGGREGATE MVRV from
Coin Metrics, which is a different and duller measure. This is a labelled
substitution, not an equivalence — do not present it as STH-MVRV in the UI.

## Scope, decided not defaulted

The quality screen is a screen for **asset-light compounders**. Utilities,
REITs and banks are excluded by construction: zero of 131 utilities and REITs
were gate-clean across 1,500 names, because ROIC pinned near an allowed return,
leverage that would disqualify an industrial, and capex exceeding operating
cash flow are what those businesses ARE. The page says so.

Admitting them needs separate screens, not relaxed gates — the SCORING
components are wrong too, not just the gates. `discount_to_own_history` is
built on EV/EBIT, meaningless for a bank where the anchor is price to tangible
book; `fcf_yield` is meaningless for a REIT where it is AFFO yield. Patching
only the gates lets names through to a score assembled from inapplicable
components.

| Sector | Verdict |
|---|---|
| Financials, 176 names | **Build.** Equity, net income, net interest income and noninterest expense are all present; ROE, ROTCE and the efficiency ratio are computable today. ~1 session. |
| REITs | **BUILT** (2 Oct 2026). FFO is filed by NONE of the 62 trusts, so it is always derived: net income + real-estate depreciation - gains on sale, six competing gains tags stitched. 58 of 62 derivable. See "The trust screen" below. |
| Utilities | **Do not build on the free path.** `PublicUtilitiesAllowedRateOfReturnOnEquity` and rate base are absent from EDGAR entirely; they live in FERC Form 1 and state rate-case filings. A screen built from what EDGAR has would rank utilities on metrics that do not describe the business. |

## The recurring bug class — read this first

The same bug has been found in four separate universe runs, on four concepts:

| Concept | Cause | Damage |
|---|---|---|
| revenue | ASC 606 tag migration, 2018 | series froze at 2017 for 3 of 5 megacaps |
| cash | ASU 2016-18 migration, 2019 | killed the EV history for 44% of names |
| gross profit | ASC 606 presentation | Amazon's margin read its 2009 figure |
| debt | truncated for 43.7% of names | inflated Coca-Cola's ROIC 2.4x, to 49.5% |
| interest expense | stale for 46.4% — `InterestExpenseNonoperating` | caught by the check BEFORE a universe run |
| capex | never tagged at all by some filers | FCF fabricated as +48.4% for NextEra; found by random hand-check |
| dividends per share | tagged in TWO currencies at once | HDFC Bank yield 47.45% vs a real 1.11%; found by random hand-check |
| bank revenue | ASC 606 excludes interest income, so `RevenueFromContract...` is only the FEE SLICE | Regions' revenue 1/62 of its total, M&T's 5y CAGR -22.6% against a real +10.2%; Goldman and 13 other banks never built at all |
| taxonomy | ONE stray us-gaap concept made an IFRS filer read as American | BAT, Santander, TotalEnergies and 25 more "had no revenue" |

The shape is always identical: a concept stops being tagged, the truncated
series silently substitutes for the full quantity, and the output is wrong in a
way that looks plausible enough to render.

**`free_sources.concept_freshness()` is the systemic answer.** It compares every
concept's newest annual period against revenue's in one pass. A filer still
reporting revenue through 2025 whose debt stops in 2013 is describing a tag
migration, not a repaid balance sheet. `build()` records `stale_concepts` and
`concept_lags`; critical ones (debt, cash, equity, ocf) hard-fail the shared
gate. Reach for this before adding another tag by hand.

**Freshness is not enough — check COMPOSITION too.** `concept_freshness`
measures each concept against revenue. It cannot see a join that fails while
every input is current: NVIDIA's debt concepts all read lag 0 while total debt
came out EMPTY, because an optional component that died in 2017 vetoed the
intersection. `_derivation_integrity()` asserts the complementary invariant —
a derived quantity must be no more absent, and no more stale, than its freshest
input.

**CORE versus OPTIONAL, not stale versus fresh.** Dropping a stale component is
right for finance leases (NVIDIA stopped tagging them; immaterial) and
catastrophic for long-term debt (Coca-Cola's ends 2023 and is $35.5bn —
dropping it reproduces the zero-fill bug exactly, ROIC 49.5%). A stale CORE
component means the TOTAL is stale: intersect, let the series end honestly, and
let `data_stale_days` report it. A stale OPTIONAL component is left out.

**Freshness has a blind spot: it sees a concept that STOPPED, never one that
never started.** For an absent debt tag, "no debt" and "migrated tag" are
indistinguishable from the series. Interest expense is the corroborating
witness — material interest with no balance means the balance is missing; no
interest means plausibly debt-free, and that company deserves a real ROIC
rather than exclusion. See `debt_assumed_zero`.

**Watch for tags that BUNDLE other components.**
`LongTermDebtAndCapitalLeaseObligations` already includes leases; adding
`finance_leases` on top double-counts them.

**THIRD invariant: no derived quantity may be computed from a zero-filled
input without declaring itself unavailable.** Found by hand-checking five
RANDOM non-megacaps, which is why random sampling is now part of the process.
NextEra tags no capex concept at all, so `ocf - capex.fillna(0)` set free cash
flow equal to operating cash flow — a +48.4% FCF margin and 10 of 10 positive
years, for a utility spending ~$25bn a year on capital and persistently
FCF-negative. The quality screen scored the fabrication as a strength. Five more
names did the same, including one at 100.3%, which would mean free cash flow
equals revenue.

Neither earlier check could see it, and the reason generalises:

| Check | Sees |
|---|---|
| `concept_freshness` | a concept that STOPPED |
| `_derivation_integrity` | a join that COLLAPSED |
| `_fill_integrity` | a concept that NEVER STARTED, filled with a flattering value |
| *nothing we had* | a SMOOTH error — see below |

The fill is silent precisely because the arithmetic succeeds. Half the periods
missing voids the series; fewer warns.

**A SMOOTH error is invisible to every check in this project, because every
one of them looks for a jump.** This is the first error class here that no
detector could find, and it was found only by comparing against something
outside the data.

yfinance files spin-off price factors in the same column as splits, and
`split_adjust` applied them to share counts. 127 of 1,446 names carried one and
**114 of those factors were under 2x** — Dell 1.81 (VMware), Western Digital
1.32 (Sandisk), Merck 1.05 (Organon). A 1.05x factor scales the whole
pre-event share history by 5%: the series stays monotone, every adjacent ratio
stays near 1, freshness is fine, the join is fine, nothing is zero-filled, and
the number is wrong. It then divides into `shares_hist`, implied market cap,
the EV history and `ev_ebit_percentile_10y`, which is what the value and
quality screens rank on.

The 25 names found first were only those whose factor was large enough to
leave a 5x step. Searching for steps found the visible quarter of the problem
and the detector itself guaranteed that the other three quarters stayed hidden.

**The lesson generalises past splits: internal consistency cannot detect a
uniform distortion.** Any check that compares a series to itself — adjacent
ratios, freshness, composition, fill — is blind to an error that multiplies
everything by the same wrong constant. The only defence is an EXTERNAL anchor:
the `dei` cover page against the share chain, net interest income plus
noninterest income against bank revenue, quarterly facts against their annual
sum. Each of those caught something no internal check could. When adding a new
derived quantity, ask what independent construction could contradict it, and
if the answer is "nothing", that quantity has no guard at all regardless of how
many internal checks it passes.

**Altman Z does not apply outside manufacturing.** It was fitted on
manufacturers, and regulated utilities, banks and REITs run leverage that reads
as distress without being distressed — NextEra scores 0.54. Skipped via
`altman_not_applicable`.

**`LongTermDebt` is the TOTAL, not the noncurrent portion**, in most filers'
usage. Leaving it in `debt_noncurrent` and then adding `debt_current`
double-counted — Oracle's invested capital read $141.3bn against ~$100bn.

**FOURTH class, and it is invisible to all three checks: MIXED UNITS.** HDFC
Bank tags dividends per share in `INR/shares` (35 facts, ending Rs22.00) AND
`USD/shares` (11 facts, ending $0.26). `extract_series` appended both, the
rupee figure got divided by a dollar ADR price, and the yield published as
47.45% against a real 1.11%. Nebius blends RUB and USD across revenue, net
income, assets, equity, cash, every debt component and operating cash flow.

Freshness sees both units as current. Derivation integrity sees nothing absent.
Fill integrity sees nothing zero-filled. The numbers are simply not the same
kind of thing. `extract_series` now PINS one unit — preferring USD, then
coverage — and records `multi_unit`, `unit_used` and `units_available`. Never
merge units. Expect this to matter far more on a wider list, since the FINRA
ranking pulls in ADRs heavily.

**Record what a fix COSTS, not just that it worked.** Pinning to USD is right
— every ratio divides by a USD price, and mixing bases across concepts is worse
than a short series. But HDFC Bank has 35 INR facts and 11 USD, so pinning
truncates its dividend history from 35 years to 11, capping the increase streak
and every own-history percentile. `unit_coverage_cost` records it.

**Audit every threshold against the case that motivated it.** Four results,
and only one was cleanly live:

| Threshold | Verdict |
|---|---|
| mixed units `>= 3` | sat ABOVE its case — HDB had exactly one. Split in two. |
| freshness `450d` | dead band one reporting cycle wide. Now 200 reference-relative, 550 calendar. |
| `min_den` $10m | live, but left $10m-$200m unguarded. Now scales to 2% of assets. |
| FCF rate `0.8` | live; its case (6 of 6) scores 1.0 |
| ev_hist `500` | live, but NEVER caught its own case — J&J's 1,564 points passed; recency caught it |

**One threshold was serving two different measurements.** Reference-relative
lag (concepts against revenue) should be near zero for a healthy filer, since
two concepts from the same filing share a period end — a 365-day lag means the
concept was not tagged in the latest filing. Calendar-relative lag
(`data_stale_days`, `_align`, `_ratio`) legitimately runs to ~440, being 365 of
cycle plus ~75 of filing lag. Conflating them at 450 let exactly one missed
reporting cycle through unflagged.

**A flat WACC is not an assumption, it is the thing the reverse DCF inverts.**
A 2-point error moves implied growth ~4.5 points — the same size as the signal,
since delivered growth mostly sits in the mid single to low double digits. And
it has a DIRECTION: a flat 9% overcharges a low-beta utility (true ~5.5%) so
the model reads 8.6% embedded growth where the price embeds about -1%, the gap
collapses and it screens EXPENSIVE; the same 9% undercharges high-beta software
so it screens CHEAP. Backwards for a value screen, and it tilts toward the
names whose valuations depend most on the discount rate. `SECTOR_WACC` buckets
off the SIC sector already computed, floored at 4% so `r <= terminal_growth`
never fires.

**Negative book equity breaks equity+debt-cash structurally.** Otis carries
-$5.35bn of equity from its spinoff; netting that against $7.12bn of debt and
$1.10bn of cash leaves $0.66bn of invested capital and a published ROIC of
204.2%. Deckers' was $0.59bn — the ratio guard sat BETWEEN them. Three separate
conditions now void ROIC: non-positive capital, negative equity, and any
computed ROIC over 100%, which on a business of scale is always a denominator
artifact.

**The same near-zero-denominator shape recurs per metric and must be bounded
per metric.** CoStar published an EV/EBIT of 2,998x, 50 names exceeded 200x and
the maximum was 26,625x. Above ~150x the multiple describes the denominator,
not the valuation.

**Off-cycle period ends fake dividend cuts.** Eaton reads "cut 9y ago" and has
never cut: two stray points are quarterly amounts carrying an ANNUAL-length
period context, dated two MONTHS off the December year end, so `_is_annual`
admits them and the +/-7 day dedup cannot merge them. `drop_offcycle_periods`
takes the modal month-day of the filer's own series and drops the outliers.

**Flag denominators at CONSTRUCTION, not by bounding the ratio afterwards.**
Four bounds were added one at a time, each after a different metric blew up:
ROIC 100%, EV/EBIT 150x, revenue 2% of assets, `min_den` $10m. Testing whether
one rule unified them showed it does NOT — two do, distinguishable by how the
denominator is built. `denominator_reliability()` implements both:

- **Cancellation** — a signed sum small relative to its terms. Invested
  capital is equity + debt - cash; Otis nets -$5.35bn of equity against
  $7.12bn of debt for $0.66bn, c = 0.09. **Necessary but not sufficient**, and
  that was the surprise: Trex scores 0.93, comparable to Microsoft, and still
  published a 116.9% ROIC.
- **Materiality** — a residual approaching zero. EBIT is revenue minus costs,
  so EV/EBIT explodes as margin approaches zero. CoStar at 2.2% published
  2,998x; Accenture at 14.8% publishes 10.3x. This separation IS clean.

Materiality is **cause-level** where a 150x cap is symptom-level: CoStar's
2,998x is not an expensive stock, it is a 2.2% margin, and an output bound
cannot tell a real 150x from an artifact one while a margin floor can. A new
ratio inherits its check from how its denominator is built, rather than needing
someone to notice it blew up first.

**A bound must VOID, never substitute — including with zero.** Bounding EV/EBIT
at 150x by ZEROING turned CoStar's artifact into 0.0x, which renders as the
cheapest possible stock. 286 names carried an unvoided 0.0 and 33 a negative,
three of them published. This is "unknown must never read as safe" inverted,
and it was introduced while fixing the bound above it.

**A flow concept must reject INSTANTS, and an annual flow must reconcile
against its own quarters.** Fourth shape of the straggler class, and the first
where the magnitude heuristic could not work at all: where quarterly facts are
the MAJORITY, the running median is itself contaminated. Two mechanisms, both
checkable arithmetic:

- `_is_annual` passed instants through for EVERY concept — right for a
  balance-sheet stock, wrong for a flow. Boston Properties tags each quarterly
  declaration as a bare instant, so its DPS series arrived as 56 quarterly
  rates read as annual figures; 14 of 60 trusts had the shape. Instants are now
  accepted only for `INSTANT_CONCEPTS`, and where a flow has nothing BUT
  instants, four in a year is a complete quarterly cadence and is summed —
  discarding them threw away BXP's entire dividend record.
- An annual value cannot be smaller than the sub-periods inside it. Extra Space
  files two 365-day facts for 2020, 0.90 and 3.60; first-reported dedup kept
  0.90 while three tagged quarters sum to 2.70. The quarters must COVER the
  year before they may REPLACE it — Apple tags three quarters summing to 0.60
  against a correct annual 0.795, and an earlier version of this replaced the
  right number with the short one. Year-to-date durations (180, 272 days) are
  never summed as quarters.

`periods_reconciled`, `years_from_instants` and `periods_inconsistent` record
each repair. The magnitude filter stays for BUNDLED SPECIALS, which are a real
payment rather than a tagging artifact.

**The floor rule earned two restrictions, both from damage it did.** Written
broadly it deleted and rewrote real data:

- **Only flows that cannot go negative.** Three positive quarters and a
  fourth-quarter loss make an annual net income legitimately smaller than
  their sum. Applied to income statements it dropped 42 net-income periods for
  Elastic and moved its ROIC from -37.7% to +1.7% — data loss shaped like a
  repair.
- **Only DIVIDENDS, not revenue or capex.** A 52/53-week filer can end FIVE
  quarters inside one calendar year, so Tractor Supply's 2020 revenue was
  rewritten as $18.4bn against a real $10.6bn and its 5y CAGR flipped from
  +7.9% to -3.3%, knocking it off the dividend board for a reason that was not
  true. Every motivating case is a dividend, where the cadence is regular and
  the quantity is declared, non-negative and small.
- **It never deletes a year.** A 4:1 split moves every per-share value by
  exactly the factor a quarterly straggler does, so a year that merely
  disagrees keeps the candidate its quarters do not contradict and records the
  disagreement.

**A FIFTH mixed-unit shape: SCALE inside one tag.** Not currency — magnitude.
ConocoPhillips tags 1,245,440 for 2016 and 1,253,446,000 for 2025, the same
1.25bn shares in thousands and then in units, and `share_count_cagr_5y` read
+310%/yr; Host Hotels +1,479%, Ultra Clean +1,516%. 67 of 1,449 names carried
a share-count CAGR above 50%/yr, which is not a company. Unit pinning cannot
see it because the unit string is "shares" either way. `snap_reporting_scale`
compares ADJACENT periods — where the real change is small — and snaps a jump
within tolerance of 1000**k. Apple's 4:1 and NVIDIA's 10:1 splits (ratios 3.8
and 9.9) pass through untouched to `split_adjust`, which is where they belong.
Across 25 large caps it touches only `shares` (45 facts) and McDonald's early
`cash` (2), and no revenue, income or cash-flow fact at all.

**The scale pass runs AFTER the stitch, and that is load bearing.** Run per
tag it was blind to the mismatch the stitch itself creates, and it could
create one — the same pair of failures as `concept_freshness` versus
`_derivation_integrity`, one level down:

| Name | Mechanism |
|---|---|
| NG, NTNX | each tag internally consistent — weighted-average in thousands, outstanding in units — so a per-tag pass sees NOTHING and the joined series steps 1,008x |
| RGEN | the weighted-average tag mixes scales inside itself, so anchoring on that tag's own newest value rescaled it INTO thousands: internally consistent, and now inconsistent with the outstanding tag beside it in the same series |

Measured across 18,892 (ticker, concept) series: residual thousand-steps 11
before, **0 after**, none introduced, 202 series changed value. But the number
that matters is the other one — **11 series had their NEWEST value wrong**, and
the newest value is what every ratio divides by. McDonald's share count read
**716**. Petrobras read **0**. Bradesco read 10.58 TRILLION. The adjacent-step
detector could not see any of them, because the per-tag pass had already made
each series internally consistent at the wrong scale.

**An independent construction can settle a scale the series cannot settle
about itself.** Internal consistency alone has no way to choose which end is
right, and the newest fact is the anchor by necessity — which is wrong exactly
when the newest fact is the odd one out. RGEN's and NTNX's stitched series end
on the weighted-average tag in thousands, so consistency alone puts the WHOLE
series in thousands. The cover page (`dei:EntityCommonStockSharesOutstanding`)
is built by a different route, so it can arbitrate. Same pattern as
`_bank_format_revenue`. Only `shares` has such a witness on the free path.

**But a witness only resolves a SCALE, so it must land NEAR a power of a
thousand.** Rounding log1000 of the disagreement is not enough: it snaps
anything past ~32x to a full thousand. Shift4's newest share fact is a Class C
sliver of 1.33m against a 79.0m cover page — a 59x class-versus-total
difference, not a scale one — and rounding turned it into 1.33bn. Mane and
Petrobras did the same. `_WITNESS_TOLERANCE` requires the residual after the
correction to be within 10x.

**Ten, not three, and the reason is the whole lesson.** Three legitimate
reasons for the two to differ set the floor: averaging against a point-in-time
count (a few percent), heavy issuance during the year (Bitmine 2.6x), and a
SPLIT between the last 10-K and the cover page, because the cover page is
dated later. A tolerance of 3 flagged CrowdStrike — 250.6m pre-split against
1.02bn after its July 2026 4:1 — and failed a clean name on every screen. A
class against a total differs by 15x or more. Ten is the boundary, and because
the correction only ever applies a power of a thousand, a residual under ten
can never produce a wrong thousand-fold shift.

**The witness must speak about the PERIOD the series ends on.** Taking the
newest cover-page fact makes it a scalar carrying whatever basis change that
one filing sits on — the same error as reducing a historical EBIT series to
today's value. Booking split 20:1 in 2026, so its cover page reads 751m
against its last 10-K's 32.6m; unmatched that is a 23x "scale error" on a
company whose series is perfectly clean. `scale_witness` takes `ref_end` and
uses the LATEST cover page that could still describe that period (within a
150-day filing lag) — not the nearest by distance, which picks the later
basis whenever the gap behind is bigger, as it usually is because `_dei_rows`
keeps one row per year.

**Dropping the witness whenever the cover page steps was tried and costs more
than it saves.** It fixes Alibaba and Booking and loses Bitmine: Bitmine's
cover page steps because it genuinely issued, and without the witness its
count stays in thousands — wrong by a thousand AND no longer flagged, which is
unknown reading as safe. Period matching alone fixes Booking and is kept.

**Result, measured over 18,892 series: 9 corrected, 4 left and FLAGGED**
(`scale_unresolved` reaches `data_quality_gates` and fails EVERY screen,
because a share count wrong by a thousand divides into market cap, EV and
every per-share figure and is not containable by whichever screen notices).

**The scale machinery fabricated twice before it was right, both times by
SUBSTITUTING where it should have voided.** Found while preparing the Chewy
work, in the commit that introduced the post-stitch pass:

- **Nearest-power rounding repairs any large ratio.** `_scale_factors` snapped
  to the closest 1000**k whenever an adjacent ratio passed 100, without
  checking the ratio was NEAR a power of a thousand. Chewy's series opens at
  100 shares against 398m the next year — a ratio of 3.98 MILLION — and the
  rounding turned the 100 into 100,000,000. An obviously absurd value became
  a plausible one, which is strictly worse. `_SCALE_SNAP_TOLERANCE` requires
  the jump to be within 3x of an exact thousand-step; the measured population
  of adjacent share-count ratios reaches only ~18x at p99.99 across 1,474
  series, so the slack is generous.
- **A witness is compared against ONE value and corrects ALL of them, so that
  value must be representative.** Bitmine's newest fact is 234,714 against
  49.9m the year before — the outlier IS the anchor — and a 603m witness made
  it a thousand-fold correction applied to the whole series, publishing 40-50
  BILLION shares for 2021-2024 to repair one bad figure. `_ANCHOR_DRIFT`
  checks the anchor against the median of its own recent neighbours first.

Both are the same mistake one level up from the one the witness fixes: a
correction that rests on an assumption about the series must verify that
assumption before applying.

**And the anchor check then had to be audited against a real split, which it
failed.** A 3x drift band and a median window flagged Tractor Supply, whose
5:1 took its count from 109.7m to 539.7m with its cover page agreeing at
528.4m — a clean name, failed on every screen, off the dividend board it had
scored 78 on. A stock split legitimately moves a share count up to 10x in one
period, so the band has to clear the split population: the ~18x at p99.99
IS that population. Compared against the IMMEDIATE predecessor rather than a
median window, since with a median the same split reads as drift 1 or drift 5
depending only on how many post-split points sit inside the window. At 20x
Bitmine's anchor is still out by 212x and caught, and Bradesco recovers its
correction.

**The cost, recorded: one of the four is a FALSE FAIL.** Alibaba's series is
correct at 19.235bn ordinary shares; its 2026 cover page reads 1.858bn because
the rebasing falls INSIDE the reference period, where nothing here can reach
it. So a clean large cap is excluded from every screen with the reason
printed. Kept anyway, because gates run before scores and a false pass is
worse than a false fail — but it is one name wrongly out against three
(Shift4, Mane, Petrobras) wrongly in, and that ratio is worth re-auditing if
the universe widens. The witness can resolve a scale; it cannot diagnose a
wrong series, and conflating the two is what costs Alibaba.

**Quarterly stragglers are a MAGNITUDE problem, not a calendar one.** Three
instances on three different date offsets: J&J one day off, Eaton two months
off, Cognex in early October against a December year end — which no calendar
filter catches. A DPS value roughly a quarter of its neighbours is a quarterly
figure whatever date it carries. Compare against a running median so a genuine
halving (3M, near 0.5) is not mistaken for a quarterly figure (near 0.25), and
ITERATE: one pass caught two of Cognex's four, because a centred median
includes the neighbouring stragglers.

**Sector-conditional WACC is not the binding constraint for utilities and
REITs.** It corrects a real tilt — a flat 9% understates low-beta implied
growth by ~8 points — but zero of 131 utilities and REITs were gate-clean, so
the discount rate is never reached. PG&E has 3.3% ROIC and 11.9x leverage;
Welltower 0.5% ROIC and 10.2% annual share issuance. Those are not assumption
artifacts, they are what those businesses structurally look like. **The quality
screen is a screen for asset-light compounders and excludes them by design.**
Admitting them needs sector-conditional GATES, which would change what the
screen means — a decision, not a fix.

**A void enforced in one layer can be undone in the next.** The builder voided
`ev_ebit` to None and the adapter's `_pct` was `round(float(v or 0), nd)` —
turning every voided field back into 0.0, which renders as the cheapest
possible value on a multiple. Only `ev` was guarded explicitly, so nothing
published hit it. Invisible to the written-and-read meta-test, because both a
write and a read exist: **the failure is in the VALUE, not the wiring.** None
must survive the builder, the scorer, the adapter and the renderer. `_scale`
treats None as NEUTRAL rather than bottom-of-range, so an unavailable field
never ranks a name down for missing data.

**None is a CONTRACT, tested exhaustively, not a site-by-site fix.** The same
crash shipped twice, one layer apart: `100 - f.fcf_payout` in the dividend
scorer, then `int(round(f.fcf_payout))` in the adapter building that scorer's
rows. The first fix was verified through `run_screen` and never through
`run_screener`, which is where the adapter runs — a verification path that
skips a layer passes while production fails. A field may hold None only if it
is annotated `| None` on `Fundamentals` (`screeners.voidable_fields()`);
`build()` raises if any other field comes out None; a meta-test fails if
anything `void_derived_fields` or the builder can null is unannotated; and
every scorer, gate, report and row builder runs against ALL voidable fields
None and EACH one alone, across every sector and sub-bucket. Annotating a field
is what enrols it. Proven by reverting each fix and watching the test fail.

**A carried result must say it was carried.** Merging `status.json` kept the
weekly screeners' last outcome through weekday runs — correct — but a carried
Sunday traceback with no timestamp read as a Monday crash, against code that
had been fixed and had not yet run. Carried entries keep their original time
and are marked `carried`.

**A ZERO DIVIDEND is a SUSPENSION, and the straggler filter was deleting it.**
The opposite treatment to a share count, and the asymmetry is the point: a
zero share count is never valid at any scale, and a zero dividend always is.
The magnitude test reads a suspension as 0/median = 0, far below `low`, and
dropping it INVERTS the gate it feeds — on a suspend-and-restore (1.00, 1.05,
0, 0, 1.00, 1.05) deleting the zeros leaves a smooth series, so a two-year
total suspension reads as a 5% trim, and restored one notch higher there is no
cut at all and the name shows an unbroken record. The filter now runs over the
POSITIVE values only and puts the zeros back for `dividend_record` to read as
the cut they are. Found by asking whether a legitimate zero could be swept up
with the junk ones; it could, in the one series where a zero carries the most
information of any value in it.

**Bundled specials are a third dividend category.** Cognex shows $2.2250 in
2020 against $0.2450 in 2021, a ratio of 37 — a regular dividend bundled with
a special, which is neither a cut nor a split, and which magnitude-below alone
cannot separate from a cut. The outlier filter is symmetric: far BELOW the
running median is a quarterly figure, far ABOVE is a bundled special, and a
genuine cut sits near 0.5 between them.

**Guard the denominator from BOTH sides — near-zero, not just non-positive.**
Deckers has equity $2.50bn, no debt and $1.91bn of cash, leaving $0.59bn of
invested capital against $1.26bn of EBIT. It published a ROIC of 281.1% against
a real 35-40% and ranked FIRST on the value screen. The guard caught `<= 0` and
not "smaller than half of EBIT". ADP showed 105.0% the same way.

**A stale derived value feeding a gate is no better than a missing one.**
`derivation_integrity` emits two variants and only one gated: "composition
failure" (EMPTY) did, "truncating the join" (STALE) did not. EnerSys shipped a
net_debt_ebitda of **-0.30x, wrong-signed**, reading net cash for a company
carrying +$0.64bn of net debt — and `net_debt_ebitda` gates all three screens,
so a wrong sign lets a levered company clear a leverage gate.

**Prefer a combined tag only if it is FRESHER than its components.** EnerSys
tags `debt_total` with 4 points ending 2014 while `debt_noncurrent` runs to
2026. Taking the combined tag unconditionally was the mechanism above.

**Never let a placeholder feed a scored component.**
`reverse_dcf_implied_growth` read 0.0 for all 37 value rows, so the
expectations gap was a CONSTANT and the gap and upside columns were both
derived from it. It is now computed — `reverse_dcf_growth()` bisects for the
growth the price embeds from EV, FCF and WACC, all of which the builder already
had. Where it cannot be solved (negative FCF), the component scores neutral and
the column renders blank rather than zero.

**`lru_cache` does nothing on a single sweep of unique tickers.**
`company_sector` is cached and still cost 363 seconds across 1,500 names,
because the cache never hits when every key is distinct. It helps repeated runs
within a process, not this workload. The real wins are removing round-trips:
splits now arrive with the price history (`actions=True`) instead of a second
call, which was 19.8% of a 41.8-minute run.

**Rate-limit backoff must be PER HOST.** A single 62s wait tuned for Polygon's
5-per-minute limiter was applied to SEC, which allows ~10 per second — and
`company_sector` and `company_sic` each fetched the same endpoint separately,
3,000 requests where 1,500 would do. Together they turned a 45-minute run into
a seven-hour one.

**`min_score` must come from each screen's OWN distribution.** One number for
three screens, chosen when the only "data" was invented sample rows. Value
reaches 85 and dividend 91, so 60 sits mid-distribution. Recovery's highest
achievable score across 1,500 names is 68 — a 60 cut there is at 88% of the
observed ceiling. Re-audit whenever component weights change.

**Guard the DENOMINATOR.** Archer Aviation published a 33.33% gross margin on
essentially zero revenue and an FCF margin of -170,566%, with nothing flagged.
`_ratio` takes `min_den`; margins use a $10m revenue floor and `pre_revenue`
gates the name.

**Check that every flag is BOTH written and read.** This class produced six
instances across two sessions, in both directions:

| Field | Failure |
|---|---|
| `sector` | read by three dividend allowances and the Altman skip, never set — those branches had never fired for any name, ever |
| `multi_unit` | set on `df.attrs`, never read — the currency-mixing flag gated nothing |
| `ev_history_degraded` | reached the dataclass only via a `setattr` loop, invisible to any write check |
| `derivation_warnings` | produced by `_derivation_integrity` and only ever printed — the check ran and nothing consumed it |
| `debt_assumed_zero`, `roic_5y_is_ttm_fallback` | set, never surfaced |

A field written but never read is a check that does not run. A field read but
never written is a branch that cannot be reached. **Both look implemented.**

**A third variant the meta-test cannot catch: the read is reachable but the
THRESHOLD sits above the motivating case.** The mixed-unit gate fired at
`>= 3` concepts. HDFC Bank has exactly ONE — `dividends_per_share` in INR and
USD — and that single concept produced the 47.45% yield the check was built
for. Written, read, reachable, and it would never have fired on the case that
justified it. The gate now asks two questions: any mixed unit on a
ratio-critical concept says "a unit was chosen, verify it"; three or more says
"this statement is not internally comparable". A regex proves a field is used;
only a test against the motivating case proves the check works.
`test_every_quality_field_is_both_written_and_read` asserts the invariant by
scanning both modules; it found four of the six on its first run. Avoid
`setattr` loops for anything a gate consults — assign explicitly.

**Containment by a gate is not correctness by construction.** The sharpest
residual the meta-test cannot reach: PayPal STORED an EV/EBIT of 7.25 and an
Altman Z of 1.95 computed on an empty debt series. Both fields written, both
read, read reachable — harmless only because a gate excluded the name first.
Anything reading a `Fundamentals` outside the gate path, such as the ticker
detail page, renders them as fact. `void_derived_fields()` enforces the real
invariant: a field derived from an unavailable input must hold no value.

**The freshness reference cannot check itself.** Revenue is the yardstick, so
its own lag is zero by construction — a filer whose revenue is 500 days old
read lag 0 on every concept and passed. `concept_freshness` now also reports
`reference_lag_days` against the calendar.

**The Altman exemption must be NARROWER than the sector label.** SIC files
crypto miners and SPAC-descended issuers under 6199 "finance services", and
eleven of twenty-four `financial` names were exactly that — all eleven lost the
Altman gate, including Core Scientific at -$0.96bn equity, which is precisely
the case Altman exists for. Use `altman_exempt(sic)`: depository institutions,
insurers, REITs, utilities. Not the coarse label.

**An ADR trades at a MULTIPLE of the underlying share and XBRL never says
what.** HDFC Bank's yield came out at 0.56% against a real 1.11% — out by
roughly its ADR ratio. Unit pinning fixed the currency and could not fix this,
because the information is not in the filing. Foreign per-share yields are
voided, not published: a number wrong by an unknown integer factor is worse
than no number.

**A default that nothing ever sets is dead code.** `sector` defaulted to
"general" and nothing classified it, so the REIT/utility payout, FCF and debt
caps in `dividend_gates` and the Altman skip had NEVER fired for any name in
any run. `free_sources.company_sector()` now reads the SEC's own SIC code.
Check that a branch can actually be reached before trusting that it works.

**Two rules that fall out of it:**

- **No high-risk chain may be single-tag.** Only stable balance-sheet concepts
  qualify, plus ones with their own fallback. A test enforces the allowlist.
- **Sum components on an INTERSECTION, never a zero-filled union.** The union
  form made a component whose series ENDED read as "zero debt" rather than
  "unknown debt" — which is how $35.5bn of Coca-Cola's long-term debt
  disappeared from invested capital.

**A partial concept can hide under a total's name.** Every earlier instance
was a series that STOPPED. Bank revenue never stopped — it was current,
complete, and a fifth of the business, because ASC 606 scopes out financial
instruments and the chain's first tag is the ASC 606 one. None of the three
checks can see it: fresh, composed, not filled. What caught it was comparing
the chain against an independent construction of the same total — net interest
income plus noninterest income matches `Revenues` to the dollar at JPM, BAC, C,
COF and PNC. `_bank_format_revenue` replaces the chain only when it falls
materially SHORT of that total, or is stale beside it, since a slice can only
be smaller: StoneX's gross revenue far above its net figure is left alone, as
is T. Rowe Price, whose bank-format tags end in 2015. Zero non-financials
changed basis across the 1,500.

**Presence is the wrong test, a third time.** After deposits (Franklin's zero
tag) and SIC codes, `taxonomy_of` chose us-gaap on ANY us-gaap key. It now
takes the taxonomy with the newest annual fact — not the larger concept count,
which Itau's 339 stale us-gaap concepts against 336 current IFRS ones defeats.
The same shape is still live in the financial sub-bucket witness, which reads
`interest_income` tag presence at any date: Franklin Resources is a "broker" on
a tag that ended 2014. Not yet fixed — reading stale as absent would also move
Ally, a real bank, to fee_based, because Ally's current interest income is
tagged only by component.

**Fixing one exclusion exposes the next hole.** The taxonomy fix made 28
foreign filers buildable, and those with no USD facts arrive with statements
in CAD, GBP or SEK divided by a USD price. Telus scored valuation_gap 100 and
would have published. Nothing gated it because nothing could reach it before.
`statement_currency` now gates all four screens and voids price ratios.

## The trust screen — what a REIT is, and what that forbids

A REIT is a pass-through that must distribute 90% of TAXABLE income by statute.
Three consequences drove every gate, and each replaced a corporate rule that
measured the tax code rather than the business:

**Earnings describe depreciation, not the business.** The cohort's median EPS
payout is 103.8%, which means nothing — depreciation is a large non-cash charge
against property that mostly holds value. FFO is the earnings measure, and no
trust files it: 0 of 62 carry `FundsFromOperations`. Derived from net income +
depreciation - gains on sale, it resolves for 58 of 62. AFFO is thinner and the
TAG matters more than its presence: only 22 of 62 file
`PaymentsForCapitalImprovements` (maintenance); the rest file development or
acquisition spend, which is growth, and subtracting it pushes the cohort's AFFO
payout p75 to 108%. So AFFO is scored where trustworthy and NEVER gated on.

**Payout is capped at 90% of FFO, not 65% of EPS.** Measured: median 69%, p75
82%, p90 101%. Taxable income sits below FFO because depreciation is
deductible, so a healthy trust lands 65-85%; above 90% nothing is retained for
maintenance. The cap excludes SLG 144%, STWD 136%, HR 122% and leaves the
normal population intact.

**There is deliberately NO increase-streak gate.** A streak measures smoothing
and the statute discourages smoothing — 19 of 62 trusts show a zero-year
streak, and 33 cut inside ten years spread across 2018-2026. Requiring one
would be the utilities error: demanding a business look like something it
structurally is not. Coverage replaces it, plus the case where a cut IS
diagnostic — deeper than a third, inside three years.

**Leverage is capped at 8x, not 3.5x.** Property-level debt is secured against
assets that produce the income; an industrial's cap describes nothing here.

**Scope is SIC 6798 AND a property witness.** AGNC holds mortgages, not
buildings, and is correctly out — a mortgage REIT needs its own screen. But the
first witness (`RealEstateInvestmentProperty`) scoped OUT American Tower, Crown
Castle, SBA and VICI, which own towers and casinos: the SIC-versus-witness
error the financial sub-buckets already paid for twice. `PropertyPlantAndEquipment`
is the general form, and 61 of 62 are now in scope.

**Result, 2 Oct 2026: 14 of 62 gate-clean, 8 published at a 60 cut** (scores 25
to 90, median 62; 60 sits at 67% of the ceiling, where value and dividend sit
against theirs). Of the 48 failures, 31 are REAL — 12 dilution beyond normal
REIT issuance, 9 FFO shrinking, 8 leverage, 5 deep cuts, 4 payout over the cap
— and 17 are data or scope.

**A DISCONTINUITY voids a rate; it does not shorten it.** A single year moving
5x or more — or to a fifth or less, which is what a reverse split and a
spin-off do — ends the measurement. Measuring from after the step would
silently redefine the label: a "5-year CAGR" computed over the two years since
a listing is the span bug through a different door. And the steps are not one
shape, so no rule that keeps measuring is right for all of them: Grab and
Bitdeer are SPAC listings, GE's 0.1x is its 1:8 reverse split, Baidu's is an
ADS ratio change, Moderna's 23x and Coinbase's 6.1x are real step growth. Nu
settles it — 306, 405, 334, 184, then 4,858 is two series concatenated, and
there is no meaningful "after". The step year and ratio are recorded in
`cagr_discontinuities` rather than discarded.

Measured over 1,446 records: 114 carry at least one voided rate — revenue 52,
shares 47, tbvps 14, dividends 8, FFO 7, of which 41 are inverse steps. Across
the five boards it moved 6 names and dropped NONE, and no published row lost a
rate it was ranking on. The cost is deliberate: Moderna's and Coinbase's real
step growth is voided alongside the artifacts, because the arithmetic cannot
tell them apart and a wrong number is worse than an absent one.

**ONE-YEAR rates are exempt**, and that exemption was earned: `_cagr(rev, 1)`
measures exactly one transition, so a 5x year IS the measurement rather than a
break being averaged across. Voiding it took AST SpaceMobile, CRISPR and QXO
out of the universe entirely — caught by `build()` refusing a None in an
undeclared field, which is the contract doing its job inside one run.

**A growth rate must MEASURE the span it is named for.** `_cagr` computed
`span = min(years, len(s) - 1)` and labelled whatever it got a five-year rate:
21 names carried a ONE-YEAR change as a five-year share-count CAGR, which is
how a newly listed company reads as a serial diluter. It now needs the
requested span or three years, whichever is smaller, and returns None
otherwise — so `revenue_cagr_5y`, `dps_cagr_5y`, `dps_cagr_3y` and
`share_count_cagr_5y` joined the voidable contract and every gate that reads
them had to become None-safe. The exhaustive None test found all 48 unguarded
sites on the first run.

Two things fell out of it, both worse than the bug:

- **An empty series returned 0.0, and zero dilution reads as SAFE.** Visa and
  Hamilton Lane have NO share facts at all — the `shares` chain holds two tags
  and misses theirs — and both ranked while the quality screen's dilution gate
  silently could not fire. Sampling the 144 records with an unmeasurable share
  CAGR: 86 of 1,446 records have ZERO share facts — 69 of them IFRS filers.
  The gates now say "not measurable" out loud, and the chain has since been
  extended (below).

**The `shares` chain was two tags and missed three whole shapes.** Measured
before extending, not guessed: of 86 records with no share fact at all, 69 are
IFRS filers carrying `WeightedAverageShares` (64) and
`AdjustedWeightedAverageShares` (62) — `NumberOfSharesOutstanding` alone
matched almost nobody. The other 17 are us-gaap filers whose only statement
facts are junk (Baker Hughes tags 100 shares on a 10-Q, Hamilton Lane a zero)
while the real count sits on the filing COVER PAGE, in the `dei` namespace that
`extract_series` never read. 85 of the 144 unmeasurable records recover: Shell
-5.45%/yr and Baker Hughes -0.45%/yr are real buyback rates.

Three rules the cover page needs:

- **Classes are SUMMED, never picked** — the debt-components lesson. A
  multi-class filer lists each class on the cover.
- **But identical values on one date collapse first.** Shell files a 20-F and
  a 20-F/A carrying the same count, and summing those double-counts.
- **A cover page that STOPPED is refused, not carried forward.** Visa's only
  un-dimensioned dei facts are from 2009-2010, because its Class A/B/C counts
  are DIMENSIONED and companyfacts omits dimensioned facts entirely. A 2010
  share count feeding today's market cap is the stale-series failure this
  project keeps paying for, so it is judged against the filer's own revenue
  and refused when it lags. Visa, Hamilton Lane and BP stay unmeasurable and
  say so — which is the honest answer, not a number.

**A share count that is not a share count is dropped, by the same machinery
as the dividend stragglers.** `_magnitude_outliers` is now shared: the
dividend filter and the share-count filter are one test with different
bounds, and the BOUNDS are what encode the difference between "a quarterly
figure among annual ones" and "a value that is not this quantity at all".

The share bounds are measured, not chosen: across 1,474 series a fact's ratio
to the running median of its own series reaches 18.0 at p99.99 and 0.39 at p1,
and that spread IS splits and real issuance. So `[0.01, 100]` sits far outside
the real population — tightening it toward the dividend values would delete
genuine SPAC listings and reverse splits, which a test asserts.

**Non-positive counts go by SIGN, not magnitude, and the sign check is LOAD
BEARING rather than belt-and-braces.** A ratio to a running median is
UNDEFINED for a run of zeros rather than large: the centred median of five
consecutive zeros is itself zero, so `rel` is NaN and `fillna(True)` keeps
every one. Measured on CVI's 2016-2020 run, the magnitude bounds alone catch
ZERO of the five. Anyone "simplifying" the sign check away on the grounds that
`[0.01, 100]` already covers zero reintroduces five years of zero market cap.
A test asserts it.

No scale makes a zero or a negative valid, and a zero makes market cap zero
and every per-share figure undefined. This turned out to be the larger half of the problem and it was not
what the work set out to find. CVI carries five consecutive zeros from 2016 to
2020 — mid-window, five years of zero market cap — and AU, MMED, CNR and PURR
open with them.

Census over 1,500 names: **57 facts across 39 names, 43 inside the ten-year EV
window** — 48 non-positive and 9 magnitude outliers. The magnitude tail
catches BOTH ends, which a floor alone would not: pre-IPO tokens (Chewy 100,
PTCT 5,729 and 4,526, AHR 20,833, AER 78,237 and 45,000) and scale artifacts
(ECG 50,972,000,000,000 — 51 TRILLION — and Spotify 180,960,579,000).

**And the census had to be re-run, which is its own lesson.** Counted against
a snapshot taken before the `_scale_factors` tolerance fix, the magnitude
population read ZERO — because the old code had already rescaled Chewy's 100
into 100,000,000, which is inside the bounds. A measurement of a filter is
only valid against the extraction it will actually run on.

**Known residual: the filter runs AFTER the scale witness, so Bitmine stays
flagged.** `drop_share_count_outliers` is in the builder and
`scale_unresolved` is set in `extract_series`, so the witness still sees
Bitmine's 234,714 outlier, flags the scale and fails the name on every screen
— even though the builder then drops that exact fact and the remaining series
(2.69m to 49.9m against a 603m cover page) is real ATM issuance, not a scale
error. Conservative rather than wrong, and left alone deliberately: ordering
them would mean moving a concept-specific filter into a general extraction
path.

**Those three rules are PATH-SPECIFIC, and the junk they exist for is not.**
`_dei_rows` runs only when the statement chain comes back EMPTY, so none of
its guards apply to a filer whose chain returns something. Chewy's share series
OPENS at **100 shares** — the pre-IPO incorporation fact, correctly tagged
`CommonStockSharesOutstanding`, unit `shares`, on a 10-K — and the chain is
otherwise healthy (398m onward), so the cover-page path never runs. Even on
its own path the guard would not have caught it: it rejects `None` and `0`,
not `100`. This is the Baker Hughes value in the wrong lane, and 2019 is
inside the ten-year EV window. Not yet fixed. A magnitude test against the
series' own running median is the shape that fits — the same machinery the
dividend stragglers already use — and it belongs on the chain, not on the
fallback.

**A builder CRASH is not missing data.** `load_fundamentals_report` filed both
under the same never-built reasons, so 147 names lost to a TypeError sat beside
"no annual revenue" as though the filers were at fault. A ValueError from
`build()` is a statement about the filer; anything else is ours to fix, and is
now labelled "BUILDER CRASH (a bug, not missing data)".
- **`max(-f.share_count_cagr_5y, 0.0)` crashed `build()` on the new None** and
  took 147 of 1,449 names out of the universe — every one counted as "never
  became a record" rather than as a crash, which is exactly the shape this
  project keeps finding. Caught by rebuilding and noticing the record count,
  not by a test.

**A screen inherits only the data gates whose inputs it uses.** "Capex not
tagged" exists to stop a fabricated FCF and said nothing about a screen that
computes none, yet it failed 16 of 62 trusts and would have failed 41 of 152
in-scope financials. `data_quality_gates(uses_fcf=..., uses_ebit=..., uses_debt=...)` makes the
exemption explicit at the call site. Debt staleness is the same exemption one
level deeper: ROE, ROTCE, equity-to-assets and price to tangible book do not
divide by debt, and gating on it cost 7 of 17 financial rows — Progressive,
Erie, Primerica, MGIC, LPL, Enova and Houlihan Lokey — on an input the screen
never reads. The REIT screen keeps `uses_debt=True`, because its leverage cap
genuinely reads net debt. This REFINES "data-quality flags must be
read by EVERY screen" rather than reversing it: the rule's point was that
`data_stale_days` was consulted by one screen only. A gate fires for every
screen whose OUTPUT DEPENDS ON THAT INPUT. Separately, `financial_gates` never
called the shared gates at all, yet the funnel labelled 52 of its 97 exclusions
"data quality" — the funnel now counts the reasons the screen actually gave.

## Normalise within a peer group ONLY when the difference says nothing about quality

Two structural differences look alike and must be treated oppositely.

**Leverage is structural.** Banks run 7-11% equity-to-assets, insurers 15-30%.
Both are normal for their model, so a shared 6-to-16 scale read a bank's
defining leverage as weakness and capped it near 45 however good it was — the
same failure ROIC imposes on utilities, one level down. Scored as a percentile
WITHIN the sub-bucket, the gap between banks and insurers fell from 42 points
to 23. Use a percentile rather than per-bucket constants: it self-corrects if
the population shifts and cannot silently acquire the same bias again.

**Return spread is economic.** Depositories average a 3.4pt spread over cost of
equity, asset managers 18.8pts. That is a real difference in value creation,
not a difference in what normal looks like. Normalising it within bucket would
say "this is a good bank" while concealing "banks create less surplus than
capital-light financials", so it stays on an absolute scale.

**The test:** if the two groups' normal ranges differ but neither is better,
normalise within group. If one range genuinely is better, leave it absolute.

**Gate thresholds follow the same rule as scoring scales.** If a scale had to
be per-bucket, the floor does too — `FINANCIAL_FLOORS` sets ROE, equity-to-
assets and tangible book per sub-bucket. 6% equity-to-assets is roughly a
10-12% Tier 1 ratio for a bank and alarming for an underwriter.

## Relative cheapness needs an absolute anchor

`discount_to_own_history` was purely `ev_ebit_percentile_10y`, so a name that
had been expensive for a decade and was now merely very expensive scored 100.
MercadoLibre at 31.8x, Autodesk at 29.1x and Intuit at 19.1x all did. A purely
relative measure cannot tell "cheap" from "less expensive than it has ever
been". Both the value screen's `discount_to_own_history` and the recovery
screen's `valuation_gap` now average the percentile with `_scale(30 - ev_ebit,
5, 22)` via `_mean_available`, so an absent multiple drops out rather than
substituting. MELI 98.7 -> 49.3, ADSK 100 -> 50.0, INTU 100 -> 67.4, a genuine
9x name 87.1. The dividend screen already blends its percentile with FCF yield
and needs no change.

**A blended component needs the DISAGREEMENT in the prose, not just the score.**
Measured across every published row: 13 of 22 value rows have halves more than
20 points apart and 8 more than 40, so "cheaper than usual" is true of one half
and false of the other for the MAJORITY of the board — the two-halves case is
the normal case, not an edge. MELI scores 50 because the halves contradict
(100 relative, 0 absolute, 28.6x at its 2nd percentile); QCOM scores 50 because
both are middling (17.3x, 39th). Identical component, opposite story, so a
single "cheaper than usual" sentence would be false for one of them. `_valuation_why`
emits FOUR readings keyed on the two halves against 70/40 — cheap on both
(`case`), "the least expensive it has been, not cheap" (`counter`, the case the
blend exists to catch), "cheap outright, expensive against itself" (`counter`,
the inverse — BPOP at 4.7x in its 53rd percentile), and middling (`counter`).
The de-rating reading never uses the word cheap.

**An absent half must name the FLAG that voided it, never a plausible reason.**
The same rule as everywhere else, and it caught a live draft: the first version
of the absent-half branch told all four recovery names with no EV/EBIT that
their "price and earnings history do not overlap". Measured, that was true of
none of them — CSGP's EBIT is NEGATIVE (-$72m, 2.2% of revenue, so there is no
multiple at all and `ev_ebit_implausible` fired on the sign), and AKAM, PINS
and ALNY are `debt_unavailable`, so no enterprise value can be formed. Three
different facts, one of which IS the recovery thesis. They score identically —
the half drops out of `_mean_available` — so the prose is the only place the
difference can survive, and a guessed reason is a fabricated one. Branch order
is implausible-and-negative, implausible, `debt_unavailable`,
`ev_history_degraded`, then unspecified.

**The anchor changes membership, in both directions.** Against percentile-only
it moves 20 of 22 value rows and 15 of 19 recovery rows. Largest falls MELI -12,
ADSK -7, value; CMG -11, FICO -9, recovery. Largest rises BPOP +8, SF +6, value;
LRN +10, AMR +8, KEY +6, recovery. **BPOP would not be on the value board
without it** — 53 on the percentile alone, under the 60 cut, 61 with the anchor.
Nothing published drops below its cut, so the anchor added a name and removed
none.

## Sub-buckets are assigned by what the filer REPORTS, not by its SIC code

Three rounds of SIC-led assignment produced three rounds of the same error:
6200 "security and commodity brokers" holds the EXCHANGES, 6411 "insurance
agents and brokers" holds commission brokers who never underwrite, 6211 holds
BlackRock and SEI who are asset managers. Each time the witness was right and
the map was wrong. SIC now decides SCOPE only — it is the only thing that
excludes 6199 "Finance services", which holds MicroStrategy, IREN, Coinbase and
Circle alongside genuine lenders.

**Test materiality, not presence.** Franklin Resources carries the deposits tag
with a value of zero and a presence test read it as a bank. Ameriprise holds
$34bn of deposits and $1.4bn of premiums against $191bn of assets and $19bn of
revenue — it HAS a bank and an insurer without BEING either. Real depositories
run deposits above half of assets (JPMorgan 57.8%, Schwab 52.1%) and real
underwriters run premiums at most of revenue (Travelers 89.9%), so a 20% floor
separates them with room to spare.

## Traps found live — do not reintroduce

**`ev_ebit` must use a historical EBIT series, never a scalar.** It was
`(close * shares_today) / ebit_today` — a constant times price — so its
percentile equalled the raw close percentile to machine precision on all four
tickers tested. It carried ~30% of the quality score while measuring "near its
high" under the label "expensive versus its own history". Historical EBIT,
share count and net debt are now stepped onto the price index via `_align`,
each lagged 75 days to its filing date. Anything that reduces one of those to a
scalar reintroduces the bug.

**Never infer splits from a dividend series.** A 2:1 split and a 50% cut are
numerically identical in DPS. A ratio heuristic was tried and explained away
3M's real 2024 halving as a split — turning a disqualifying cut into an
unbroken record. Splits come from yfinance (`equity_splits`) or not at all;
unexplained drops set `dividend_record_ambiguous`, which fails the gate.
Excluding on "cannot verify" is the safe error.

**The filing-date rule holds for a DURATION and breaks for an INSTANT.** A
filing restates its own PERIOD figures onto the post-split basis, which is why
keying on the filing date is right for a weighted-average count. An instant is
a statement about ITS OWN date, in the units of that date, and a filing does
not restate it: Lexington Realty reports `CommonStockSharesOutstanding` of
295.8m as of 2025-11-09 — two days before its 1-for-5 reverse — in a 10-K
filed 2026-02-12, and filing-date keying reads that as already restated. It is
not, so the series ends 295.8m then 58.6m and the share CAGR voids on a step
that correct keying would have removed.

Measured over the whole universe: **75 instants across 37 names sit on the
wrong side of a factor date**, 63 of them on 27 names where the factor was
APPLIED — the worse case, since there the instant is left unadjusted while the
duration rows beside it are adjusted — and 48 facts on 21 names fall inside
the ten-year EV window.

The error is ONE-DIRECTIONAL, which is a useful check on the rule itself: a
fact dated at or after a factor but filed before it would mean reporting a
period that ends after the filing date, and zero of the 75 are that shape.

**Fixed: the key is per ROW.** `split_adjust` takes `instant` beside `filed`,
and the reference date is "the date in whose units this fact is expressed" —
the filing date for a duration, the fact's own date for an instant. Result:
**104 facts corrected across 21 names, 52 of them inside the EV window**, and
the corrections are large because they are whole split factors: Globalstar
1.90bn to 126m (its 1-for-15), Lexington 131m to 26.2m (1-for-5), ArcelorMittal
1.02bn to 340m (1-for-3), Kite Realty 332.7m to 83.2m, Infosys 2.29bn to
4.57bn (1:1 bonus). Lexington recovers a real +0.38%/yr share CAGR that the
manufactured step had voided.

More facts change than are mis-keyed, because the boundary `_factor_applies`
tests moves too: Lexington's factor flips from refused to applied once the
instant sits on the correct side, which then corrects its whole pre-split
segment.

**Checking this with a step detector would have found almost none of it.**
Comparing the two keyings by residual >=5x steps showed only 2 of 14 names
improving; comparing VALUES showed 21 names and 104 facts. The step detector
is blind here for the same reason it was blind to the sub-2x factors — see the
smooth-error note above. Compare values, not jumps.

**Measured 3 Oct 2026, 52bf771 to HEAD: the METRIC moved hard and the BOARDS
barely did, and the gap between those two facts is the finding.**
`ev_ebit_percentile_10y` changed for 72 of 1,018 records, by up to 83
percentile points (BB -83, LXP -75, EDU -68, LOAR -41, LEU -35, LH +35, MCD
-31), and 48 of the 72 are among the 127 carrying a non-split factor. Yet
across five boards: zero score movement on 87 common rows, and three
membership changes.

The reason is overlap, not absence of effect. The five boards hold 76 distinct
names out of 1,446, and only 5 of the 127 are among them — ADP, CMCSA, LEN,
RYN, SLM — with small, old factors (ADP x1.139 in 2014, RYN x1.339 in 2014,
LEN x1.033, CMCSA x1.067). The 127 are overwhelmingly names with corporate
actions, which the leverage, ROIC, dilution and data-quality gates already
exclude for unrelated reasons. **Do not read this as "the fix did not
matter".** It corrects the metric for ~1,370 names that are one gate away from
a board, and a board is a 76-name sample of a 1,446-name population.

All three membership changes are a FABRICATION BEING REMOVED, which is the
better evidence:

| Change | What was fabricated |
|---|---|
| CMCSA **onto** dividend | yfinance omitted its 2017 2:1 on one run, so the DPS series read a cut and `dividend_record_ambiguous` failed the gate. The split record now holds all 13 splits — exactly the case the cache was built for. Streak 9 and "cut 9y ago" become streak 17, never cut. |
| TSCO **off** dividend | its 2023 DPS of $0.82 was FILED after the Dec 2024 5:1, so it is already post-split; period-end keying divided it by 5 again to $0.164, inventing a 78% cut and a 5x recovery. That inflated `dps_cagr_3y` to 30.3%/yr and `yield_vs_own_history` to 73. The real series is 0.736, 0.82, 0.88, 0.92 — 7.7%/yr — and scores 56 against a 60 cut. |
| MKC **off** recovery | scored 50 on a 23.8%/yr DPS CAGR from an unadjusted split; corrected it is 7.7%/yr with a 16-year streak and no cut, scoring 42. |

A name leaving a board because its real numbers do not clear the bar is the
screen working. Two of the three had been ranking on numbers that were not
true.

**Split-adjust on the FILING date, not the period end.** A filing made after a
split already restates its own share and per-share figures onto the post-split
basis, so keying on the period end adjusts it a second time. Super Micro's
fiscal 2024 ended 30 June 2024 and was filed 25 February 2025, after the
October 10:1 — 602m shares became 6,021m, a 10.8x step. The error runs BOTH
ways and that is what makes it dangerous to verify: across 1,446 names the
period-end key CREATED a false step on 21 and left a real one on 4, so a fix
checked in one direction only looks like it worked. `split_adjust` takes
`filed`, and a fact with no filing date falls back to its period end rather
than being left unadjusted.

**"Harmless because it is old" expires — put a date on it.** Mastercard's
share series breaks before 2016, which is outside the ten-year EV window
TODAY, so nothing it feeds is wrong right now. In 2027 that same break is
inside the window, with no code changing and no run failing in between. A
latent error whose only containment is the passage of time is a dated error,
not a fixed one. Record the date it becomes live.

**yfinance's split column is THREE different events and only one is a share
split.** This is the residue the filing-date fix cannot reach, and the factor
is wrong whatever it is keyed on:

| What the factor really is | Names | Effect of applying it to a count |
|---|---|---|
| ADS-ratio change on an ADR | BIDU, SKM, TAL, VIPS | ordinary shares never split; TAL's continuous 188.5m -> 194.3m became 1,131m -> 194.3m |
| spinoff or recapitalization price factor | ITT, PENN, ALLY | ALLY's 1,331m read 412.6 BILLION |
| bankruptcy exchange ratio | TDW | old equity was cancelled; there is no continuous count to adjust |

In all eight the as-filed series was already right and needed no adjustment.
More keying logic cannot help — the information needed is whether the event
changed the SHARE COUNT, and a price factor does not carry it.

**So do not ask which event it was. Ask whether applying it HELPS.**
`_factor_applies` compares the step across the factor's own date before and
after applying it, in log space, and refuses a factor that makes the series
worse. No event taxonomy is needed and none could be built from a price
factor. All 25 affected names are now clean, ten factors refused with their
reasons recorded, and SMCI's and MA's real splits still applied.

Three things fell out of it, each worth more than the rule:

- **Refusing is not always enough.** SK Telecom really did split 5:1 and
  yfinance's 0.607 is the ADR price factor, so nothing can recover the right
  multiple. Refusing left a 3.05x step — under the 5x the discontinuity scan
  looks for — and `share_count_cagr_5y` published **+23.8%/yr against a flat
  share count**. That is WORSE than the bug it replaced, which at least voided
  the rate. `_UNEXPLAINED_BAND` voids a rate measured across a corporate
  action whose factor does not explain the step at its own date. Inside the
  band the step IS the company: ITT's 1-for-2 reverse and Penn's spin-off
  reduction are in the filings correctly, and voiding those would discard good
  data. TDW's and ALLY's actions are real and also fall outside the five-year
  window, so they keep their rates.
- **The discriminator has a blind spot and it is the symmetric one.** It
  assumes a real split makes the boundary better. IOVA's 1-for-100 reverse is
  real AND coincided with a shell-to-biotech financing, so adjusting makes the
  boundary worse and the factor is refused — leaving its 2012 count wrong by
  100x. Harmless today only because 2012 is outside the ten-year window, which
  is the Mastercard situation again: a dated error, not a fixed one.
- **A union is only safe if the key is CANONICAL.** yfinance timestamps SMCI's
  10:1 at 09:30 and `split_history.csv` round-trips it to midnight, so the
  stored entry and the provider's answer read as two events and the factor was
  applied TWICE — 56m shares to 5.6bn. `_factor_applies` refused the second
  application, which is containment by a guard added an hour later, not a
  correct key. Both are kept; `_split_key` normalises to a date.

**A refused factor is MARKED on the record, never removed.** The union cannot
retract, so an ADS-ratio change is on the record permanently once written.
`mark_split_rejected` annotates it with the reason, and `equity_splits` still
returns it — deliberately, because the refusal is evidence about ONE concept's
series, and a factor wrong for a share count may be right for a per-share
figure. Freezing one verdict into the record would decide that globally on one
concept's evidence.

**The tag chain STITCHES across the chain — not first, not richest.** Two
failed approaches, in order. Taking the first tag with any data returned J&J's
single stale 2021 dividend fact instead of the 51 under `...CashPaid`. Taking
the richest by period count was worse: most large filers migrated revenue tags
at ASC 606 in 2018, so the deprecated tag carries a LONGER history ending
exactly at the migration. `SalesRevenueNet` gave Apple 11 periods to 2017-09-30
and beat the current tag's 9 to 2025-09-27 — Apple's revenue silently ended
eight years ago, on three of five test tickers. Tags within a chain are the
same concept, so the answer is both: prefer the tag with the most recent
coverage, backfill gaps from older ones, dedupe on period end.

**Ratios must use a COMMON period.** `_last()` of two series independently gave
Apple's gross margin as FY2025 gross profit over FY2017 revenue: 85.15%. Use
`_ratio()`, which intersects the indices. `_period_mismatch_days` measures the
spread and gates above 400 days.

**`_align` must cap the forward-fill, and this is the subtle one.** Without
`max_stale_days`, J&J's single 2014 EBIT was carried across the whole ten-year
window, making the denominator constant — which turns EV/EBIT back into a
constant times price, so its percentile matched the raw close percentile to two
decimal places. The degraded output was indistinguishable from the fixed one.
Past 450 days the value goes NaN; under 500 surviving points the percentile
returns a neutral 50 and sets `ev_history_degraded`, which fails the value
screen.

**Dedup periods with tolerance, not on the exact end date.** 52/53-week filers
drift: J&J reports the same fiscal year under two tags one day apart
(2021-01-03 and 2021-01-04). Exact-key dedup kept both, and the second was a
QUARTERLY declared rate ($1.01) beside the annual figure ($3.98) — mid-series
that reads as a 3.94x drop and recovery, giving a 5-year streak and a 38% DPS
CAGR. `_PERIOD_TOL_DAYS = 7`.

**Fall back when a series is EMPTY *or* STALE.** J&J has six
`OperatingIncomeLoss` facts ending 2014 while pretax runs to 2025. Testing
emptiness alone meant ROIC and EV/EBIT were computed on eleven-year-old
earnings and reported as current, making the name look ~25% cheaper than it
was, with no flag raised.

**Staleness guards must test RECENCY, not count.** A series can be long and
entirely historical. J&J's aligned EBIT had 1,564 valid points, every one
before June 2016, so a `len(...) < 500` guard passed and `pct_rank`'s `.tail()`
ranked against a series that had already ended. Check the age of the newest
valid point.

**Unknown must read as unknown in BOTH directions, for every input.** The EBIT
trap has two siblings. Absent `GrossProfit` surfaced as "gross margin 0% under
35%" — a business label on a missing tag, which would reject oil, financials
and REITs wholesale. Absent operating cash flow produced two more. There are
now `gross_profit_unavailable` and `fcf_unavailable` beside `ebit_unavailable`,
gross profit is derived from revenue minus cost of revenue where possible, and
**business gates skip any check whose input is flagged** — otherwise an honest
data reason appears next to a misleading business one.

**Measure period mismatch across the series ACTUALLY USED.** It included raw
`oi` even after the builder abandoned it for the pretax fallback, so any filer
that stopped tagging `OperatingIncomeLoss` got a false data-quality failure —
J&J read 4,018 days when its used series were all within 0. This inflates the
data-quality rate, which is the number the universe run depends on.

**Foreign private issuers file under `ifrs-full`, not `us-gaap`.** Reading only
us-gaap made every 20-F filer (WIT, GGB) return no revenue and drop out before
becoming a record, so they never appeared in any coverage or failure statistic.
`taxonomy_of()` detects it and `IFRS_CHAINS` maps the concepts. An invisible
exclusion is worse than a counted one — use `load_fundamentals_report()`, which
returns records plus a categorised account of everything that never became one.

**Ranking a universe by FINRA SHARE volume biases toward low-priced names.**
The 300-name sample came back with a median close of $21.90. FINRA publishes
shares, not dollars, so dollar-volume ranking needs a price join first — or one
Polygon grouped-daily call, which returns close and volume for every US ticker
at once. This is the strongest argument for the free Polygon key.

**A correct ratio on an ancient period is not correct.** Third instance of the
same class, after `_align`'s unlimited ffill and the count-only EV guard.
Intersecting indices fixed the cross-period bug but introduced a subtler one:
Amazon's gross profit series ends 2009, so the intersection IS 2009 and the
margin returned 22.57% — internally consistent, sixteen years old, and it would
have rendered. Netflix 2011, Oracle 2018. `_ratio()` now returns
`(value, stale)` and refuses anything past 550 days.

**Gross margin is a SCORING input, not a hard gate.** A 207-name universe run
found gross profit missing or stale for a large fraction of US large caps —
ASC 606 presentation does not require the tag. Gating on it rejected real
companies for a filing-presentation choice, which measures the filing rather
than the business. ROIC, FCF margin and leverage stay hard gates and are well
covered.

**Omit an unavailable component, never substitute for it.** Substituting a
neutral 50 for gross margin made MISSING data outscore a real 55% margin,
because `_scale(55, 35, 85)` is only 40. Average over the components that
exist.

**Reject implausible derived values.** Revenue minus cost of revenue gave
Verizon an 82.4% gross margin — the filer tags a partial cost line. A number
that looks authoritative and is wrong is worse than an absent one.

**Never leak a sentinel into a rendered field.** `_period_mismatch_days`
returned 99999 when no common period existed, and MPT printed it.

**The `cash` chain must cover the ASU 2016-18 migration.** Filers moved off
`CashAndCashEquivalentsAtCarryingValue` around fiscal 2019 to the
restricted-cash bundle. The chain held ONE tag, so there was nothing to stitch
and cash died in 2019 for most large filers. `net_debt` inherits cash's index,
which killed the EV history for 84 of 190 names — repairing `shares_hist`
moved that number not at all. The successor bundles restricted cash, so net
debt shifts slightly in definition: a labelled approximation.

**Total debt is a SUM of components, not a choice between alternatives.** The
chain held long-term only, so Oracle and Comcast read debt of exactly zero
against roughly $90bn each. That understates invested capital and INFLATES
ROIC — Oracle came out at 138.3%, correctly 12.9%. This is the dangerous
direction: gates run before scores, so a false pass is worse than a false fail.

**Refuse to publish ROIC on a non-positive capital base.** SLS read +2,422%,
ASAN +341%, PTON -313%. The positive ones passed the gate. `roic_unavailable`
now fires when invested capital <= 0, debt is absent, or EBIT is unavailable.

**Balance-sheet lookups need nearest-period matching.** `equity.get(i)` is an
exact-date lookup and fiscal year-ends drift by days across series, so the
history list emptied and `roic_5y` silently became `roic_ttm` for 75 of 190 —
a one-year figure labelled as a five-year mean. `roic_5y_is_ttm_fallback`
flags it when it still happens.

**Gate FCF on a RATE, not an absolute count.** `fcf_positive_years_of_10 < 8`
failed any company listed under eight years regardless of profitability: 56 of
102 failures. Now requires 4+ years of history and 80% positive.

**The same zero-filled capex reached a FOURTH field, and the void list missed
it for as long as the list existed.** `fcf_margin`, `fcf_payout` and
`fcf_positive_years_of_10` were voided when capex was never tagged;
`fcf_yield` was not, and it is `(ocf - capex.fillna(0)) / market cap` — so it
silently became an OCF yield. 149 of 1,449 records carried one: Alexandria
Real Estate at 17.4% with capex absent in all 18 periods, PBR at 1.6e12%.
Every one was gate-excluded, which is containment, not correctness — the
detail page renders a stored field whatever the gates did. The dividend and
value scorers also took it through `_scale`, which substitutes a neutral 50
for None; they now take it through `_s`, so a voided yield drops out of the
mean instead of outranking a real low one. Published rows did not move.

**Absent capex reads as zero capex.** `ocf - capex.fillna(0)` overstates free
cash flow wherever capex is missing — entirely absent for QCOM and Verizon,
three points for NVIDIA. `capex_years_missing` counts it.

**Split-adjust SHARE COUNTS, not just dividends — and mind the direction.**
Counts go UP at a split, per-share figures go down, so `split_adjust` takes
`kind="count"` or `kind="per_share"` and getting it backwards is silent.
Adjusting shares was simply missing while splits were already being fetched:
NVIDIA read +108%/yr share growth, and `share_count_cagr_5y > 0.5` became the
single largest business gate at 126 of 190, rejecting the most aggressive
buyback names in the market as serial diluters. It also poisoned `shares_hist`,
so implied market cap read $0.01T in 2021 against ~$5.3T today and EV/EBIT was
incomparable across any split date.

**Measurement and gating are different jobs.** `ev_history_degraded` is read
only by the value screen and `dividend_record_ambiguous` only by the dividend
screen — correctly. But that made the true loss rate unmeasurable: a run
counted 35.3% from shared gates while 46.5% carried a degraded EV history and
23.5% an unverifiable dividend record. Use `data_quality_report()` for the
honest denominator — and note it reports `hard_by_screen`, because
`ev_history_degraded` hard-excludes 44% of names from the value screen while
being merely a flag elsewhere. A data reason causing a hard exclusion must be
counted as one for the screen it affects.

**Data-quality flags must be read by EVERY screen.** `data_stale_days` and
`ebit_unavailable` were set by the builder and gated only in `dividend_gates`,
so quality and recovery went on ranking names with frozen series — Coca-Cola
failed on "revenue declining -5.9%" purely as an artifact. They now live in
`data_quality_gates`, shared by all three.

**The XBRL dividend horizon caps streaks near 17-18 years.** Coca-Cola's real
record is ~63 years; EDGAR only holds ~18. All five test tickers sit at their
data horizon. The 7-year gate is satisfiable, but a true aristocrat cannot be
distinguished from a merely good grower. Show as ">=18y", never as precise.

**Unknown must never read as safe.** `interest_coverage` used `or 99.0`, so a
company with no derivable EBIT scored maximum coverage from missing data. Oil
majors and many financials report neither `GrossProfit` nor
`OperatingIncomeLoss` — EBIT now falls back to pretax + interest, and when even
that fails, `ebit_unavailable` is set and coverage is 0.

**The predecessor-CIK path can return a series that stops years ago.** XOM's
predecessor stopped filing after the restructuring, so its newest annual period
was 2021 and the 54.95% "growth" was a 2020 COVID trough against 2021,
presented as current. `data_stale_days` is measured and gated above 550 days.

**`min_score` silently dropped names that passed every gate.** Microsoft
cleared every dividend gate and scored 51 against a default of 60; the screen
reported zero rows with no explanation. `run_screen` now logs near-misses.

**The ROIC-decline gate needs a floor.** Declining alone disqualified Microsoft
at 27% ROIC — mean reversion from exceptional to excellent, not erosion. Now
requires decline AND (ROIC below max(15%, 1.5x WACC) OR a >30% relative fall).

**`fp == "FY"` does NOT mean annual.** A 10-K tags its own quarterly
comparatives `fp="FY"`, `form="10-K"`. Filtering on `fp` alone mixed 90-day and
365-day periods in one series, so `revenue_cagr_5y` compared a quarter against
a year and read 45.1% for Apple instead of 8.7%. Period LENGTH via the `start`
field is the only reliable discriminator — `free_sources._is_annual` accepts
330-400 days and passes instants (no `start`) through unchanged. Any new
extraction path must go through it.

**Altman Z needs MARKET equity in X4** when using the original 1968
coefficients. Pairing them with book equity reads a healthy company as
distressed — the same firm scored 13.12 correctly and 1.82 with the mix, which
would trip the recovery engine's `altman_z < 1.8` gate. Without a price series,
use Altman's Z' private-firm variant, which re-fits every coefficient. See
`fundamentals_builder._altman`.

**Field coverage is measured, not assumed.** EDGAR alone fills ~32% of
`Fundamentals`; joining a price series takes it to ~78%. All 11 quality gates
are satisfiable from EDGAR. Prices are what enable every "vs its own 5-10y
history" measure, which is what all three screens actually rank on. Run
`fundamentals_builder.coverage_report()` before trusting a screen — a record
that is mostly defaults fails gates for reasons unrelated to the company.

**FOUR fields are READ by a screen and NEVER WRITTEN by the builder**, which
is the `sector` shape — read by three payout allowances and never set, so
those branches had never run for any name. Two of these are GATES that have
therefore never fired, in any universe run, ever:

| Field | Consumed by | Why it is unwired |
|---|---|---|
| `eps_revision_6m` | `dividend_gates` yield-trap, fires below -20% | analyst estimates, no free source |
| `debt_maturing_24m_pct` | `recovery_gates`, fires above 30% | maturity schedule is not in companyfacts |
| `eps_revision_3m` | scored: `reacceleration`, two screens | no free source |
| `insider_net_6m` | scored: `insider_and_buyback` | SEC Form 4 is free but needs its own parser |

`test_no_field_is_read_by_a_screen_and_never_written_by_the_builder` asserts
the list does not GROW, and fails just as loudly if one becomes wired and is
left on the list. The older meta-test cannot see these: it covers only
flag-shaped fields, so a numeric input that a scorer reads goes straight
through.

**It walks the AST rather than matching text, and had to.** `f.gross_margin,
_st = _ratio(...)` is a tuple-unpack assignment and `price_context` returns a
dict whose keys reach the dataclass through a `setattr` loop — both invisible
to `\bf\.name\s*=`, and a regex version reported eight false positives
including four fields that are plainly written.

**`eps_revision_3m/6m` have no free source** and default to 0. That is safe
rather than convenient: the dividend yield-trap gate only fires below -20%, so
zero passes without admitting a trap. It does mean the trap filter is inactive
on the free tier, and the UI should say so.

**`ReferenceRateUSD` is 7-day capped on the Coin Metrics community tier.** It
returns HTTP 200, seven rows, no error field and no page token — nothing says
it was truncated. Use **`PriceUSD`**, same series, full history to 2013.
`coinmetrics()` now swaps it automatically and raises if any series comes back
implausibly short. HTTP 200 is not evidence of a complete response.

**`NA` is a real NYSE ticker** and pandas coerces it to NaN under the default
NA list, after which a `notna()` filter drops it silently, every day.
`keep_default_na=False` in `fetch_finra_day` is load-bearing.

**Rate-limit backoff must match the limiter's window.** `_get` slept 1s then 2s
and gave up three seconds into Polygon's 60-second window. It now waits 62s on
a 429 and honours `Retry-After`. Fine for the nightly single call either way;
essential for any backfill loop.

**Dispersion belongs in LEAD, not STRESS.** It was in stress until a live run
showed 99.9th-percentile dispersion producing a stress score of 24.2. That is
structural, not bad luck: if dispersion leads headline HY OAS, then whenever it
is extreme the coincident measures beside it MUST be calm, so an average buries
it every time. Same error the lead/stress split exists to prevent, one level
down. It is now weighted into lead AND surfaced as a standalone
`credit_early_warning` flag requiring high percentile plus active widening.

## The dark pool window — a component can be dead without anything failing

**`rel_volume` scored a neutral 50 for EVERY symbol of EVERY run**, because
its chain is longer than the panel it runs on: `volume -> rolling(20) -> rvol
-> zscore(90)` needs **109 sessions**, and a 150-calendar-day FINRA pull
yields **103 trading days**. Short by six. `zscore` returned NaN, `_squash`
mapped NaN to 50.0, and a 0.12 weight sat frozen — compressing every score and
lowering the ceiling the publish cut is measured against. The 2 Oct funnel
recorded `rvol_z_available: 0`, which is the written-but-never-read shape in
its purest form: the number was right there in the file, every run, for weeks.

**The requirement is now DERIVED from the rolling windows**, not a literal.
`VOL_WINDOW`, `ATR_SHORT/LONG` and `RET_WINDOW` are named, and
`panel_sessions_required()` computes each chain so a changed `lookback_days`
moves the requirement with it. A magic 109 had nothing connecting it to the
150 that failed to satisfy it.

| component | chain | sessions |
|---|---|---|
| rel_volume | volume -> roll(20) -> rvol -> zscore(90) | **109** |
| dpi_persistence, off_exch_share | -> roll(5) -> zscore(90) | 94 |
| compression | range -> roll(60) | 60 |
| price_stealth | close -> pct_change(20) | 21 |

**The cost model was the thing to check first, and it was wrong.** The concern
was that this is a per-symbol fetch across the non-ETF universe, so tripling
the window is not free. Measured 4 Oct 2026: it is **free on the tape side
outright**, because `equity_ohlcv` pulls `period="max"` — AIG comes back with
13,552 rows to 1973 whatever window is asked for — and `load_tape` only
SLICES it. A wider window adds not one request. On the FINRA side a weekday
call costs **0.20s** and 260 calendar days returned 178 trading days in **36
seconds**, so 150 -> 200 days costs about **+7 seconds**. The expensive thing
was never the window.

**The margin is the point, not the minimum.** At exactly 109 the component
works until one holiday-heavy stretch and then reverts to a silent neutral —
the identical failure, re-armed, with nothing to announce it. 200 calendar
days yields 138 sessions, 29 clear, which survives the Thanksgiving-to-MLK run
where the weekday-to-session yield is worst. `fetch_calendar_days()` derives
it from the requirement plus `_SESSION_MARGIN`.

**And a short panel now WARNS rather than scoring through it.** Panel length
is checkable arithmetic against a known requirement, so `run` names every
component whose chain it cannot satisfy, says it will score a neutral 50 for
every symbol, and reports `panel_sessions` and `components_short_of_data` in
the funnel.

**`block_trend` is a DIFFERENT shape and no window fixes it.** It needs the
FINRA ATS transparency feed, which has no loader anywhere on the free path —
`run(block_trend=None)` on every call, always. This is an unwired source, not
a short window, and per the latency note above the ATS feed is weekly and 2-4
weeks late by design, so it could only ever be a confirming overlay. Its 0.15
weight is **permanently** pinned at 50 until a loader exists, which means the
scale is permanently compressed by design rather than by accident.

**`_squash(0.0)` is 50.0 to the bit, so a VALUE of 50 cannot mean "unmeasured".**
The UI inferred unwired components from `comps.get(k) == 50`, which was
harmless only while rel_volume was always neutral. The moment it went live a
genuine z-score of zero would have rendered as "not measured". `score_symbol`
now takes `block_trend_z: float | None` — None is unmeasured, 0.0 is a reading
— and emits `neutral_components`, which the adapter reads instead of guessing
from the number. Same lesson as `taxonomy_of` and Franklin's zero deposits
tag: **presence is not the test, and neither is a value.**

## The dark pool cut — re-audited 4 Oct 2026, and what it exposed

**62 returning 6 names was the DISTRIBUTION, not the universe.** Both candidate
explanations were testable and one of them is simply false:

| | 11 Sep | 4 Oct |
|---|---|---|
| scored | 2,860 | **2,925** (+2%) |
| max | 71 | **63** |
| p99 / median | 61 / 48 | **59 / 44** |

ETF exclusion and the ~1,300 symbols yfinance will not serve were ALREADY in
force on 11 Sep, so neither moved the population. The ceiling fell 8 points on
a quieter tape. Counts at each cut now: 63 -> 3, 62 -> 11, 61 -> 13,
**60 -> 21**, 59 -> 33, 58 -> 48. **`min_score` is 60**, picked under the same
"~20 names" rule 62 was.

**Making rel_volume live did not raise the ceiling, and the reason is worth
keeping.** It moved 62 from 6 to 11 and p99 by one point; the max did not budge.
Most rvol_z readings are mildly NEGATIVE on a quiet tape — `_squash(-0.45)` is
43 against the fixed 50 it replaced — so a live component subtracts about a
point for a typical name. A dead component pinned at neutral is not a
suppressed ceiling, it is a missing spread, and the two are easy to confuse: I
predicted the max would rise to 68-70 and it did not move at all.

**Renormalising the weights would PRESERVE the old cut, which is why the choice
has to come first.** block_trend's 0.15 at a neutral 50 is a fixed 7.5 points
in every score and is permanent until a loader exists. Renormalising over the
measured components raises the max to 66 and leaves 62 yielding 19 — so 62
would have been right all along under that scoring. Measured both ways rather
than argued: the cut is not independent of that decision, and setting one
without settling the other bakes in whichever was assumed.

**SHIPPED: the directional gate, `dpi_z > 0`.** Direction was computed,
published and rendered and never GATED, so the 0.38 of weight that says
nothing about direction (compression 0.13, stealth 0.10, plus block_trend's
0.15 substituting a neutral 50) could carry a name onto an accumulation board
against its own tape. BOW published at 60 with `dpi_z -1.67`, DPI 26.4% and
state **Distribution**, scoring on a range coil of 80, and 8 of the 21
published sat below the engine's own 50% buy-side line. The tab's own text
explains that a high DPI reads bullish because off-exchange prints marked
short are market makers facilitating a BUYER — so that board contradicted the
thesis the page sets out. Not a tuning question: the board meant something
other than what it said.

**`dpi_z`, not absolute DPI, and not `state`.** The z-score is relative to the
symbol's own history, which is how every other "versus its own" measure here
works and what makes a reading comparable across names with structurally
different off-exchange shares. An absolute `DPI > 50%` floor cut the board to
13 names at a 60 score — too tight to be a board, and it would be doing the
cut's job rather than a gate's. `state` is a three-way display label with its
own thresholds; gating on it would have excluded only the extreme while
leaving the whole Neutral band (dpi_z between -1 and +1) published. The SIGN
of the z-score is the actual question. It excludes **1,299 of 2,925**, 44%.

**The cost, stated: 4 of the 21 published still sit below 50% DPI** — NVDA
44.8%, WDC 45.1%, AES 45.3%, TECK 36.0% — every one with a RISING z-score.
That is the deliberate consequence of choosing relative over absolute: TECK at
36% with `dpi_z +0.79` is absorption improving from a low base, which is the
signal, and excluding it would require the absolute floor that costs the
board. No Distribution name can publish (14 Accumulation, 7 Neutral), which a
test asserts.

**SHIPPED: weights renormalised over measured components.** `_mean_available`
in `screeners.py` exists because substituting a neutral 50 for gross margin
made MISSING data outscore a real 55% margin. The dark pool engine was the one
place still substituting, and block_trend's 0.15 at a neutral 50 put a FIXED
7.5 points into every score — dead weight that made the publish cut a function
of a component with no loader behind it, so the cut would have moved the day
one was written for reasons having nothing to do with any company. An
unmeasured component now has NO value (None, not 50) and the remaining weights
are renormalised. `_unmeasured()` is the single source of truth, so the
renormalisation and the UI label cannot disagree about which.

**The two changes move the cut in OPPOSITE directions, so auditing either
alone produces a wrong number.** Measured over 2,925 scored symbols:

| config | 59 | 60 | 61 | 62 | 63 | max |
|---|---|---|---|---|---|---|
| ungated, substituted 50 (was) | 31 | **21** | 13 | 11 | 3 | 63 |
| gated `dpi_z>0`, substituted 50 | 27 | 17 | 12 | 10 | 3 | 63 |
| ungated, renormalised | 56 | 38 | 25 | 19 | 13 | 66 |
| **gated + renormalised (ships)** | 50 | 34 | **21** | 16 | 12 | **66** |

The gate alone pulls the cut DOWN (60 -> 17); renormalising pushes it back UP
by returning the 7.5 dead points. **`min_score` is 61**, which yields 21 —
the same ~20 rule 62 and then 60 were picked under. Auditing the gate on its
own would have landed on 59 and been wrong by two points the moment
renormalisation shipped.

**The omitted component must render as ABSENT, not as zero.** The detail page
draws components as bars with `(r.comp||[])[i]??0`, so a null drew a
zero-length bar labelled 0 — the WORST possible reading for something simply
not measured. Same inverted-void trap as bounding EV/EBIT by zeroing, which
made CoStar read as the cheapest stock on the board. None now survives the
scorer, the adapter and the renderer, which shows "n/a" and no bar.

**A void enforced in the scorer was undone by its own caller, in the same
commit that introduced it.** `score_symbol` was taught that None means
unmeasured and 0.0 means a reading, and `run` passed
`float(bt.get(sym, 0.0))` — coercing every unwired call back to a measured
0.0. The UI silently stopped reporting block_trend as unmeasured, which is the
behaviour the change existed to make correct. Caught by reading the rendered
note on the first written board, not by a test. A symbol MISSING from a wired
series is unmeasured too, not zero-slope. Same shape as `_pct`'s
`round(float(v or 0))` turning a voided `ev_ebit` back into 0.0: **None must
survive every layer, and the layer most likely to erase it is the one that
calls the layer you just fixed.**

## The backtest harness — what it can answer and what it cannot

**The question is narrow: does the ranking carry information?** NOT "would
this have made money". A 1,449-name universe over five usable years of XBRL
history cannot answer the second, and a backtest that emits a return number
will be believed far past what it supports. So the output is hit rates and
signs, and `HEADLINE` — *"this can detect a consistent sign, not estimate a
magnitude"* — is printed FIRST, not footnoted. It is the result's own error
bar, and `effective_n` sits in the same row as every figure, because a reader
shown `median_excess +2.1%` without `effective_n 5` beside it has been told
something untrue.

**`as_of` was HALF-WIRED, and the missing half broke the path rather than just
biasing it.** It filtered the EDGAR facts and never reached the price frame,
and `price_context` takes `close.iloc[-1]`. AAPL at `as_of=2020-06-30`
published a market cap of **$6.21tn** — today's price times a 2020 share
count, a figure that existed at no point in time and LARGER than its actual
$5.01tn today — and voided `ev_ebit` outright, because the recency guard
correctly compared an EBIT series ending 2020 against a price index running to
2026. **So the value screen published NOTHING at any historical date.** The
slice now lives inside `build()`, not at the caller: there is more than one
caller and a caller that forgets gets a silently wrong record.

**The split cache accumulating forward is REQUIRED, and this is the
counter-intuitive one.** yfinance retroactively split-adjusts prices for EVERY
split, including ones after `as_of`, so the share count has to be adjusted on
the same set. Truncating splits at `as_of` — the obvious "fix" — put AAPL's
mid-2020 market cap at **$0.42tn against $1.70tn** (real ~$1.58tn) and its
`ev_ebit` at 7.5 against 27.4, because the 4:1 of August 2020 was removed from
the counts and left in the prices. Knowing about a future split is a cosmetic
leak that cancels in every ratio; removing it is a factor-of-four error. A
live smoke test asserts the truncated form stays broken, so a future price
source that stops back-adjusting is caught rather than silently inverted.

**Survivorship: the universe is recoverable, the prices are not, and the
failure mode is dangerous.** The archived FINRA daily file is a free source of
historical constituents back to at least **January 2019** — the 2021-06-15
file still carries ATVI, TWTR, VMW, SIVB, SBNY, CERN, XLNX, ZNGA and BBBY. But
yfinance returns NOTHING for 8 of 10 delisted tickers, which is a clean
failure, and for the other two it returns **a different company**: BBBY comes
back with 55 rows starting 2026-07-17 and SBNY 535 from 2024-08-15, because
both tickers were REUSED. Joining 2021 fundamentals to those produces a
plausible number about two companies with no error raised anywhere. EDGAR
cannot rescue it either — of the 3,480 symbols in the 2021 file absent today,
the ticker map resolves **39, or 1.1%**. Measured attrition: **35.6% of the
June 2021 symbol list is gone.**

So `price_covers()` is a coverage test, not a presence test, and its
`need_days` is one quarter DELIBERATELY: how much history a measure needs is
decided where that measure is built (`ev_history_degraded`,
`panel_sessions_required`), and duplicating it here would exclude a recent
listing for the wrong reason and then report it as a survivorship exit.

**The survivorship bias is NOT signed, and assuming it is would be the error.**
An acquisition pays a premium, so missing it biases a screen's measured return
**DOWN**; a bankruptcy biases it UP. For screens selecting solvent, high-ROIC,
low-leverage names the acquisition case is the more likely exit — ATVI, TWTR,
VMW, CERN and XLNX were all bought — so "survivorship inflates everything" is
not safe here. `classify_exit` splits exits three ways with counts, which
bounds the bias instead of noting it. It measures the final price against the
symbol's own **trailing-year high**, not against a fixed quarter earlier: that
first version mis-sorted two of three test shapes, because a collapse spread
over eighteen months has a mild final quarter and a steady fade ends close to
its own falling year high. Anything ambiguous lands in `unknown` rather than
being forced.

**TWO nulls, because one cannot test both halves.** The score test — published
versus gate-clean-but-below-cut — is the sharper comparison and the harder to
argue with, and its null set is already computed every run as `near_miss` (55
names for value and dividend, 24 recovery). But **both of its arms are
gate-clean, so it cannot evaluate the gates at all**, and the gates are the
part this project has invested most in. So the gate test runs beside it:
gate-clean versus the liquid universe.

| test | arms | question |
|---|---|---|
| gate | gate-clean vs liquid universe | do the GATES select? |
| score | published vs below-cut | does the SCORE rank within the gated set? |

**Effective N is non-overlapping windows, not as-of dates.** Quarterly dates
with a 12m horizon overlap 75%, so **23 dates carry about FIVE independent
12m observations**; reporting 23 there would imply four and a half times the
precision the data has. Names are not independent either — 20 names on one
date share market and sector factors. The test that survives this is a
**paired same-date sign test**, which cancels the date and market factor
entirely: it needs **17 of 23** to reject at 5%, and **6 of 6** at 12m. Any
horizon under 8 effective observations refuses to emit a p-value at all,
because a p-value on five observations invites belief.

**No portfolio simulation, no equity curve, no Sharpe, no transaction costs.**
Each is a free parameter that would dominate a five-observation sample and say
nothing about whether the gates work. Returns are TOTAL, not price: a dividend
screen measured on price return is measured on everything except the component
it selects for. And a forward window that cannot run its full length returns
None, not a short return — treating a truncated window as a result reads a
delisting as a flat quarter, which is survivorship arriving through the back
door dressed as data.

**AN EMPTY BOARD MUST RAISE, because it reads identically to no signal.** One
is a bug and the other is a finding. `preflight()` asserts every screen
produces a board at the first date BEFORE any result is computed, and it fired
on the very first real run. It also names WHICH of the two causes applies: an
empty board on 40 names is a universe below publication scale (the production
screens publish ~22 of 1,446, so a small slate legitimately publishes
nothing), while an empty board on 1,400 is the as-of path failing. Reporting
the first as a bug would train the reader to ignore the exception.

**Measurement is separated from statistics, and that is a design decision not
an optimisation.** Building 1,446 records at 23 dates is ~0.56s per name,
13 minutes per date, **~5 hours** for the sweep; the statistics over the
result are instant. Keeping them together would mean re-running five hours of
builds to change a null, add a horizon or fix a threshold — which is how an
analysis quietly stops being re-run and starts being trusted. Each date writes
its per-name forward returns and arm membership to `data/backtest/obs/` ONCE;
`combine()` reassembles the report from those files every time. It also makes
the sweep resumable: a crash at date 19 costs one date.

`data/backtest_cache/` is a FETCH cache (raw companyfacts and full price
history, ~3GB) and is gitignored; `data/backtest/obs/` is the measurement and
is committed. The cache is safe because nothing in it decides anything —
`extract_series(as_of=)` and `build(as_of=)` do the point-in-time work on
whatever they are handed, so a cached fetch and a live one produce the same
record. It records its own fetch date, because a cache built in October and
reused in March would silently shift every forward-return window.

**Validation that the as-of path works, rather than an assertion that it
does:** at `as_of=2021-03-31` the value screen's `discount_to_own_history`
averages **11 against 34 today** across the same 25 large caps, and the top
gate failure is "5y revenue". Both are correct readings of March 2021 — a
post-COVID melt-up where quality names traded at record multiples and trailing
five-year growth included the 2020 trough. The harness reproduces a known
market condition, which is stronger evidence than any unit test that the
historical build is sound.

## Live source status — verified 10 Sep 2026

| Source | State |
|---|---|
| FRED | works. HY OAS 2.71, CCC-BB dispersion 9.06 |
| SEC EDGAR | works. Point-in-time verified live |
| Coin Metrics | works. MVRV 1.441 |
| FINRA | endpoint works, 12,326 symbols same-day |
| Binance | **HTTP 451 from US IPs, including GitHub runners.** Replaced by Coinbase + Coin Metrics |
| Stooq | **behind a JS proof-of-work challenge.** Replaced by Polygon grouped-daily / yfinance |
| Stock Watcher | **dead — 403 + NXDOMAIN.** Replaced for the House by the Clerk's own PDFs (next row). Senate has no loader |
| House Clerk PTRs | **works, 30 Dec 2026.** `engines/house_ptr.py`: yearly ZIP index plus one PDF per filing. 1,504 filings for 2024-2026 gave 17,795 trades; 196 were paper scans with no text layer, counted and not read |
| Yahoo Finance RSS | **alive, and refuses this egress.** Verified 3 Oct 2026: a fetch from other infrastructure returns HTTP 200 with current items; this machine gets 429 on every symbol, with the requests default UA, a browser UA and none at all. So it is an IP block, not a retired endpoint and not a header problem — the same class as Binance's 451 from GitHub runners. Whether a runner can reach it is answerable only FROM the runner, so `run_details` records `news_source: {reachable, refused}` per run and the page reports which |

Do not bypass Stooq's bot challenge. It is an explicit anti-bot control.

**Polygon grouped-daily is the right shape** for the tape denominator: one call
returns OHLCV for every US ticker on a date. Free tier is 5 calls/min, no card.
One call per trading day, not one per symbol.

**The House loader raises rather than returning `[]`.** A dead index or a
total PDF failure would otherwise read as "no congressional trades" instead of
"no data source". Any loader that can fail totally must raise; per-item failure
may warn and continue.

**Capitol Flow: only finished trades reach `score_member_alpha`.** It reads the
price 90 days after entry with `asof`, which for a younger trade silently
returns today's price. One member filed ~3,000 trades in a single day in
December 2026; unfiltered, a one-week move would have been published against a
named person as a 90-day record. `capitol_board.finished` is that gate.
Position size is not in a PTR and scores a neutral 50, shown as n/a.
`data/ptr/` holds parsed filings and finished-trade prices; both are append-mostly
and safe to delete (the next run rebuilds them, slowly).

**XBRL ticker maps point at the current registrant**, which after a
restructuring can be a shell with no history — XOM maps to CIK 2115436 with
zero annual facts while the history sits under predecessor 34088. See
`PREDECESSOR_CIK`. Exclusions are logged loudly; a silently dropped mega-cap
changes every screen.

## The details engine — what it computes and what it refuses

`load_fair_values` was the last `NotImplementedError` on the free path. Wired
3 Oct 2026. The indicator panel needed no new source at all: `stock_panel`
already computes every reading the page shows from `load_ohlcv`, which was
real the whole time.

**No default fair value.** The stub's caller passed `spot * 1.3` when a name
had none — a fabricated 30% upside, presented as a valuation, on the page that
tells someone where to buy. A name without a fair value now gets NO LADDER and
says why. Fair value is the FORWARD half of `reverse_dcf_growth`, round-tripped
in a test, so the ladder and the value screen cannot disagree about what a
company is worth.

**Tier 3 is three-valued, and this was the sharpest find.** The gate read
`insider_buying or estimate_revision_3m > -5` against defaults of `False` and
`0.0` — and **`0 > -5` is True**, so the clause collapsed to solvency alone
and the page would have printed "Confirmation met" on a name where two of the
three checks had no data behind them. On the tier that exists precisely
because a price that good usually means the thesis broke. Unknown now
propagates: True if either arm is known True, False only if BOTH are known
False, unknown otherwise — and the signature defaults are `None`, so a caller
that passes nothing gets "cannot be checked" rather than a pass.

**A DCF fair value is REFUSED for financials and REITs**, the same scope
decision the value screen already makes. Kinsale models to $1,902 against a
$330 price, because policy float moves through operating cash flow and is not
owner earnings; a REIT's anchor is AFFO. Publishing it on the detail page
would reintroduce on one surface exactly what the board refuses on another.

**Beyond +/-150% the output describes the ASSUMPTION, not the company** —
the same shape as an EV/EBIT of 2,998x describing a 2.2% margin. The value is
still shown, flagged `assumption_dominated`, because a ten-year DCF is most
sensitive to the two inputs least known here. Delivered growth is also capped
at 15%: compounding free cash flow at 32% for a decade is a forecast, not a
valuation, and the cap is stated in the basis string rather than applied
silently.

**A tier anchor must be NEAR the tier it anchors.** "The first support at or
below target" degenerates the moment fair value sits well above spot: Kinsale's
tiers computed to $1,674 / $1,484 / $1,180 against supports at $326 / $300 /
$290, and all three snapped to $326 — three identical prices labelled good,
great and fantastic. Found by wiring real prices; invisible on generated ones,
where fair value always sat a tidy 15-70% above spot.

**The SAMPLE banner is narrowed to what is still generated.** A blanket banner
over a page that is mostly real is the inverse of the error it was built for,
and it trains people to ignore it. The live page says what IS live and names
the one remaining generated element — the bull and bear trigger lists, which
are illustrative examples of what a checkable trigger looks like rather than
this company's.

## "Why it's on the list" — a generator with three rules

**It states the COUNTER-case, not just the case.** A generator that only
argues for a name is marketing. The counter-case is read from the components
that scored LOWEST, rules sitting at their threshold, and absolute levels the
screen tolerates but a reader should know about — Kinsale ranks fifth on
dividend at 81 and its own page says "low income today, at 0.21% this is a
dividend-growth idea rather than an income stock" and "7 years of raises,
exactly the minimum this screen allows".

**A VOIDED INPUT and a WEAK COMPONENT are different sentences and never share
a group.** "Its weakest component is growth durability at 63" is a judgement
about the COMPANY. "Gross profit is unavailable, so the margin check could not
run" is a judgement about the DATA. A reader acts differently on each, so the
page renders three headed groups — *Why it ranks*, *What argues against it*,
*What the data could not tell us* — and a test asserts no data judgement
appears in the counter kind and no component judgement in the data kind.

**Every numeral traces to a field, enforced structurally.** Each entry carries
`vals` naming the fields its numbers came from, and
`test_the_why_panel_emits_no_numeral_it_cannot_source` asserts the prose
contains no number outside that set. This cannot be satisfied by careful
writing, only by actually sourcing each figure — and it earned itself
immediately by rejecting `100` in "scores 70 out of 100", a real constant that
was simply undeclared. An undeclared constant and an invented one look
identical to a reader, so `COMPONENT_SCALE` is now named.

It also forced dropping the mockup's own phrasing: "about 40% above its own
median" is 0.21/0.15 rounded for rhythm. The z-score says the same thing, is
already computed and traces to one field.

**A rule whose input is never written is UNCHECKED, not passed.** The design's
checklist rendered "Not a yield trap — Clear", a green tick on a rule that
tests `eps_revision_6m < -20` against a field that is permanently 0.0. A green
tick is a stronger assertion than a status label, and "7 of 7 passed" invites
trust precisely because it claims to be exhaustive. The honest line is
**"7 of 7 checked, 1 cannot be"**, which is what `rule_table` now produces;
recovery reads "2 of 2 checked, 3 cannot be" for PINS, where debt is
unavailable AND the debt-wall rule has no source at all.

Two further distinctions the panel keeps:
- **"No source" and "not derivable for this company" are different facts.**
  One is never coming; the other may be there next quarter. `UNCHECKABLE`
  carries the first, a voided input the second.
- **The rule table is a SECOND description of the gates and can drift from
  them**, so a test asserts a name the gates pass shows no failed rule.

**σ is PUBLISHED, not back-derived.** The yield distribution needs
`yield_std_5y`, which the builder computed and the adapter did not emit.
Deriving it as `(yld - med) / yz` is wrong by a little everywhere, because yz
is rounded to 2dp, and undefined at `yz == 0`. It ships as `ysd`.

**All five screens have rule tables.** Each shows the threshold and the
name's own value, so "2% against a 70% cap" and "68% against a 70% cap" are
distinguishable — both pass and they are not the same fact.

**Measured before building them: the yield-trap and the debt wall are the ONLY
dead rules in the system.** Parsing each gate's own attribute reads shows
`quality_gates` (22 fields), `financial_gates` (10) and `reit_gates` (10) read
nothing from the read-never-written set, while `dividend_gates` reads
`eps_revision_6m` and `recovery_gates` reads `debt_maturing_24m_pct`. A test
asserts that distribution holds, so a future rule built on an unwired field
fails the build rather than rendering a tick it never earned.

The three new tables still produce PER-COMPANY unchecked rules, which is a
different fact: KNSL on value reads "8 of 8 checked, 1 cannot be" because
gross profit is not tagged; BAM on financials "5 of 5 checked, 2 cannot be"
because its share count and revenue CAGR are not measurable; REG on trusts
"7 of 7 checked".

**The qualifier is read out of the rule's own threshold, and REFUSES when the
threshold is ambiguous.** "Far inside", "close to the limit", "at the limit" —
derived from `need`, never an invented scale. Where `need` carries two
numerals ("5y ROIC over 12%") it emits nothing rather than guessing which one
is the threshold. "Very safe" means nothing without saying safe against what.

**The drift test covers every table and asserts `set(RULES) == set(gates)`**,
so adding a sixth table without registering its gate fails rather than going
untested. A drift test covering one of five is how the other four rot.

## Overview, nav split, and the weekly delta

**A ranked list of companies and a credit-spread gauge are not the same kind
of thing**, and a flat nav said they were. Three groups now: Yours (Overview,
Watchlist, Compare), Stock screens, Market signals. Capitol Flow sits under
screens marked Off rather than hidden, because an engine that cannot run is
information. `check_html.js` asserts every engine in `ORDER` appears in
exactly ONE group — a key in neither is invisible on the page, a key in both
renders twice, and neither failure is visible by reading the file.

**"Ran, nothing flagged" goes through `showsRows`, not a second derivation.**
A dark pool run that scored 2,922 names and surfaced none is a RESULT; a run
that failed is not. One `engineState()` helper returns live / empty / sample /
nodata for both the Overview cards and the tabs, because two code paths
computing the same distinction is how they drift.

**The snapshot rotation was in the wrong place.** `bitcoin.prev.json` and
`recession.prev.json` are written inside `if args.notify:`, so they only exist
when Slack ran. Board rotation now happens in `write()` on every run, for the
five screens in `SNAPSHOT`, holding the FULL board — the moment the question
is "its yield moved but its score did not", a {ticker, score} snapshot is a
rebuild, and five files of 20-40 rows is trivial beside universe.json.

**A dropped name's REASON has to be retained while it is scored.** It is no
longer in the board it left, so nothing downstream can explain it, and
`run_screener` discards every gated name. The retention is targeted at the
~22 names that were on the previous board rather than all 1,369 gated ones.
Three outcomes, kept distinct because they read differently:

| Case | Rendered as |
|---|---|
| failed a gate | "FCF payout 94% over the 70% cap" |
| passed every gate, under the cut | "scored 58, under the cut of 60 — it failed no gate" |
| gone from the universe | "did not become a record this run" — NOT a rule failure |

**And "no previous run" is not "nothing changed".** The first renders when
there is nothing to compare; the second when there is and the delta is empty.
Showing the first while the second is true would be an absent comparison
dressed as a completed one, which is the shape this project keeps finding.
Live, the Overview reads "Nothing changed on any screen since the previous
run of 4 Oct 2026, 03:48 UTC — sometimes the honest delta is none."

**Per-screen stats are computed over ALL passers, server-side.** `run_screener`
emits `scored[:40]`, so a mean computed client-side from `rows` is right until
a screen passes 41 names and silently wrong after, with nothing to mark the
transition. `rows_emitted` is carried beside `n` so the truncation is visible
rather than implied.

**The mockup's figures were from the stale 27 Sep boards and the page does not
reproduce them.** Live: 8 engines live and 1 offline, not "5 live, 2 sample,
1 offline" — bitcoin and recession were wired to their files two stages
earlier. The cross-screen hero is computed rather than asserted, and the real
answer is INTU on three boards (#1 dividend at 91, #8 recovery, #10 value),
not KNSL. Nine names sit on more than one board.

**The signal cards show their reading, not just their state.** A screen's card
has a top pick; Bitcoin and Recession have no rows, so theirs read from
`liveData` — the file itself, which `loadEngine` attaches separately from
`rows`. Bitcoin shows drawdown from the cycle high, the day count and the
trough window, carrying the `n=3 completed cycles` caveat on the card rather
than leaving it behind on the tab. Recession shows lead and stress as a PAIR
with the gap between them, never collapsed into one number, plus the credit
early-warning flag. Both return nothing when `liveData` is absent, so a card
falls back to state alone rather than printing a reading it does not have.

## Honesty constraints

**Sample data must never render silently — a footer label is not a label.**
This replaces "the dashboard says so in the footer", which failed on the live
site. On 13 Sep 2026 every tab rendered the invented rows hardcoded in
index.html (OGN 8.94%, LYB 6.84%) with nothing on screen to say so, for three
independent reasons, any one of which was enough:

| Cause | Mechanism |
|---|---|
| `bitcoin.json` held 14 bare `NaN` tokens | the browser's JSON parse threw inside a shared `Promise.all`, `boot()` fell into its catch, and ALL tabs kept the sample |
| `--only recession` rewrote `status.json` with one engine | every other tab lost its status and was skipped as "not ok" |
| weekday runs recorded `skipped` for weekly screeners | Sunday's `ok` was overwritten six days in seven |

Rules now: every tab carries a state — live, stale, failed, missing or
sample — read by the banner, nav, tape, table and footer alike. A failed or
missing run renders an explicit empty state with the reason and timestamp,
never older rows and never sample rows. Sample appears only when
`status.json` is unreachable (a cold-start demo) or a tab's renderer is not
yet wired to its file, and then under a sticky banner with every row and card
stamped. Every tab shows its file's age; stale is judged against the engine's
cadence. `run_all.dump_json` writes strict JSON (`allow_nan=False`), and
`status.json` is MERGED across runs, never replaced.

**A run that succeeds is not a page that shows it.** Recession ran clean on
live FRED data from the day it was built and never once displayed a real
number: its tab drew from a constant in index.html. The cost was not cosmetic.
On 14 Sep 2026 the embedded sample read CCC-BB dispersion 5.08pp, 10th
percentile, "tail still bid"; the engine read 9.15pp, 99.9th percentile,
widening, CREDIT EARLY WARNING — the opposite call on the tab's most important
line. Bitcoin and Recession now render from their files through dedicated live
renderers that never touch the sample constants (a test enforces it); the
sample renderers remain for demo mode only. The runners emit what the charts
need — Recession the whole three-year FRED window (it was the last 160
points) and each series' observation date, Bitcoin the daily series it never
emitted and the support band. Prose on live tabs is method, never a reading,
because the old paragraphs quoted sample values ("day 870") beside live ones.
The ticker detail pages are still generated from the ticker string and stay
bannered as sample until the details engine is wired.

**A commit to main did not PUBLISH, and two separate faults hid that.**
Diagnosed 3 Oct 2026, when the live site showed the four weekly boards 19.6
days stale and returned 404 for `reit.json` while the daily tabs were 16.6h
fresh. Neither symptom was the cron or the cadence logic: the Sunday job fired
on 20 and 27 Sep and wrote `dividend.json` both times.

| Fault | Mechanism |
|---|---|
| **I clobbered the bot's output.** `cd2c034` committed local `data/*.json` dated 14 Sep over the bot's 27 Sep files, reverting dividend, recovery, value and financial by a fortnight. Every later bot run rewrote only the DAILY files and carried the stale weeklies forward verbatim. | a local working tree is not a newer source of truth than the repo; the bot commits after every run |
| **Nothing published on push.** `deploy` has `needs: run`, `run` fired only on `schedule`, and there was no `push` trigger — so a correct commit sat unpublished until the next cron. | the fresh boards and `reit.json` were on main the whole time |

The fix is `push: branches: [main]` to publish the checkout as-is, with
`if: github.event_name != 'push'` on the `run` job so a push does not spend 35
minutes rebuilding 1,500 records to deploy files that are already committed.

**That change is written and committed locally but NOT pushed:** GitHub
rejects a Personal Access Token without `workflow` scope from modifying
`.github/workflows/`, so `daily.yml` has to go up under a credential that has
it. Until then the site publishes only on the cron, which is the behaviour
this entry describes — so a commit to main still waits for the next scheduled
run to appear.

**Never `git add data/` from a working tree that has not just produced those
files.** The engines commit their own output on every run, so any local copy
is older than the repo unless you just generated it. This reverted a fortnight
of weekly boards and was invisible locally, because `git status` showed a diff
and said nothing about which side was newer.

**`how:` versus `method:` — a written-but-never-read field, in the UI, where
the symptom is a visible word.** The Property Trusts and Financial Returns
tabs each rendered a styled box containing the literal string "undefined",
for as long as those tabs had existed. Both were authored with `how:` while
`renderTab` interpolates `e.method`, and nothing anywhere read `how`. Same
class as `sector` (read, never set) and `multi_unit` (set, never read), except
that here it shipped to the page instead of leaving a dead branch.

Rendering the page cannot catch it — the template produces perfectly valid
HTML that happens to contain the word "undefined" — so `check_html.js` now
asserts the fields `renderTab` interpolates (`name`, `title`, `thesis`,
`method`) exist for every engine in `ORDER`, and the div is guarded so a
missing one renders nothing rather than a word.

**A RED CI RUN NOW REACHES SLACK, because an unread check is an unread
check.** This project has found the same shape in flags written and never
read, gates read and never written, thresholds sitting above their own
motivating case, and checks that measure the wrong series. CI was the last
place it was still true: `daily.yml` has notified Slack on failure and on
cancellation from the start, and `test.yml` had no equivalent, so
`check_html` failed on EVERY push for weeks as background noise.

`test.yml` now mirrors that step, including the `cancelled()` arm — a job
killed by a timeout does not always report as `failure()`, which is how the
first engine timeout went out silently. Two deliberate choices in it:

- it links the run and names the commit sha, because "CI is red" without a
  link is the same unread signal one step along;
- it interpolates ONLY GitHub-supplied values. The commit message is left
  out on purpose: it is the one field an author controls, and a quote or
  backtick in it would break either the JSON or the shell. Same reason
  `run_all` builds Slack payloads in Python rather than by interpolation.

Verified that the existing notifier actually fires rather than assuming it:
the step ran and succeeded on three separate failed engine runs
(2026-09-26, 2026-10-01, 2026-10-03), so the step-level `env` guard is not
silently false.

**The HTML check had been failing in CI since those tabs were added**, on
"financial has no rows", and it never ran locally. It demanded sample rows
from every table tab; `financial` and `reit` legitimately ship none, because
live mode discards embedded rows anyway and an empty demo table is this
project's stated preference over invented figures attached to real tickers.
The check now validates the rows that exist rather than requiring rows to
exist. Run `node scripts/check_html.js screeners.html` before pushing — the test
workflow does, and `python -m pytest` alone will not catch a UI regression.

**Politician names in sample data are fictional, deliberately.** Attaching
invented performance figures to real named officials is defamatory. Live data
pulls real names from public filings; sample data never does.

**Weights are reasoned priors, not fitted parameters.** Gates are defensible
from first principles; weights are not yet tested. Do not describe any engine
as backtested until it has been.

**The BTC four-year cycle rests on three completed cycles.** That is an
anecdote count, not a sample. The current cycle matched on timing (peak day 535
post-halving vs 526 and 548) and broke on depth (-39% vs -78/-84/-86%). Report
both; do not resolve it.

**Point-in-time data before any backtest.** Screening today's fundamentals
against historical prices is lookahead bias — financials get restated and
delisted companies vanish, so you test survivors only. Backtests built the
wrong way look spectacular and are fiction.

## Conventions

- Python 3.12, pandas/numpy/requests only. No framework.
- Cast numpy scalars with `float()`/`bool()` before JSON — `np.bool_` is not
  serialisable and this has bitten twice.
- Data loaders in `run_all.py` are intentionally `NotImplementedError` stubs.
  Do not replace one with a plausible-looking default; an unwired loader that
  raises is better than one that silently returns wrong numbers.
- `screeners.html` is a single file with no build step. Keep it that way unless
  asked. **`localStorage` is now used, which reverses the earlier "No
  localStorage" rule** — deliberately, on instruction, and only for the
  watchlist and the compare slate. See "Watchlist and Compare" below for what
  it costs and what the UI has to say about it.
- Engine accent colours are fixed: darkpool violet `#8B7BF0`, dividend jade
  `#4FC08D`, recovery amber `#E8A13A`, value azure `#4A9EE8`, politicians pink
  `#E06C9F`, bitcoin teal `#35C9D4`.

## Watchlist and Compare

**They are VIEWS, not engines, and are deliberately kept out of `ORDER`.**
`ORDER` drives `loadEngine`, the tape and the status banner, so a tab in it
acquires a data state, a cadence and a freshness age. Watchlist and Compare
have no file of their own and no run behind them: putting them in `ORDER`
would make the page invent all three. `VIEWS`/`VIEW_ORDER` render them as a
separate nav group and `renderTab` dispatches before touching `ENGINES[cur]`.

**`localStorage`, and every surface that shows the state says so.** This is
the reversal of the old convention. A watchlist is per-user state and the site
has no backend, so the choice was localStorage or nothing. What it does NOT do
is sync — a list built on a laptop is invisible on a phone, and clearing site
data clears it. That is the login item on the roadmap arriving from a
different direction, and until it lands the honest thing is to say where the
list lives rather than let someone assume it follows them. `STORAGE_NOTE`
appears in the watchlist header, the watchlist footer and the compare header.

Every access is wrapped. Safari in private mode THROWS on `setItem` rather
than returning false, and the preview pane serves the page from a `data:` URL
where reading `localStorage` throws a SecurityError — which is how the
fallback got tested for free. A failure degrades to memory for the session and
the UI says "this browser is blocking storage" instead of silently losing the
list. A stored list is also parsed defensively: it has been sitting on a disk,
so it is untrusted input, and only plausible tickers survive.

**Which way is BETTER is declared, never inferred.** Compare marks the best
value in each row, and a mark on the wrong end is worse than no mark: it reads
as authoritative and it is wrong. `BEST_DIR` holds +1 or -1 per column key,
and **a column absent from it gets no mark at all** — the same omit-rather-
than-guess rule the engines use for an unavailable field. The UI names the
unmarked rows and says why, rather than leaving a blank the reader has to
explain to themselves.

Several columns are absent because their direction is genuinely ambiguous, not
merely unlisted, and adding one is an ENGINE decision rather than a formatting
one:

| Column | Why it has no direction |
|---|---|
| `med` | the company's own usual yield is context, not a score |
| `dd` | a deeper drawdown is more upside AND more risk |
| `z`, `drift` | more oversold may be a better entry or a broken thesis |
| `si` | the dark pool signal is DAMPED above 15% short interest, which is not the same as preferring less of it |
| `rvol`, `coil`, `oe`, `since`, `size` | no documented direction in the engine |

**Compare works within ONE screen, because a row across two column sets is not
a comparison.** It defaults to whichever live screen holds the most of the
slate, offers the others as buttons, and leaves a name's column empty when it
is not on that screen rather than filling it from somewhere else. Where no
single screen holds two of the slate it renders nothing and says why.

**The verdict per name is derived, not written.** The design's framing is
right — "each one is strong in a different way", a one-line verdict rather
than a winner — but the design's verdicts are hand-written prose about sample
names. Live, the line is counted from the marks: "Best on 4 of 8" plus the
columns it leads. A name leading nothing says so and says what that does and
does not mean, because the alternative is inventing a compliment.

**`check_html.js` renders both views**, empty and populated, and asserts every
`BEST_DIR` entry is exactly +1 or -1 — a `0` or a truthy accident would mark
the wrong cell. Nothing else on the page renders them, since they are not in
`ORDER`, so without this they would be the least-covered code on the site.

## Interpretation choices worth knowing

- "Stock RSI" is implemented as **Stochastic RSI**, since it was requested
  alongside plain RSI. One-line swap if that reading is wrong.
- "Z-Score" on the detail page is a **price z-score** vs a rolling mean, not the
  Altman Z-Score — Altman already serves as a solvency gate in `screeners.py`.
- BTC indicator sets are **regime-conditional**: bear runs MFI, MVRV Z, realized
  price oscillator and RSI across monthly/weekly/daily; bull collapses to RSI
  and ATR on the daily. ATR is directionless — it is for trailing stops and
  blowoff detection, never direction.

## Commands

```bash
python run_all.py                          # all engines, respects cadence
python run_all.py --only bitcoin --force   # one engine, ignore cadence
python run_all.py --notify --dry-run       # print Slack payloads, send nothing
python run_all.py --digest --dry-run       # preview the biweekly digest
python alerts.py                           # alert dry run against a fake transition
```

Always use `--dry-run` when testing anything that touches Slack.

## Current state

Engines and scoring are written and tested. The six data loaders are stubs, so
the dashboard runs on embedded sample data. Highest-value next steps, in order:

1. Wire the loaders (start with FINRA daily — free, no key, verifies fastest).
2. Point-in-time fundamentals, then a walk-forward backtest.
3. A signal ledger: log every fired signal with forward returns at 1w/1m/3m.
   After six months that gives real hit rates for these exact rules.

**Blocked on a source, not a TODO:**

| Field | Needs | Consequence today |
|---|---|---|
| `block_trend` | a loader for the FINRA ATS weekly transparency feed — a different endpoint from the daily short-volume file, weekly and 2-4 weeks late by design, so it can only ever be a confirming overlay | 0.15 of the dark pool weight is OMITTED and the remaining weights renormalised. Writing the loader is not a free improvement: block_trend stops being omitted, the renormalisation divisor returns to 1.0, every score moves, and `min_score` must be re-audited in the same commit |
| `insider_net_6m` | an SEC Form 4 parser (free, but its own pass) | `insider_and_buyback` scores on buybacks alone; entry-ladder tier 3 reads "cannot be confirmed" |
| `eps_revision_3m/6m` | analyst estimates — no free source | the dividend yield-trap gate cannot fire; rule tables say "1 cannot be" |
| `debt_maturing_24m_pct` | a maturity schedule — not in companyfacts | the recovery debt-wall rule cannot fire |
| `short_interest_pct` | no free source | the >15% DPI damping never applies |

A loader arriving is a SCORING change for every one of these, not an
unlocked feature — each either feeds a gate that has never fired or a weight
that is currently renormalised away.
