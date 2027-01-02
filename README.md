# Nexus Exchange

To follow up on a saved search, open **Review receipt** in the capability
planner. Select **Open checklist** and enter the observation number to
[review that edition locally](docs/SCOUT_RECEIPT_REVIEW.md#open-a-checklist).

The [owner checklist](docs/PERSISTENT_TODO.md) shows current notice holds,
pending checks and follow-ups. **Next outstanding** selects a follow-up
before a pending item. A changed notice or hold can block a save.

Before contacting a public source, manual Scout searches now
[check archive space](docs/SCOUT_SEARCH_HISTORY.md#before-a-manual-search).
If a search is held, review the storage message before trying again.

For the complete Windows x64 review archive, extract everything and open
`Start Exchange.cmd`. See [local AI and offline verification](docs/LOCAL_REVIEW.md).
The Git checkout excludes model files and executable dependencies.
On Windows x64, [closing the app ends its AI worker](docs/LOCAL_REVIEW.md#what-happens-when-a-windows-review-stops).
If the worker cannot start safely, the checklist remains available.

Before upgrading, halt and close the app. Open `Recovery Exchange.cmd`
in the portable folder to [back up your data and test a restore](docs/OFFLINE_RESTORE.md).
Keep the original until you have checked the restored copy.


Independent commercial intelligence and review-only intermediary workflow research.

## Development status
**Consolidated offline release-review candidate; not production ready.** Scout has bounded consented read-only research adapters and historical lead memory, capability-aware review, Council evidence/attempt tracking, Governor halt/recovery, Atlas matching and four local Operator services (CSV standardization, JSON-to-CSV conversion, column quality reporting, two-file reconciliation), exact Scout review handoff, scoped artifact registration, QA, obligations, correspondence history and simulated receivables/cash-flow allocation. An isolated owned Genesis diagnostic exercises discovery through simulated settlement and restart. No verified real income or external commercial dispatch is implemented. See [release review and unresolved gates](docs/RELEASE_REVIEW.md).

Scout's **Capability search planner** builds explicit read-only search options from the current declared owner profile and implemented Operator service. See [capability discovery](docs/SCOUT_CAPABILITY_DISCOVERY.md). In the manual planner each search requires separate consent; no automatic outreach or transactions. Completed capability searches are recorded with their archive observations and recent repeat hints; see [search history](docs/SCOUT_SEARCH_HISTORY.md). The [search performance](docs/SCOUT_DISCOVERY_PERFORMANCE.md) view orders unchanged local search options using bounded, archive-consistent historical evidence.

For a printable Scout checklist, run `python -m tools.local_review --example --markdown`
from source. In the offline edition, **Research → Local AI** offers a
[Gemma 4 or DeepSeek review](docs/LOCAL_REVIEW.md) of a fictional example.
Selected Scout notices and saved checklists also support this check.
The model cannot clear a hold.

### Review a saved shortlist

Open **Reports → Cycle briefs**. Choose the latest cycle or an earlier
one, select a notice, then choose **Review notice**. After a restart,
check the reason for the halt and use **Settings → Resume offline** when
safe. You can leave Engage off. The desktop checks the report against
the local journal and reopens the same saved edition with today's
deadline checks and current search preferences.

**Returned** and **Archive only** describe the selected cycle. Neither
label confirms that the opportunity is still open. If a newer edition
has arrived or the report cannot be verified, use **Research → Review
saved leads** to inspect current records. The report remains historical.
No public lookup, model call, bid or message is triggered by this review.

### Engage on Windows

Select **Engage** on Home. Scout immediately searches UK Find a Tender, CanadaBuys, EU TED and UK Contracts Finder with native public-research presets, archives observations, checks capability and source holds, and compiles a review brief. A saved SAM.gov public API key in Accounts adds federal solicitations: one bounded automatic request per cycle over a 30-day window, rotating eight broad service-title terms (or saved keywords) across solicitation and combined synopsis/solicitation types. A missing key is explicitly reported, and provider quota restrictions still apply. Accounts optionally records the owner-declared last renewal date (UTC calendar date), warns from day 75, and pauses automatic SAM searches from day 90 until renewed. Legacy keys remain usable with an unknown-date notice; saving a key is not proof it was renewed or works. Manual searches still require a separately supplied key. Manual searches retain their existing request budget. Saved source selections, availability and CPV choices take precedence; blank CPV choices use 72 and 79 as research filters only. Canada uses an expanded, accent- and punctuation-normalized bilingual title vocabulary in a single daily-dataset download; the manual capability planner retains narrow exact searches and receipts. EU TED rotates five publication date bands across the most recent 61 calendar days and the selected CPV classifications, to reduce repeated newest-page searches without raising per-cycle limits. Hover or keyboard-focus a source tile to see its latest diagnostic and timestamp directly below the tiles. The selected source retains its diagnostic. Counts remain historical observations, not verified live jobs. UK defaults cover the weekend/previous Friday within existing request limits. Fresh Search settings preselect the four public sources without saving a profile or inventing owner hours. Existing saved profiles are not overwritten. Use public presets to opt into those sources in an existing profile. Startup remains halted; cached findings are visible and Engage grants the existing bounded search session. Scout repeats one hour after each completed cycle while the desktop is open. Emergency halt cancels future cycles and interrupts active work at its next checkpoint. A restart opens paused and retains the latest completed brief.

Research, search settings, scenarios, Council review and file tools share one **Tools** tab. **Back** returns to the previous view. Switching to Home or Reports keeps your open form available. Reopening the same Research or Settings tool resumes it. The Windows icon and header use the supplied transparent emblem.

Home and Reports both show **live activity** while work runs. Search the list by task, finding, source, date or detail, or filter by status. Selecting a row shows its details in place. Scout updates each task as it moves from pending to engaged to complete, and records findings once their source observations are archived. The next scheduled cycle appears while Scout is waiting. In Reports, select one of the 30 most recent cycles to review its brief and file results. Home’s **View latest brief** returns to the current cycle. Reports also shows the current manual search result. The local feed retains the most recent 5,000 detailed items plus active work. It also shows the latest status for tasks in the newest 5,000 journal events. Restarting marks unfinished work as stopped.

Scout reviews up to 100 latest saved notices and shows up to 15. **Outside review** counts notices beyond the first limit. **Exact returns outside shortlist** counts every latest version returned in this cycle that did not fit on the list, including any outside review. These counts can overlap. An **older version returned** means a newer version was already saved. Check the source before relying on any notice.

When Scout cannot save a source, Home and Reports show why. A rejected source response leaves the next source eligible for search. A full or unavailable shared search archive pauses further searches for that cycle. Scout still checks previously saved leads when it can read them, processes independent inbox files and tries discovery again at the next scheduled cycle. Emergency halt stops both research and file work.

For local production, open **Reports → Work files → Open inbox**. Each cycle checks CSV columns and converts flat JSON records into CSV. JSON inputs use a list of objects with identical field names and text values. The output preserves the record order, duplicate records, and first record's column order. Select an input in Work files to see the verified output filename or the reason it needs attention. **Open completed files** opens the output folder. Inputs stay on the device and are limited to 256 KiB, 2,000 rows and 16 columns. Use unique field names starting with a letter and containing letters, digits or underscores. Each cell accepts up to 256 printable characters. Formula-like cells are held. Later cycles reuse matching outputs and preserve edited copies.

**Accounts** stores credentials under the current Windows user's DPAPI protection. A SimpleFIN Bridge setup token grants balance access. Catalyst planning uses the lower of the declared ceiling and one fresh USD available balance, with a zero fallback. Multiple connected accounts, missing available balances and readings over 24 hours old leave the limit at zero. The application cannot move funds. To enable DocuSign, the publisher registers a production native public OAuth integration with PKCE and callback `http://127.0.0.1:54381/callback`, then supplies its public client ID via `NEXUS_DOCUSIGN_CLIENT_ID` or at first connection. Consent checks account identity and renews while engaged. External document dispatch, contract execution and settlement are pending product capabilities. Forget removes local credentials. The provider manages revocation.

### Windows x64
Use an explicitly identified successful [Windows preview workflow](https://github.com/S4-cyber/Nexus-Exchange/actions/workflows/windows-preview.yml), not simply the newest run across unrelated branches. Download its artifact, extract the ZIP, compare SHA256.txt against NexusExchange.exe with PowerShell Get-FileHash, and check PREVIEW.json against the workflow's actual checkout and run. New bundles also include the owned source GENESIS.json diagnostic. See the [preview verification and recovery runbook](docs/RELEASE_REVIEW.md). Unsigned portable preview, not an installer or signed release; checksums are not publisher authentication. No separate Python installation is required for the EXE.

### Source and testing
Python 3.10 or newer; Tkinter required for GUI. Runtime uses the standard library.

```sh
python -m unittest discover -s tests -v
python desktop.py --self-test
python desktop.py --gui-self-test
python desktop.py --fixture-process-self-test
python desktop.py --genesis-self-test
python -m nexus_exchange.genesis_diagnostic
python desktop.py
```

The GUI smoke test requires a graphical environment. See [offline import](docs/OFFLINE_IMPORT.md), [deal scenario](docs/DEAL_SCENARIO.md), [Atlas](docs/ATLAS.md), [economics](docs/ECONOMICS.md), and [roadmap](docs/ROADMAP.md).

## Boundaries
Historical source assertions and simulated economics are not verified commercial facts, orders or revenue. No physical inventory, third-party fund custody, live bids, unsolicited outreach, signatures, payments or regulated brokerage without validated authority and licensing. No secrets or real counterparty data in this public repository. Keep Nexus Operative independent; reuse only audited concepts and components. No unapproved spending.

## Integration
See [integration baseline](docs/INTEGRATION_BASELINE.md) for branch lineage, acceptance criteria and known blockers. Formal release gates are separate from prototype CI.

## Development resource library

See the [Awesome engineering resource catalogue](resources/awesome/README.md) for pinned references, offline filtering, and a gated local-agent adoption plan. Nothing in the catalogue grants runtime authority or installs dependencies.

Development workspace instructions: [AGENTS.md](AGENTS.md) and [development protocol](docs/DEVELOPMENT_PROTOCOL.md).
