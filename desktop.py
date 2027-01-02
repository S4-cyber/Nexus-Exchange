"""Nexus Exchange Windows desktop review application."""
import sys
import os
import json
import sqlite3
import webbrowser
from queue import Empty, SimpleQueue
from nexus_exchange import engagement, cycle_history
from nexus_exchange.cycle_timer import CycleTimer
from nexus_exchange.engagement_reports import EngagementReports
from nexus_exchange.activity_feed import (ActivityFeed, ActivityMaintenanceRequired, finding_row,
                                          prepare_startup_activity, with_shortlist)
from nexus_exchange.activity_panel import ActivityPanel
from nexus_exchange.scout import render_notice
from nexus_exchange.research_queue import next_check, research_queue
from nexus_exchange.source_dashboard import SourceDashboard
from nexus_exchange.engagement_files import folder as work_folder, INBOX, OUTPUTS
from nexus_exchange.accounts_panel import install as install_accounts
from nexus_exchange.licensing_panel import install as install_licensing
from nexus_exchange.sam_accounting_panel import install as install_sam_accounting
from nexus_exchange.history_panel import install as install_history_panel
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from functools import partial
from uuid import uuid4
from nexus_exchange.event_store import EventStore
from nexus_exchange.runtime_guard import RuntimeGuard
from nexus_exchange.lead_store import LeadStore, ResultChangedError, SOURCES as LEAD_FORMATS
from nexus_exchange.owner_profile import ProfileChangedError, ProfileStore, PROFILE_SOURCES, profile_revision
from nexus_exchange.discovery_phrases import PUBLIC_SOURCES, CPV_PREFIXES, starter_profile
from nexus_exchange.checklist_store import ChecklistStore, context_for
from nexus_exchange.scenario_workspace import open_scenario_window
from nexus_exchange.operator_workspace import open_operator_window
from nexus_exchange.csv_workspace import open_csv_window
from nexus_exchange.ranking_workspace import open_ranking_window
from nexus_exchange.atlas_workspace import open_atlas_window
from nexus_exchange.atlas_sec_dispatch import SecTaskDispatcher
from nexus_exchange.scout_discovery import SOURCE_LABELS, open_discovery_window, load_profile, resolve_query, execute_discovery
from nexus_exchange.evidence import fingerprint, verify_reference, EvidenceError
from nexus_exchange.opportunity_archive import OpportunityArchive, capacity_message, rollover_message
from datetime import datetime, timezone, timedelta
from nexus_exchange.pipeline import evaluate_snapshots
from nexus_exchange.local_import import evaluate_file
from nexus_exchange.scenario_import import evaluate_scenario, prepare_scenario_file, inspect_scenario_files
from nexus_exchange.prepared_manifest import export_prepared_manifest
from nexus_exchange.trade_registry import TradeSource, catalog, official_url, readiness, source_tasks, KINDS
from nexus_exchange.trade_routes import ROUTES, route_assessment
from nexus_exchange.revenue_pathways import Mode, SOURCES, CHECKS, plan_lead, source_url
from nexus_exchange.sam_search import Query, search as search_sam, SearchError, notice_url
from nexus_exchange.ted_search import TedQuery, search as search_ted, notice_url as ted_notice_url
from nexus_exchange.fts_search import FtsQuery, search as search_fts, notice_url as fts_notice_url
from nexus_exchange.cf_search import CfQuery, search as search_cf, notice_url as cf_notice_url
from nexus_exchange.canada_search import CanadaStarterQuery, search as search_canada, notice_url as canada_notice_url
from nexus_exchange.usaspending_search import SpendingQuery, search as search_spending, award_url

def demo(*, halted=False):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    stamp = now.isoformat()
    release = dict(ocid="ocds-demo-1", id="demo-1", date=stamp,
        tender=dict(status="active", title="Synthetic procurement opportunity",
        tenderPeriod=dict(endDate=(now+timedelta(days=7)).isoformat()),
        value=dict(amount=1000,currency="USD")))
    return evaluate_snapshots("demo",[release],"https://example.org/demo",stamp,now=now,halted=halted)

class ScoutSearchHeld(RuntimeError):
    """Only fixed local capacity guidance can be shown to the operator."""


def require_search_space(leads, *, requires_receipt, stop):
    try:
        capacity = leads.capacity_status(requires_receipt=requires_receipt,
                                         halted=stop.is_set() if stop is not None else False)
        archive, receipts, _ = engagement.capacity_messages(capacity)
    except PermissionError:
        raise
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError):
        raise ScoutSearchHeld(engagement.CAPACITY_UNAVAILABLE) from None
    if stop is not None and stop.is_set():
        raise PermissionError("Search halted during capacity check.")
    if archive or receipts:
        raise ScoutSearchHeld(archive or receipts)


def run_logged(store, stop=None, archive=None, *, work=None, target="Offline screening", lead_store=None,discovery=None):
    task = uuid4().hex
    def record(state):
        store.append(dict(task_id=task,target=target,state=state,
            timestamp=datetime.now(timezone.utc).isoformat()))
    record("queued")
    if stop is not None and stop.is_set():
        record("cancelled")
        return ()
    record("running")
    try:
        if discovery is not None and lead_store is None:
            raise ValueError("Discovery receipt requires lead archive.")
        if lead_store is not None:
            require_search_space(lead_store, requires_receipt=discovery is not None, stop=stop)
        started = datetime.now(timezone.utc)
        result = (demo if work is None else work)(halted=stop.is_set() if stop is not None else False)
        if stop is not None and stop.is_set():
            record("cancelled")
            return ()
        if archive is not None:
            if any(getattr(item,"lineage",None) is not None for item in result):
                archive.record_reviews(result)
            else:
                archive.record(tuple(item.observation for item in result))
        if lead_store is not None:
            if type(result) is not dict or result.get("format") not in LEAD_FORMATS:
                raise ValueError("Search task did not return a supported source report.")
            receipt = None if discovery is None else dict(discovery, started_at=started, task_id=task)
            lead_store.record(result, now=datetime.now(timezone.utc), discovery=receipt,
                              halted=stop.is_set() if stop is not None else False,
                              halt_check=stop.is_set if stop is not None else None)
        if stop is not None and stop.is_set():
            record("cancelled")
            return ()
    except PermissionError:
        if stop is not None and stop.is_set():
            record("cancelled")
            return ()
        record("failed")
        raise
    except Exception:
        record("failed")
        raise
    record("succeeded")
    return result

def archive_report(path, *, now, query=""):
    """Bounded historical search; screening is current, not permission."""
    if type(query) is not str or len(query) > 256:
        raise ValueError("invalid search")
    rows = []
    seen = set()
    with OpportunityArchive.open_read_only(Path(path).absolute()) as archive:
        capacity = archive.capacity()
        rollover = archive.rollover_inventory()
        for item in archive.recent(now=now, limit=100):
            o = item.observation.opportunity
            latest = o.key not in seen
            seen.add(o.key)
            if query.casefold() not in " ".join((o.title,o.source,o.key,o.external_id)).casefold():
                continue
            pin = archive.match_latest_observation(item.observation, now=now) if latest else None
            # A filtered view must never promote a superseded observation.
            holds = list(item.screening.reasons)
            if not latest:
                holds.append("SUPERSEDED_ARCHIVE_OBSERVATION")
            rows.append(dict(key=o.key, title=o.title, source=o.source, source_url=o.source_url,
                external_id=o.external_id, published_at=item.observation.published_at.isoformat(),
                retrieved_at=o.retrieved_at.isoformat(), deadline=o.deadline.isoformat() if o.deadline else None,
                currency=o.currency, amount=str(o.amount) if o.amount is not None else None,
                eligible_for_review=item.screening.eligible_for_review, reasons=list(item.screening.reasons),
                research_queue=research_queue(holds),
                archive_observation_sha256=pin))
    return dict(scope="Historical observations; review only; no commercial authority",
        evaluated_at=now.isoformat(), search_scope="Newest 100 observations",
        capacity=capacity, rollover_inventory=rollover, rows=rows)

def saved_notice_text(row):
    """Keep every hold visible even if the first check ends the current review."""
    return "\n".join((next_check(row["blockers"]),
                      "Verification blockers: " + ", ".join(row["blockers"]),
                      "", render_notice(row)))


def archive_check_text(row):
    """Display the check from this exact archive snapshot, including filtered views."""
    reasons = ", ".join(row["reasons"]) or "None recorded"
    return ("Next check — " + row["research_queue"][0]["instruction"]
            + "\nScreening reasons: " + reasons)


def export_report(path, report):
    Path(path).write_text(json.dumps(report,ensure_ascii=True,indent=2),encoding="utf-8")

def main(*, data_directory=None, gui_smoke=False):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog
    from tkinter.scrolledtext import ScrolledText
    from nexus_exchange.cockpit import install_cockpit, fit_geometry, smoke_cockpit, action_menu, WorkspaceViewport
    from nexus_exchange.workspace_host import WorkspaceHost, install_identity, open_workspace
    root = tk.Tk()
    logo = install_identity(root)
    root.title("Nexus Exchange | Scout preview")
    root.geometry(fit_geometry(root,1120,820))
    directory = Path(data_directory) if data_directory is not None else Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "NexusExchange"
    root.minsize(540, 420)
    if gui_smoke:
        root.withdraw()
    elif sys.platform == "win32":
        root.state("zoomed")
    directory.mkdir(parents=True, exist_ok=True)
    try:
        stop=RuntimeGuard(directory)
    except Exception as exc:
        if gui_smoke:
            root.destroy()
            raise
        messagebox.showerror("Nexus Exchange startup blocked",
            "Local ownership, journal or halt state could not be validated. No research started. ("+type(exc).__name__+")",parent=root)
        root.destroy()
        return
    store=stop.events
    try:
        feed = prepare_startup_activity(stop)
    except ActivityMaintenanceRequired:
        # No normal workspaces, executor, timers, account setup or resume
        # controls are constructed while this owner holds the maintenance state.
        def close_maintenance():
            try:
                stop.close()
            except Exception:
                # close releases ownership in its finally path even when
                # halt persistence fails. Never admit research on this path.
                pass
            finally:
                root.destroy()
        if gui_smoke:
            close_maintenance()
            raise
        root.title("Nexus Exchange | Maintenance required")
        panel = ttk.Frame(root, padding=24)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Scout activity storage requires maintenance",
                  font=("Segoe UI", 13, "bold"), wraplength=490).pack(anchor="w", pady=(0, 12))
        ttk.Label(panel, text="No research started. Existing activity records could not be safely "
                  "recovered. Close Exchange, preserve a backup of the local data and obtain "
                  "maintenance review before restarting. Do not delete records to bypass validation.",
                  wraplength=490, justify="left").pack(anchor="w", pady=(0, 12))
        ttk.Button(panel, text="Close Exchange", command=close_maintenance).pack(anchor="w")
        root.protocol("WM_DELETE_WINDOW", close_maintenance)
        root.mainloop()
        return
    from weakref import WeakSet

    from nexus_exchange.scout_review import (
        ReviewJob, ReviewStrip, resolve_notice_details, resolve_receipt_notice, resolve_saved_notice,
        resolve_selected_notice, review_snapshot, require_review_snapshot, qualification_progress,
    )

    executor = ThreadPoolExecutor(max_workers=1)
    local_job = ReviewJob(executor, stop.is_set)
    strips: WeakSet[ReviewStrip] = WeakSet()

    def add_review(parent, snapshot, *, example=False):
        strip = ReviewStrip(root, parent, local_job, busy, snapshot, example=example)
        strips.add(strip)
        return strip
    future: Future | None = None
    engaged = False
    cycle_maintenance = False
    cycle_timer = CycleTimer(root.after, root.after_cancel)
    next_due = None
    activity_tick = None
    updates: SimpleQueue[str] = SimpleQueue()
    scenario_report: dict | None = None
    latest_results_window = None
    def other_busy():
        return (future is not None or local_job.pending() or stop.browser_process_pending()
                or stop.advisory_process_pending())
    sec_dispatch = SecTaskDispatcher(executor=executor, other_busy=other_busy, halt_check=stop.is_set)
    def busy():
        return sec_dispatch.pending() or other_busy()
    def close():
        if activity_tick is not None:
            root.after_cancel(activity_tick)
        try:
            stop.set()
        except Exception:
            pass  # In-memory halt is asserted even when persistence fails.
        try:
            cycle_timer.cancel()
        except tk.TclError:
            pass  # Ticket already invalidated; no stale Scout callback can run.
        local_job.cancel()
        sec_dispatch.close()
        executor.shutdown(wait=True, cancel_futures=True)
        stop.drain_browser_process()
        stop.drain_advisory_process()
        try:
            stop.close()
        finally:
            root.destroy()
    root.protocol("WM_DELETE_WINDOW", close)
    chrome=install_cockpit(root,command_deck=True)
    tabs = ttk.Notebook(chrome.content)
    tabs.pack(fill="both", expand=True, padx=6, pady=(0, 5))
    pages = {}
    for name in ("Home", "Research", "Reports", "Accounts", "Licensing", "Settings", "Help"):
        pages[name] = ttk.Frame(tabs, padding=(14, 10))
        tabs.add(pages[name], text=name)
    tabs.enable_traversal()
    tools_host = WorkspaceHost(tabs)
    home, research, reports, accounts, licensing, settings, help_page = pages.values()
    refresh_licensing = lambda: None  # Installed after runtime controls exist.

    def heading(parent, text):
        ttk.Label(parent, text=text, style="Section.TLabel", font=("Segoe UI", 13, "bold")).pack(anchor="w", pady=(5, 3))

    def action_row(parent):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(0, 7))
        return row

    heading(home, "Scout overview")
    ttk.Label(home, text="Engage uses built-in EU, UK and Canada public-search presets (or your saved sources), then repeats hourly. Saved findings remain available.",
              wraplength=440, justify="left").pack(anchor="w", pady=(0, 7))
    home_actions = action_row(home)
    cycle_status = ttk.Label(home, wraplength=490, justify="left")
    cycle_status.pack(anchor="w", pady=(0, 6))
    home_sources = SourceDashboard(home, SOURCE_LABELS, activity_factory=ActivityPanel,
                                   on_browse=lambda source: browse_leads(initial_source=source),
                                    on_notice=lambda source, notice: open_home_notice(source, notice))
    home_live = home_sources.activity
    def open_work_folder(name):
        try:
            if not webbrowser.open(work_folder(directory, name).as_uri()):
                raise OSError()
        except (OSError, ValueError):
            messagebox.showinfo(name, f"Work folder: {directory / name}", parent=root)

    review = EngagementReports(reports, open_work_folder, cycle_history.CycleHistory(store.db),
                               directory=directory, blocked=lambda: council_blocked(),
                               open_notice=lambda row: show_notice_details(row))
    report_actions = review.actions
    result_panel = ttk.Frame(review.tabs)
    output = ScrolledText(result_panel, width=1, height=4, wrap="word", padx=8, pady=4)
    output.pack(fill="both", expand=True)
    output.configure(state="disabled")
    version = None
    latest_brief = None

    def refresh():
        nonlocal version
        revision = (store.db.execute("PRAGMA data_version").fetchone()[0], store.db.total_changes, next_due, latest_brief and latest_brief["finished"])
        if revision == version:
            return
        source_rows = feed.snapshot()
        rows = with_shortlist(source_rows, latest_brief)
        if next_due is not None:
            rows.insert(0, ("next-cycle", "Pending", "Next Scout cycle",
                            "Scheduled for " + next_due.astimezone().strftime("%H:%M %Z") + " while the application is open.",
                            (next_due - timedelta(hours=1)).isoformat()))
        home_sources.display(source_rows, rows)
        review.activity.display(rows)
        version = revision

    sync_history_admission = lambda: None  # Panel is installed after the first tick.
    def tick():
        nonlocal activity_tick
        try:
            sync_history_admission()
            sec_dispatch.poll()
            refresh()
        finally:
            activity_tick = root.after(300, tick)
    tick()

    def select_result():
        if str(result_panel) not in review.tabs.tabs():
            review.tabs.add(result_panel, text="Task result")
        tabs.select(reports)
        review.tabs.select(result_panel)

    def clear_embedded():
        nonlocal latest_results_window
        if latest_results_window is not None and latest_results_window.winfo_exists():
            latest_results_window.destroy()
        latest_results_window = None
        output.pack(fill="both", expand=True)

    def show_result_panel():
        clear_embedded()
        select_result()

    def worker(work=None, target="Offline screening", scenario=False, discovery=None, *, scout=False):
        local = EventStore(directory / "events.sqlite3")
        try:
            if scout or discovery is not None:
                try:
                    store = LeadStore(directory / "scout-leads.sqlite3")
                except (sqlite3.Error, OSError, ValueError):
                    raise ScoutSearchHeld(engagement.CAPACITY_UNAVAILABLE) from None
                with store as leads:
                    result = run_logged(local, stop, work=work, target=target, lead_store=leads,discovery=discovery)
                    if isinstance(result, dict) and result.get("format") in LEAD_FORMATS and not stop.is_set():
                        source = LEAD_FORMATS[result["format"]][0]
                        ActivityFeed(local.db).put("manual", [finding_row(source, SOURCE_LABELS[source], r)
                                                for r in result["leads"]], datetime.now(timezone.utc))
                    return result
            if scenario:
                return run_logged(local, stop, work=work, target=target)
            with OpportunityArchive(directory / "archive.sqlite3") as archive:
                return run_logged(local, stop, archive, work=work, target=target)
        finally:
            local.close()
    def run(work=None, target="Offline screening", scenario=False, discovery=None, *, scout=False):
        nonlocal future, scenario_report
        if stop.is_set() or busy():
            return
        launch.configure(state="disabled")
        importer.configure(state="disabled")
        simulator.configure(state="disabled")
        preparer.configure(state="disabled")
        reference_inspector.configure(state="disabled")
        for button in diagnostic_buttons:
            button.configure(state="disabled")
        scenario_report = None
        exporter.configure(state="disabled")
        manifest_exporter.configure(state="disabled")
        show_result_panel()
        output.configure(state="normal")
        output.delete("1.0", "end")
        output.insert("end", f"Running {target}…")
        output.configure(state="disabled")
        future = executor.submit(worker, work, target, scenario, discovery, scout=scout)
        poll(future)
    def poll(pending: Future):
        nonlocal future, scenario_report, latest_results_window
        if pending is not future:
            return
        refresh()
        if not pending.done():
            root.after(100, poll, pending)
            return
        output.configure(state="normal")
        output.delete("1.0","end")
        try:
            result = pending.result()
            if stop.is_set():
                output.insert("end","Research halted. Task output withheld; no automatic replay.")
                return
            if type(result) is dict:
                scenario_report = result
                if result.get("format") in LEAD_FORMATS:
                    latest_results_window = show_source_results(scenario_report, embed=True)
                else:
                    output.insert("end",json.dumps(result,ensure_ascii=True,indent=2))
                exporter.configure(state="normal")
                if result.get("format") == "nexus-prepared-deal-v1":
                    manifest_exporter.configure(state="normal")
            for item in (() if type(result) is dict else result):
                o=item.observation.opportunity
                output.insert("end",f"{o.title}\nValue: {o.currency} {o.amount}\nReview eligible: {item.screening.eligible_for_review}\nReasons: {item.screening.reasons}\n{next_check(item.screening.reasons)}\nHistorical observation; source assertions are unverified.\n")
        except ScoutSearchHeld as exc:
            output.insert("end", f"Search not attempted. {exc}")
        except Exception as exc:
            output.insert("end",f"Task failed: {str(exc) if type(exc) is SearchError else type(exc).__name__}")
        finally:
            refresh()
            output.configure(state="disabled")
            future = None
            if not stop.is_set():
                launch.configure(state="normal")
                importer.configure(state="normal")
                simulator.configure(state="normal")
                preparer.configure(state="normal")
                reference_inspector.configure(state="normal")
                for button in diagnostic_buttons:
                    button.configure(state="normal")
    def show_halted(message):
        nonlocal scenario_report, engaged, next_due
        sec_dispatch.cancel()
        local_job.cancel()
        for strip in list(strips):
            strip.clear()
        engaged = False
        next_due = None
        try:
            cycle_timer.cancel()
        except tk.TclError:
            message += " · Timer cancellation failed; callback invalidated."
        engage_button.configure(text="Engage", state="disabled" if cycle_maintenance else "normal")
        cycle_status.configure(text=("Maintenance required. Close and review local storage before restarting."
                                     if cycle_maintenance else "Paused. Select Engage to start a new cycle."))
        scenario_report=None
        clear_embedded()
        exporter.configure(state="disabled")
        manifest_exporter.configure(state="disabled")
        output.configure(state="normal")
        output.delete("1.0","end")
        output.configure(state="disabled")
        if str(result_panel) in review.tabs.tabs():
            review.tabs.forget(result_panel)
        launch.configure(state="disabled")
        importer.configure(state="disabled")
        simulator.configure(state="disabled")
        preparer.configure(state="disabled")
        reference_inspector.configure(state="disabled")
        for button in diagnostic_buttons:
            button.configure(state="disabled")
        halt_status.configure(text=message)
        sync_history_admission()
        refresh_licensing()
    def halt():
        message="HALTED — new tasks blocked"
        try:
            stop.set()
        except Exception:
            message="HALTED — persistence fault; restart and recover before resuming"
        show_halted(message)
    def council_blocked():
        return stop.is_set() or busy()
    def council_action(action,plan_id,**inputs):
        if council_blocked():
            raise PermissionError("Council halted or desktop worker active")
        try:
            if action=="award_revision_context" and set(inputs)=={"award_id","confirmed"}:
                return stop.inspect_award_revision_context(plan_id,**inputs)
            if action=="advisory_prepare" and not inputs:
                return stop.prepare_advisory_process(plan_id)
            if action=="advisory_start":
                return start_advisory(plan_id,**inputs)
            if inputs:
                raise ValueError("unexpected Council action inputs")
            return stop.council_action(action,plan_id)
        finally:
            if stop.is_set():
                show_halted("HALTED — Council blocked; recover interrupted attempts before explicit resume.")
    def start_advisory(plan_id,*,preview_id,confirmed):
        nonlocal scenario_report
        if council_blocked():
            raise PermissionError("Advisory halted or desktop worker active")
        ticket=stop.start_prepared_advisory_process(plan_id,preview_id,confirmed=confirmed)
        # Root owns collection even if the initiating Council window closes.
        root.after(25,advisory_poll,dict(ticket))
        scenario_report=None
        exporter.configure(state="disabled")
        manifest_exporter.configure(state="disabled")
        for button in (launch,importer,simulator,preparer,reference_inspector,*diagnostic_buttons):
            button.configure(state="disabled")
        show_result_panel()
        output.configure(state="normal")
        output.delete("1.0","end")
        output.insert("end","Synthetic advisory running — no model or external action.")
        output.configure(state="disabled")
        halt_status.configure(text="Synthetic advisory running — Emergency halt available.")
        return ticket

    def advisory_poll(ticket):
        try:
            report=stop.poll_advisory_process()
            if report is None:
                root.after(25,advisory_poll,ticket)
                return
            if not stop.is_set():
                from nexus_exchange.council_workspace import validate_advisory_completion
                validate_advisory_completion(report,ticket)
                show_result_panel()
                output.configure(state="normal")
                output.delete("1.0","end")
                output.insert("end","SYNTHETIC ADVISORY — historical local fixture only; no model or authority.\n"
                              +json.dumps(report,ensure_ascii=True,indent=2))
                output.configure(state="disabled")
        except Exception:
            if not stop.is_set():
                try:
                    stop.set()
                except Exception:
                    pass
        if stop.is_set():
            show_halted("HALTED — advisory result withheld; review recovery before explicit resume.")
        else:
            for button in (launch,importer,simulator,preparer,reference_inspector,*diagnostic_buttons):
                button.configure(state="normal")
            halt_status.configure(text="Synthetic advisory completed — commercial actions disabled.")

    def operator_action(action,plan_id,**inputs):
        if council_blocked():
            raise PermissionError("Operator halted or desktop worker active")
        try:
            if action=="advisory_history_prepare" and set(inputs)=={"history_entries"}:
                return stop.prepare_advisory_process(plan_id,history_entries=inputs["history_entries"])
            if action=="advisory_history_start" and set(inputs)=={"preview_id","confirmed"}:
                return start_advisory(plan_id,**inputs)
            if action in ("quote_history_list", "quote_history_retain", "quote_history_forget",
                          "quote_history_council_recall"):
                return stop.quote_history_action(action.removeprefix("quote_history_"),plan_id,**inputs)
            return stop.operator_action(action,plan_id,**inputs)
        finally:
            if stop.is_set():
                show_halted("HALTED — Operator blocked; review runtime before explicit resume.")
    def csv_action(action,plan_id,**inputs):
        if council_blocked():
            raise PermissionError("Operator halted or desktop worker active")
        try:
            if action in ("sim_preview","sim_create","sim_find","sim_history","sim_payment","sim_cashflow","sim_lifecycle"):
                return stop.simulated_invoice_action(action[4:],plan_id,**inputs)
            if action in ("list","history","note"):
                return stop.csv_obligation_action(action,plan_id,**inputs)
            if action=="scoped_preflight":
                return stop.preflight_scoped_service_files(plan_id,**inputs)
            if action=="scoped_preview":
                return stop.preview_scoped_service_files(plan_id,**inputs)
            if action=="scoped_export":
                return stop.export_scoped_service_files(plan_id,**inputs)
            if action=="scoped_register":
                return stop.register_scoped_service_files(plan_id,**inputs)
            return stop.csv_file_action(action,plan_id,**inputs)
        finally:
            if stop.is_set():
                show_halted("HALTED — Operator blocked; review runtime before explicit resume.")
    diagnostic_activity = None
    def mark_activity(key, title, state, detail):
        feed.put(key, [(key, state, title, detail)], datetime.now(timezone.utc))

    def browser_diagnostic(fixture_id):
        nonlocal scenario_report, diagnostic_activity
        if council_blocked():
            return False
        show_result_panel()
        scenario_report=None
        exporter.configure(state="disabled")
        manifest_exporter.configure(state="disabled")
        output.configure(state="normal")
        output.delete("1.0","end")
        output.insert("end","Scout owned fixture process running — no network or browser engine.")
        output.configure(state="disabled")
        try:
            stop.start_browser_process(fixture_id,confirmed=True)
        except Exception:
            if stop.is_set():
                show_halted("HALTED — Scout diagnostic could not start.")
            else:
                output.configure(state="normal")
                output.delete("1.0","end")
                output.insert("end","Scout diagnostic blocked.")
                output.configure(state="disabled")
            return False
        for button in (launch,importer,simulator,preparer,reference_inspector,*diagnostic_buttons):
            button.configure(state="disabled")
        diagnostic_activity = uuid4().hex
        mark_activity(diagnostic_activity, "Local Scout diagnostic", "Engaged", "Running the selected offline fixture.")
        halt_status.configure(text="Scout diagnostic running — Emergency halt available.")
        root.after(25,browser_poll)
        return True
    def browser_poll():
        nonlocal diagnostic_activity
        failed = False
        try:
            report=stop.poll_browser_process()
            if report is None:
                root.after(25,browser_poll)
                return
            if not stop.is_set():
                output.configure(state="normal")
                output.delete("1.0","end")
                output.insert("end","SCOUT OFFLINE PROCESS DIAGNOSTIC — synthetic data, no browser or network.\n"
                              +json.dumps(report,ensure_ascii=True,indent=2))
                output.configure(state="disabled")
        except Exception:
            failed = not stop.is_set()
            if not stop.is_set():
                try:
                    stop.set()
                except Exception:
                    pass
        if diagnostic_activity:
            state = "Needs attention" if failed else "Stopped" if stop.is_set() else "Completed"
            mark_activity(diagnostic_activity, "Local Scout diagnostic", state, "Offline fixture process finished.")
            diagnostic_activity = None
        if stop.is_set():
            show_halted("HALTED — Scout diagnostic drained; explicit offline resume required.")
        else:
            for button in (launch,importer,simulator,preparer,reference_inspector,*diagnostic_buttons):
                button.configure(state="normal")
            halt_status.configure(text="Offline ready — commercial actions disabled")
    def recover_council():
        if busy() or not stop.is_set():
            halt_status.configure(text="Halt and wait for workers to drain before Council recovery.")
            return None
        try:
            result=stop.recover_council()
        except Exception:
            halt_status.configure(text="HALTED — Council recovery failed; restart and review storage.")
            return None
        halt_status.configure(text=f"HALTED — {result['recovered']} Council attempts reconciled, "
            f"{result['escalated']} escalated; Resume offline explicitly.")
        return result
    def recover_advisory():
        if busy() or not stop.is_set():
            halt_status.configure(text="Halt and wait for workers to drain before advisory recovery.")
            return None
        try:
            result=stop.recover_advisory()
        except Exception:
            halt_status.configure(text="HALTED — advisory recovery blocked. Review storage and worker cleanup; do not delete local data.")
            return None
        halt_status.configure(text=f"HALTED — {result['recovered']} advisory attempts reconciled, "
            f"{result['escalated']} escalated; Resume offline explicitly.")
        return result
    def resume():
        if cycle_maintenance:
            halt_status.configure(text="HALTED — Scout storage requires maintenance and a new startup review.")
            return
        if busy():
            halt_status.configure(text="Wait for interrupted worker to finish; then resume offline.")
            return
        try:
            stop.resume()
        except Exception:
            halt_status.configure(text="HALTED — recovery or local persistence requires review")
            return
        for strip in list(strips):
            strip.refresh()
        sync_history_admission()
        launch.configure(state="normal")
        importer.configure(state="normal")
        simulator.configure(state="normal")
        preparer.configure(state="normal")
        reference_inspector.configure(state="normal")
        for button in diagnostic_buttons:
            button.configure(state="normal")
        halt_status.configure(text="Offline ready — commercial actions disabled")
        refresh_licensing()
    def import_file():
        if stop.is_set() or busy():
            return
        path = filedialog.askopenfilename(parent=root,filetypes=[("Compiled snapshot manifest","*.json")])
        if path:
            run(partial(evaluate_file,path),target="Local compiled snapshot import")
    def import_scenario():
        if stop.is_set() or busy():
            return
        path = filedialog.askopenfilename(parent=root,filetypes=[("Deal scenario JSON","*.json")])
        if path:
            run(partial(evaluate_scenario,path,directory / "archive.sqlite3"),
                target="Offline deal simulation",scenario=True)
    def prepare_scenario():
        if stop.is_set() or busy():
            return
        path = filedialog.askopenfilename(parent=root,
            filetypes=[("Deal declarations JSON", "*.json")])
        if path:
            run(partial(prepare_scenario_file, path, directory / "archive.sqlite3"),
                target="Prepare offline V4 deal scenario", scenario=True)
    def inspect_references():
        if stop.is_set() or busy():
            return
        paths = filedialog.askopenfilenames(parent=root,
            title="Select scenario manifests, prepared bundles or reports",
            filetypes=[("Scenario reference JSON", "*.json")])
        if not paths or stop.is_set() or busy():
            return
        run(partial(inspect_scenario_files, paths, directory / "archive.sqlite3",
                    halt_check=stop.is_set),
            target="Selected historical reference inventory", scenario=True)
    def export_scenario():
        if scenario_report is None or stop.is_set():
            return
        path = filedialog.asksaveasfilename(parent=root,defaultextension=".json",
            filetypes=[("JSON","*.json")],initialfile="nexus-report.json")
        if path and not stop.is_set() and scenario_report is not None:
            try:
                export_report(path,scenario_report)
            except OSError as exc:
                messagebox.showerror("Export failed",type(exc).__name__,parent=root)
    def export_manifest():
        bundle = scenario_report
        if (stop.is_set() or busy() or type(bundle) is not dict
                or bundle.get("format") != "nexus-prepared-deal-v1"):
            return
        path = filedialog.asksaveasfilename(parent=root, defaultextension=".json",
            filetypes=[("V4 scenario JSON", "*.json")], initialfile="nexus-scenario-v4.json")
        # A modal dialog may process queued events. Never export a replaced
        # report or a result after halt/busy state changes.
        if not path or stop.is_set() or busy() or scenario_report is not bundle:
            return
        try:
            export_prepared_manifest(path, bundle, halted=stop.is_set())
        except FileExistsError:
            messagebox.showerror("Export failed", "Choose a new filename; existing files are not overwritten.", parent=root)
        except (OSError, ValueError, PermissionError) as exc:
            messagebox.showerror("Export failed", type(exc).__name__, parent=root)
    def show_source_results(report, *, embed=False):
        if embed:
            output.pack_forget()
            window = ttk.Frame(result_panel)
            window.pack(fill="both", expand=True)
            content = ttk.Frame(window)
            content.pack(fill="both", expand=True)
        source_format=report.get("format","nexus-sam-research-v1")
        label,link_for={
            "nexus-sam-research-v1":("SAM",notice_url),
            "nexus-ted-research-v1":("TED",ted_notice_url),
            "nexus-fts-research-v1":("UK Find a Tender",fts_notice_url),
            "nexus-cf-research-v1":("UK Contracts Finder",cf_notice_url),
            "nexus-canada-research-v1":("CanadaBuys",canada_notice_url),
            "nexus-usaspending-research-v1":("USAspending award intelligence",award_url),
        }[source_format]
        if not embed:
            window, content = open_workspace(root, label + " research leads", 1050, 700)
        count = sum(lead["research_candidate"] for lead in report["leads"])
        ttk.Label(content,text=f"{report['returned']} notices | {count} research candidates | {report['requests']} requests").pack(pady=6)
        ttk.Label(content,text="No lead is approved for execution. Unknown cash exposure blocks Genesis.",wraplength=1000).pack()
        if source_format == "nexus-canada-research-v1":
            scanned, matched = report.get("source_row_count"), report.get("reported_total")
            if type(scanned) is int and type(matched) is int and 0 <= matched <= scanned:
                ttk.Label(content,text=engagement.source_coverage_detail("canada",report),wraplength=950).pack()
        if report.get("truncated"):
            ttk.Label(content,text="Search capped by request or result budget; coverage incomplete.").pack()
        if source_format=="nexus-usaspending-research-v1":
            ttk.Label(content,text="Historical prime awards, NOT open subcontracting offers. Verify actual demand.").pack()
        if source_format=="nexus-canada-research-v1":
            ttk.Label(content,text="Daily dataset snapshot; verify the original tender and exact closing timezone.").pack()
        if source_format in ("nexus-fts-research-v1","nexus-cf-research-v1"):
            ttk.Label(content,text="Historical releases only. The complete procurement lifecycle is not compiled.").pack()
        tree_area = ttk.Frame(content)
        tree_area.pack(fill="both", expand=True, padx=6, pady=3)
        tree=ttk.Treeview(tree_area,columns=("title","deadline","state"),show="headings",height=4)
        ybar = ttk.Scrollbar(tree_area, orient="vertical", command=tree.yview)
        xbar = ttk.Scrollbar(tree_area, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        xbar.pack(side="bottom", fill="x")
        ybar.pack(side="right", fill="y")
        for col,label,width in (("title","Opportunity",510),("deadline","Deadline / reported date",200),("state","Research status",170)):
            tree.heading(col,text=label)
            tree.column(col,width=width,anchor="w")
        tree.pack(fill="both",expand=True)
        leads = report["leads"]
        for index, lead in enumerate(leads):
            tree.insert("","end",iid=str(index),values=(lead["title"],lead["deadline"] or lead.get("earliest_deadline_date") or "Unverified",
                "Award intelligence" if source_format=="nexus-usaspending-research-v1" else "Review candidate" if lead["research_candidate"] else "Blocked"))
        details=ScrolledText(content,height=15,wrap="word",state="disabled")
        details.pack(fill="both",expand=True,padx=12,pady=8)
        def selected_index():
            selection = tree.selection()
            return int(selection[0]) if selection else None
        def display(event=None):
            index = selected_index()
            selected_review.clear()
            message.configure(text="")
            state = "disabled" if index is None else "normal"
            review_button.configure(state=state)
            notice_button.configure(state=state)
            details.configure(state="normal")
            details.delete("1.0","end")
            if index is None:
                details.insert("end", "Select a notice to review." if leads else
                               "This search returned no notices. In Research, open Plan a search to try a different service or source.")
            else:
                lead = leads[index]
                lines=[next_check(lead["blockers"]), lead["title"],"Notice ID: "+lead["notice_id"],
                    "Source: "+lead["source_url"],"Blockers: "+", ".join(lead["blockers"]),
                    "", "TO DO — evidence required"]
                if "award_metadata" in lead:
                    lines[4:4]=[f"{k}: {v or 'Unknown'}" for k,v in lead["award_metadata"].items()]
                lines.extend("[ ] "+task["instruction"] for task in lead["todo"])
                details.insert("end","\n".join(lines))
            details.configure(state="disabled")
        def open_notice():
            index = selected_index()
            if index is not None and not stop.is_set():
                lead = leads[index]
                try:
                    webbrowser.open(link_for(lead["notice_id"]),new=2)
                except (ValueError,OSError):
                    messagebox.showerror("Browser unavailable","Unable to open official notice.",parent=window)
        def current_result(index):
            return resolve_selected_notice(directory, report, index, now=datetime.now(timezone.utc),
                                           halted=stop.is_set())

        def review_checklist():
            index = selected_index()
            if index is None:
                return
            try:
                row = current_result(index)
                checklist_window(row, window, previous=content if embed else None)
            except PermissionError:
                message.configure(text="Select Resume offline in the main window, then reopen the checklist.")
            except ResultChangedError:
                message.configure(text="This result no longer matches the saved notice. Open Research → Browse leads to review the latest copy.")
            except (ValueError, OSError, sqlite3.Error):
                message.configure(text="The checklist could not be opened. Check the saved notice in Research → Browse leads.")

        actions = ttk.Frame(content)
        actions.pack(before=tree_area, anchor="w", padx=12, pady=4)
        review_button = ttk.Button(actions, text="Review checklist", command=review_checklist)
        review_button.pack(side="left")
        notice_button = ttk.Button(actions, text="Open selected official notice", command=open_notice)
        notice_button.pack(side="left", padx=5)
        message = ttk.Label(content, wraplength=800, justify="left")
        message.pack(before=tree_area, anchor="w", padx=12)
        def selected_holds():
            position = selected_index()
            if position is None:
                raise ValueError("No selected notice")
            # Check the same committed observation and preferences again on delivery.
            identity, holds = review_snapshot(current_result(position))
            return (position, identity), holds

        selected_review = add_review(content, selected_holds)
        if leads:
            selected_review.frame.pack(before=tree_area, fill="x", padx=12, pady=4)
        tree.bind("<<TreeviewSelect>>",display)
        if leads:
            tree.selection_set("0")
        display()
        return window
    def trade_routes_window():
        window, content = open_workspace(root, "Nexus Exchange | Commercial routes", 1050, 700)
        ttk.Label(content,text="Commercial routes — research and compliance only",font=("Segoe UI",16)).pack(pady=8)
        ttk.Label(content,text="No route grants authority or establishes zero cash exposure.").pack()
        tree=ttk.Treeview(content,columns=("route","model","capital","gate"),show="headings",height=12)
        for key,label,width in (("route","Commercial route",300),("model","Revenue model",265),("capital","Capital status",145),("gate","Review gate",160)):
            tree.heading(key,text=label)
            tree.column(key,width=width,anchor="w")
        tree.pack(fill="x",padx=12,pady=8)
        view=ScrolledText(content,height=10,wrap="word",state="disabled")
        view.pack(fill="both",expand=True,padx=12,pady=8)
        if not stop.is_set():
            for route in ROUTES:
                tree.insert("","end",iid=route.key,values=(route.description,route.revenue_model,route.capital,route.gate))
        def show(event=None):
            selection=tree.selection()
            view.configure(state="normal")
            view.delete("1.0","end")
            try:
                if selection:
                    assessment=route_assessment(selection[0],halted=stop.is_set())
                    route=assessment["route"]
                    view.insert("end","\n".join([route.description,route.requirement,
                        "Cash exposure: unknown","Execution eligible: no","External authority: none"]))
                else:
                    view.insert("end","Select a route.")
            except PermissionError:
                view.insert("end","Halted. Resume offline research.")
            view.configure(state="disabled")
        tree.bind("<<TreeviewSelect>>",show)
        if tree.get_children():
            tree.selection_set(tree.get_children()[0])
        show()
        return window
    def trade_catalog():
        from nexus_exchange.fx_reference import CURRENCIES, fetch_reference
        from nexus_exchange.sec_company import fetch_company, normalize_cik, _declared_agent
        window, content = open_workspace(root, "Nexus Exchange | Scout global trade catalog", 1050, 760)
        ttk.Label(content,text="SCOUT — Global trade sources",font=("Segoe UI",18)).pack(pady=8)
        ttk.Label(content,text="Documented sources, not connected accounts or verified revenue. SAM pilot is separate.").pack()
        filters=ttk.Frame(content)
        filters.pack(fill="x",padx=12,pady=8)
        kind=tk.StringVar(value="All")
        query=tk.StringVar(value="")
        ttk.Label(filters,text="Income type").pack(side="left")
        ttk.Combobox(filters,textvariable=kind,values=["All",*KINDS],state="readonly",width=18).pack(side="left",padx=6)
        ttk.Entry(filters,textvariable=query,width=40).pack(side="left",padx=6)
        tree=ttk.Treeview(content,columns=("name","sector","access","priority"),show="headings",height=10)
        for col,label,width in (("name","Source",265),("sector","Market",210),
                ("access","Access pathway",170),("priority","Integration priority",120)):
            tree.heading(col,text=label)
            tree.column(col,width=width,anchor="w")
        tree.pack(fill="x",padx=12,pady=6)
        details=ScrolledText(content,height=15,wrap="word",state="disabled")
        details.pack(fill="both",expand=True,padx=12,pady=8)
        rows: dict[str, TradeSource] = {}
        def write_details(value):
            details.configure(state="normal")
            details.delete("1.0","end")
            details.insert("end",value)
            details.configure(state="disabled")
        def selected():
            selection=tree.selection()
            return rows.get(selection[0]) if selection else None
        def display(event=None):
            source=selected()
            if source is None:
                write_details("Select a source to inspect its documented access and required checks.")
                return
            try:
                status=readiness(source.id,halted=stop.is_set())
                tasks=source_tasks(source.id,halted=stop.is_set())
                write_details("\n".join([source.name,source.scope,"Income category: "+source.kind,
                    "Integration status: "+status["adapter_status"],"Cash exposure: unknown",
                    "External authority: none",source.evidence,"","TO DO — source prerequisites",
                    *("[ ] "+task for task in tasks)]))
            except PermissionError:
                write_details("Halted. Resume offline research to inspect this source.")
        def reload():
            rows.clear()
            for item in tree.get_children():
                tree.delete(item)
            try:
                sources=catalog(kind=None if kind.get()=="All" else kind.get(),
                    query=query.get(),halted=stop.is_set())
                for source in sources:
                    rows[source.id]=source
                    tree.insert("","end",iid=source.id,values=(source.name,source.sector,source.access,source.priority))
                if rows:
                    tree.selection_set(next(iter(rows)))
                    display()
                else:
                    write_details("No matching curated sources.")
            except (ValueError,PermissionError):
                write_details("Invalid search or halted research.")
        def open_selected(evidence=False):
            source=selected()
            if source is None:
                return
            try:
                webbrowser.open(official_url(source.id,evidence=evidence,halted=stop.is_set()),new=2)
            except (ValueError,PermissionError,OSError):
                write_details("Source opening unavailable or halted.")
        def run_ted():
            source=selected()
            if source is None or source.id!="ted":
                write_details("Select EU TED before starting its keyless search.")
                return
            if stop.is_set() or busy():
                write_details("Halted or busy. Resume or finish the current task first.")
                return
            prefix=simpledialog.askstring("TED public search",
                "CPV prefix (2–8 digits; 72 = IT services, 79 = business services).",initialvalue="72",parent=window)
            if prefix is None:
                return
            today=datetime.now(timezone.utc).date()
            request=TedQuery(prefix,today-timedelta(days=14),today)
            try:
                request.parameters(datetime.now(timezone.utc))
            except ValueError:
                write_details("Invalid CPV prefix.")
                return
            if not messagebox.askyesno("Authorize one TED search",
                    "Search public EU TED notices? Up to three read-only requests; no account, bid or spending.",
                    parent=window):
                return
            def work(*,halted):
                if halted is not False:
                    raise PermissionError("HALTED_OR_UNKNOWN")
                return search_ted(request,approved=True,halt_check=stop.is_set)
            run(work,target="TED public notice discovery", scout=True)
            write_details("Search requested. See main dashboard for results.")
        def run_fts():
            source=selected()
            if source is None or source.id!="uk_tender":
                write_details("Select UK Find a Tender before starting its public search.")
                return
            if stop.is_set() or busy():
                write_details("Halted or busy. Resume or finish the current task first.")
                return
            if not messagebox.askyesno("Authorize one UK procurement search",
                    "Collect UK Find a Tender public releases from the last 24 hours? Up to three read-only requests; no account, bid or spending.",
                    parent=window):
                return
            now=datetime.now(timezone.utc).replace(microsecond=0)
            request=FtsQuery(now-timedelta(days=1),now)
            def work(*,halted):
                if halted is not False:
                    raise PermissionError("HALTED_OR_UNKNOWN")
                return search_fts(request,approved=True,halt_check=stop.is_set)
            run(work,target="UK public release discovery", scout=True)
            write_details("Search requested. See main dashboard for results.")
        def run_canada():
            source=selected()
            if source is None or source.id!="canada":
                write_details("Select CanadaBuys before starting its public dataset search.")
                return
            if stop.is_set() or busy():
                write_details("Halted or busy. Resume or finish the current task first.")
                return
            request=CanadaStarterQuery(include_general=True)
            if not messagebox.askyesno("Authorize one CanadaBuys download",
                    "Download the official daily open tender dataset, prioritize bilingual service matches and include other reported-open tenders? One read-only request, up to 32 MiB. No account, bid or spending.",
                    parent=window):
                return
            def work(*,halted):
                if halted is not False:
                    raise PermissionError("HALTED_OR_UNKNOWN")
                return search_canada(request,approved=True,halt_check=stop.is_set)
            run(work,target="CanadaBuys public tender discovery", scout=True)
            write_details("Search requested. See main dashboard for results.")
        def run_spending():
            source=selected()
            if source is None or source.id!="usaspending":
                write_details("Select USAspending to research historical prime contractors.")
                return
            if stop.is_set() or busy():
                write_details("Halted or busy. Resume or finish the current task first.")
                return
            code=simpledialog.askstring("USAspending contractor research",
                "Enter a six-digit NAICS code (541511 = custom computer programming).",initialvalue="541511",parent=window)
            if code is None:
                return
            now=datetime.now(timezone.utc)
            request=SpendingQuery(code,now.date()-timedelta(days=90),now.date())
            try:
                request.parameters(now)
            except ValueError:
                write_details("Enter a valid six-digit NAICS code.")
                return
            if not messagebox.askyesno("Authorize USAspending public search",
                    "Research prime contract awards signed in the last 90 days? Up to three read-only requests. No account, outreach, bid or spending.",
                    parent=window):
                return
            def work(*,halted):
                if halted is not False:
                    raise PermissionError("HALTED_OR_UNKNOWN")
                return search_spending(request,approved=True,halt_check=stop.is_set)
            run(work,target="USAspending contractor research", scout=True)
            write_details("Research requested. See the dashboard for results.")
        def run_cf():
            source=selected()
            if source is None or source.id!="uk_contracts":
                write_details("Select UK Contracts Finder to research official service releases.")
                return
            if stop.is_set() or busy():
                write_details("Halted or busy. Resume or finish the current task first.")
                return
            prefix=simpledialog.askstring("Contracts Finder","Local CPV prefix (72 IT services; 79 business services).",initialvalue="72",parent=window)
            if prefix is None:
                return
            hours=simpledialog.askinteger("Contracts Finder","Publication window in hours (1–24). Use a shorter window if capped.",initialvalue=6,minvalue=1,maxvalue=24,parent=window)
            if hours is None:
                return
            now=datetime.now(timezone.utc).replace(microsecond=0)
            request=CfQuery(now-timedelta(hours=hours),now,prefix)
            try:
                request.parameters(now)
            except ValueError:
                write_details("Invalid publication window or CPV prefix.")
                return
            if not messagebox.askyesno("Authorize one Contracts Finder search",
                    "Fetch one public release page, up to 50 records and 4 MiB. All stages retained for contrary evidence; CPV filter is local. No bid, account or spending.",parent=window):
                return
            def work(*,halted):
                if halted is not False:
                    raise PermissionError("HALTED_OR_UNKNOWN")
                return search_cf(request,approved=True,halt_check=stop.is_set)
            run(work,target="UK Contracts Finder public release discovery", scout=True)
            write_details("Search requested. See main dashboard; original notice and terms require review.")
        def run_fx():
            source=selected()
            if source is None or source.id!="frankfurter":
                write_details("Select Frankfurter FX for a reference conversion.")
                return
            if stop.is_set() or busy():
                write_details("Halted or busy. Resume or finish the current task first.")
                return
            base=simpledialog.askstring("Reference FX","Source currency: "+", ".join(c for c in CURRENCIES if c!="USD"),
                                        initialvalue="EUR",parent=window)
            if base is None or base not in CURRENCIES or base=="USD":
                return
            amount=simpledialog.askstring("Reference FX","Hypothetical amount (decimal, no commas). Not sent to provider.",
                                           initialvalue="1000",parent=window)
            if amount is None:
                return
            from nexus_exchange.fx_reference import _amount
            try:
                _amount(amount)
            except ValueError:
                write_details("Invalid amount.")
                return
            if not messagebox.askyesno("Authorize one reference-rate lookup",
                    "One public Frankfurter HTTPS request for "+base+"/USD. No amount transmitted, no account, fee or payment. Reference estimate only.",parent=window):
                return
            def work(*,halted):
                if halted is not False:
                    raise PermissionError("HALTED_OR_UNKNOWN")
                return fetch_reference(base,amount,approved=True,halt_check=stop.is_set)
            run(work,target="Frankfurter reference FX estimate",scenario=True)
            write_details("Reference lookup requested. See main dashboard; no settlement or revenue claim.")
        def run_sec():
            source=selected()
            if source is None or source.id!="sec_edgar":
                write_details("Select SEC EDGAR for corporate filer research.")
                return
            if stop.is_set() or busy():
                write_details("Halted or busy. Resume or finish the current task first.")
                return
            cik=simpledialog.askstring("Atlas SEC lookup","Known company CIK (1–10 digits). Operating company only.",parent=window)
            if cik is None:
                return
            try:
                cik=normalize_cik(cik)
            except ValueError:
                write_details("Invalid company CIK.")
                return
            expected=simpledialog.askstring("Atlas SEC lookup","Optional declared company name to compare locally (not transmitted).",parent=window)
            if expected is None:
                return
            organization=simpledialog.askstring("SEC declared requester","Your real requesting business name for the required SEC User-Agent header.",parent=window)
            if organization is None:
                return
            email=simpledialog.askstring("SEC declared requester","Your real business contact email for the SEC request header. Not saved in report.",parent=window)
            if email is None:
                return
            try:
                _declared_agent(organization,email)
            except ValueError:
                write_details("Valid declared business name and contact required.")
                return
            if not messagebox.askyesno("Authorize one SEC company lookup",
                    "Send the selected company CIK and declared requester name/email to data.sec.gov? One public read-only request. No filings submitted, no contact with company, no clearance or fees.",parent=window):
                return
            def work(*,halted):
                if halted is not False:
                    raise PermissionError("HALTED_OR_UNKNOWN")
                return fetch_company(cik,organization,email,expected_name=expected.strip() or None,
                                     approved=True,halt_check=stop.is_set)
            run(work,target="Atlas SEC public company metadata research",scenario=True)
            write_details("Company research requested. See main dashboard; no identity or counterparty clearance.")
        ttk.Button(filters,text="Filter sources",command=reload).pack(side="left")
        buttons=ttk.Frame(content)
        buttons.pack(before=tree, anchor="w", padx=12, pady=4)
        ttk.Button(buttons,text="Open official source",command=open_selected).pack(side="left")
        action_menu(buttons, "Search public sources", (
            ("EU tenders", run_ted), ("UK Find a Tender", run_fts), ("CanadaBuys", run_canada),
            ("USAspending awards", run_spending), ("UK Contracts Finder", run_cf),
        )).pack(side="left", padx=4)
        action_menu(buttons, "Reference tools", (
            ("Commercial routes", trade_routes_window), ("Company filings", run_sec),
            ("Exchange rates", run_fx), ("Source documentation", lambda: open_selected(True)),
        )).pack(side="left")
        tree.bind("<<TreeviewSelect>>",display)
        reload()
        return window
    def revenue_workspace():
        window, content = open_workspace(root, "Nexus Exchange | Scout revenue pathways", 900, 760)
        ttk.Label(content,text="SCOUT — Revenue pathways",font=("Segoe UI",18)).pack(pady=10)
        ttk.Label(content,text="Planning only. Budget entries do not connect a bank or authorize spending.").pack()
        settings = ttk.Frame(content)
        settings.pack(fill="x",padx=15,pady=10)
        mode = tk.StringVar(value=Mode.GENESIS.value)
        source = tk.StringVar(value=SOURCES[0].key)
        budget = tk.StringVar(value="0")
        exposure = tk.StringVar(value="")
        for i,(label,var,values) in enumerate((
                ("Pathway",mode,[m.value for m in Mode]),
                ("Official source",source,[s.key for s in SOURCES]),
                ("USD planning budget",budget,None),
                ("USD maximum cash exposure (blank = unknown)",exposure,None))):
            ttk.Label(settings,text=label).grid(row=i,column=0,sticky="w",pady=3)
            widget=ttk.Combobox(settings,textvariable=var,values=values,state="readonly") if values else ttk.Entry(settings,textvariable=var)
            widget.grid(row=i,column=1,sticky="ew",padx=8)
        settings.columnconfigure(1,weight=1)
        prerequisites = ttk.Label(content,wraplength=850,justify="left")
        prerequisites.pack(fill="x",padx=15,pady=6)
        flags={key:tk.BooleanVar(value=False) for key,_ in CHECKS}
        checklist=ttk.LabelFrame(content,text="To do — owner assertions only, independent verification required")
        checklist.pack(fill="x",padx=15,pady=8)
        for key,instruction in CHECKS:
            ttk.Checkbutton(checklist,text=instruction,variable=flags[key]).pack(anchor="w",padx=6,pady=3)
        result=ttk.Label(content,wraplength=850,justify="left")
        result.pack(fill="x",padx=15,pady=8)
        def refresh_plan():
            try:
                selected=next(s for s in SOURCES if s.key==source.get())
                prerequisites.configure(text=selected.title+"\n"+"\n".join("• "+p for p in selected.prerequisites))
                plan=plan_lead(Mode(mode.get()),source.get(),budget=budget.get(),
                    exposure=exposure.get() or None,confirmed=tuple(k for k,v in flags.items() if v.get()),
                    halted=stop.is_set())
                result.configure(text=("Checklist entered — independent lead review required." if plan.ready_for_review
                    else "Blocked: "+", ".join(plan.reasons))+"\nExternal authority: none.")
            except (ValueError,PermissionError) as exc:
                result.configure(text="Blocked: "+str(exc))
        procurement_type = tk.StringVar(value="Combined synopsis/solicitation")
        selector = ttk.Frame(content)
        selector.pack(before=prerequisites, fill="x",padx=15,pady=4)
        ttk.Label(selector,text="SAM notice type").pack(side="left")
        ttk.Combobox(selector,textvariable=procurement_type,values=["Combined synopsis/solicitation","Solicitation"],state="readonly",width=32).pack(side="left",padx=8)
        def reset_checks(*unused):
            for flag in flags.values():
                flag.set(False)
            if mode.get()==Mode.GENESIS.value and budget.get()!="0":
                budget.set("0")
            refresh_plan()
        def open_source():
            # Explicit owner click opens only a fixed official homepage in their browser.
            # No automated fetch, login, form filling or credential handling.
            if stop.is_set():
                result.configure(text="Halted. Resume before opening Scout sources.")
                return
            try:
                webbrowser.open(source_url(source.get()),new=2)
            except (ValueError,OSError) as exc:
                result.configure(text="Browser unavailable: "+type(exc).__name__)
        for var in (source,mode,budget,exposure):
            var.trace_add("write",reset_checks)
        for flag in flags.values():
            flag.trace_add("write",lambda *unused:refresh_plan())
        def run_sam():
            if stop.is_set() or busy():
                result.configure(text="Halted or busy. Resume or finish the current task first.")
                return
            if source.get()!="sam":
                result.configure(text="Choose SAM as the official source first.")
                return
            title=simpledialog.askstring("SAM read-only search","Enter a public opportunity title keyword (no personal data).",parent=window)
            if not title:
                return
            today=datetime.now(timezone.utc).date()
            query=Query(today-timedelta(days=14),today,title,
                "o" if procurement_type.get()=="Solicitation" else "k")
            try:
                query.parameters(datetime.now(timezone.utc))
            except ValueError:
                result.configure(text="Invalid search keyword.")
                return
            if not messagebox.askyesno("Authorize one SAM search",
                    "Send this search to the official SAM.gov API? Up to 3 requests using your API quota. No bid, submission or spending.\n\nKeyword: "+title,parent=window):
                return
            key=simpledialog.askstring("SAM API key","Enter your own SAM public API key for this search. It will not be saved.",show="*",parent=window)
            if not key:
                return
            def work(*,halted):
                if halted is not False:
                    raise PermissionError("HALTED_OR_UNKNOWN")
                return search_sam(query,key,approved=True,halt_check=stop.is_set)
            run(work,target="SAM read-only notice discovery", scout=True)
            result.configure(text="Search requested. See the main dashboard for results.")
        buttons=ttk.Frame(content)
        buttons.pack(before=settings, anchor="w", padx=15, pady=4)
        ttk.Button(buttons,text="Open official source",command=open_source).pack(side="left")
        ttk.Button(buttons,text="Search SAM (read only)",command=run_sam).pack(side="left")
        ttk.Button(buttons,text="Refresh checklist",command=refresh_plan).pack(side="left")
        ttk.Button(buttons,text="Global trade catalog",command=trade_catalog).pack(side="left")
        refresh_plan()
        return window
    def planned_discovery(plan,option_id,*,approved=None,api_key=None):
        if council_blocked() or approved is not True:
            raise PermissionError("Current public-search consent and idle runtime required.")
        profile=load_profile(directory,halt_check=stop.is_set)
        row,_=resolve_query(plan,option_id,profile,now=datetime.now(timezone.utc),halted=stop.is_set())
        def work(*,halted):
            if halted is not False:
                raise PermissionError("HALTED_OR_UNKNOWN")
            current=load_profile(directory,halt_check=stop.is_set)
            return execute_discovery(plan,option_id,current,now=datetime.now(timezone.utc),
                approved=approved,halt_check=stop.is_set,api_key=api_key)
        if council_blocked():
            raise PermissionError("Runtime changed before search.")
        run(work,target="Capability discovery: "+row["source"]+" / "+plan["service_label"],
            discovery=dict(plan=plan,option_id=option_id,profile=profile))
        return True
    def discovery_window(*,smoke=False):
        def receipt_checklist(report,index):
            def resolve():
                if council_blocked() is not False:
                    raise PermissionError("Research unavailable.")
                return resolve_receipt_notice(directory,report,index,now=datetime.now(timezone.utc),
                                              halted=stop.is_set())
            return checklist_window(resolve(),root,recheck=resolve)
        return open_discovery_window(root,directory=directory,halt_check=stop.is_set,
            open_checklist=receipt_checklist,
            blocked_check=council_blocked,launch=planned_discovery,edit_profile=owner_profile_window,smoke=smoke)
    def owner_profile_window(*, parent=root, on_changed=None):
        window, content = open_workspace(parent, "Nexus Exchange | Search settings", 720, 490)
        heading(content, "Search settings")
        buttons = action_row(content)
        message = ttk.Label(content, wraplength=600, justify="left")
        message.pack(fill="x", pady=4)
        sections = ttk.Notebook(content)
        sections.pack(fill="both", expand=True, padx=6, pady=5)
        basics = ttk.Frame(sections, padding=10)
        advanced = ttk.Frame(sections, padding=10)
        sections.add(basics, text="Hours and sources")
        sections.add(advanced, text="Budget and filters")
        sections.enable_traversal()
        values = {key: tk.StringVar(master=window) for key in
                  ("mode", "budget", "hours_per_week", "naics", "cpv", "keywords")}
        ttk.Label(basics, text="Available hours per week (0–168)").pack(anchor="w")
        ttk.Entry(basics, name="hours", textvariable=values["hours_per_week"], width=8).pack(anchor="w", pady=4)
        source_box = ttk.LabelFrame(basics, text="Sources to include", padding=8)
        source_box.pack(fill="x", pady=6)
        flags = {source: tk.BooleanVar(master=window) for source in PROFILE_SOURCES}
        for i, (source, flag) in enumerate(flags.items()):
            ttk.Checkbutton(source_box, text=SOURCE_LABELS[source], variable=flag).grid(
                row=i//2, column=i%2, sticky="w", padx=4, pady=2)
        ttk.Label(basics, text="Save a SAM.gov public API key in Accounts for automatic discovery. Manual searches ask for a key. EU TED and UK Contracts Finder use the CPV codes under Budget and filters.",
                  wraplength=500, justify="left").pack(anchor="w", pady=4)
        fields = (("Operating pathway", "mode"), ("Planning budget in USD", "budget"),
                  ("NAICS industry codes (6 digits)", "naics"), ("CPV procurement codes (2–8 digits)", "cpv"),
                  ("Service keywords", "keywords"))
        for i, (label, key) in enumerate(fields):
            ttk.Label(advanced, text=label).grid(row=i, column=0, sticky="w", pady=4)
            widget = (ttk.Combobox(advanced, textvariable=values[key], values=["genesis","catalyst"],
                                   state="readonly") if key == "mode" else ttk.Entry(advanced, textvariable=values[key]))
            widget.grid(row=i, column=1, sticky="ew", padx=6)
        advanced.columnconfigure(1, weight=1)
        ttk.Label(advanced, text="Genesis uses a zero planning budget. Separate multiple codes or keywords with commas.",
                  wraplength=460, justify="left").grid(row=len(fields), columnspan=2, sticky="w", pady=5)
        def split(key):
            return [v.strip() for v in values[key].get().split(",") if v.strip()]
        def populate(profile):
            if profile is None:
                profile=starter_profile()
            for key,var in values.items():
                v=profile[key]
                var.set(", ".join(v) if type(v) is list else str(v))
            for source,flag in flags.items():
                flag.set(source in profile["sources"])
        loaded_revision = None
        def load():
            nonlocal loaded_revision
            save_button.state(["disabled"])
            clear_button.state(["disabled"])
            try:
                if stop.is_set():
                    raise PermissionError
                with ProfileStore(directory / "owner-profile.sqlite3") as store:
                    profile = store.load(halted=stop.is_set())
                loaded_revision = profile_revision(profile) if profile is not None else None
                populate(profile)
                save_button.state(["!disabled"])
                if profile is not None:
                    clear_button.state(["!disabled"])
                message.configure(text="Preferences loaded." if profile else "Public sources and CPV presets are ready. Enter actual hours only if saving custom preferences; Engage works without a saved profile.")
            except PermissionError:
                message.configure(text="Select Resume offline in the main window, then Reload.")
            except (ValueError, OSError, sqlite3.Error):
                message.configure(text="Preferences could not be read. Check local storage, then Reload.")

        def finish_change():
            if on_changed is not None:
                window.destroy()
                on_changed()

        def save():
            nonlocal loaded_revision
            if stop.is_set():
                message.configure(text="Select Resume offline in the main window before saving.")
                return
            try:
                hours = int(values["hours_per_week"].get())
                if not 0 <= hours <= 168:
                    raise ValueError
            except ValueError:
                sections.select(basics)
                message.configure(text="Enter a whole number of hours between 0 and 168.")
                return
            try:
                profile = dict(mode=values["mode"].get(), budget=values["budget"].get(), hours_per_week=hours,
                    naics=split("naics"), cpv=split("cpv"), keywords=[x.casefold() for x in split("keywords")],
                    sources=[source for source, flag in flags.items() if flag.get()])
                with ProfileStore(directory / "owner-profile.sqlite3") as store:
                    loaded_revision = store.save(profile, halted=stop.is_set(), expected_revision=loaded_revision)
            except ProfileChangedError:
                message.configure(text="Saved preferences have changed or could not be verified. Reload before saving.")
                return
            except ValueError:
                sections.select(advanced)
                message.configure(text="Check the planning budget, code lengths and duplicate entries under Budget and filters.")
                return
            except (PermissionError, OSError, sqlite3.Error):
                message.configure(text="Preferences could not be saved. Check local storage and the halt status.")
                return
            clear_button.state(["!disabled"])
            message.configure(text="Preferences saved.")
            finish_change()

        def clear():
            if stop.is_set():
                message.configure(text="Select Resume offline in the main window before clearing preferences.")
                return
            if messagebox.askyesno("Clear local profile","Remove saved planning preferences?",parent=window):
                try:
                    with ProfileStore(directory / "owner-profile.sqlite3") as store:
                        store.clear(halted=stop.is_set(), expected_revision=loaded_revision)
                except ProfileChangedError:
                    message.configure(text="Saved preferences have changed or could not be verified. Reload before clearing.")
                    return
                except ValueError:
                    message.configure(text="Saved preferences could not be read. Check local storage.")
                    return
                except (PermissionError, OSError, sqlite3.Error):
                    message.configure(text="Preferences could not be cleared. Check local storage and the halt status.")
                    return
                load()
                finish_change()
        def use_public_presets():
            if stop.is_set() or save_button.instate(["disabled"]):
                return
            for source in PUBLIC_SOURCES:
                flags[source].set(True)
            if not values["cpv"].get().strip():
                values["cpv"].set(", ".join(CPV_PREFIXES))
            message.configure(text="Public presets selected. Save to keep them; existing budget and hours unchanged.")

        save_button = ttk.Button(buttons, text="Save and return" if on_changed else "Save preferences", command=save)
        save_button.pack(side="left", padx=4)
        ttk.Button(buttons, text="Reload", command=load).pack(side="left", padx=4)
        clear_button = ttk.Button(buttons, text="Clear profile", command=clear)
        clear_button.pack(side="left", padx=4)
        ttk.Button(buttons, text="Use public presets", command=use_public_presets).pack(side="left", padx=4)
        load()
        return window
    def checklist_window(row,parent,*,smoke=False,previous=None,recheck=None):
        expected = review_snapshot(row)
        initial = expected[0]
        def current_notice():
            latest = recheck() if recheck is not None else resolve_saved_notice(
                directory, initial, now=datetime.now(timezone.utc), halted=stop.is_set())
            require_review_snapshot(latest, expected)
            if stop.is_set() is not False:
                raise PermissionError("Research stopped.")
            return latest

        def current_context():
            current_notice()
            return initial

        def saved_holds():
            return review_snapshot(current_notice())

        def confirm_save():
            current_notice()
            return True
        current_context()
        if previous is None:
            window, content = open_workspace(parent, "Nexus Exchange | Persistent To Do", 1000, 720)
        else:
            previous.pack_forget()
            window = ttk.Frame(parent, name="checklist")
            window.pack(fill="both", expand=True)
            def return_to_results():
                window.destroy()
                previous.pack(fill="both", expand=True)
            ttk.Button(window, text="Back to notices", command=return_to_results).pack(anchor="w")
            content = WorkspaceViewport(window).content
        ttk.Label(content,text="TO DO — Owner review notes",font=("Segoe UI",18)).pack(pady=8)
        ttk.Label(content,text=row["title"],wraplength=940).pack(padx=12)
        ttk.Label(content,text="Evidence noted means an owner assertion, NOT verification or authorization.",
            wraplength=940).pack(pady=4)
        saved_review = add_review(content, saved_holds)
        saved_review.frame.pack(fill="x", padx=12, pady=4)
        summary=ttk.Label(content, wraplength=920, justify="left")
        summary.pack(fill="x", padx=12, pady=4)
        tree=ttk.Treeview(content,columns=("instruction","state"),show="headings",height=9)
        tree.heading("instruction",text="Required check")
        tree.heading("state",text="Owner review state")
        tree.column("instruction",width=730,anchor="w")
        tree.column("state",width=180,anchor="w")
        tree.pack(fill="x",padx=12,pady=8)
        instruction=ttk.Label(content,wraplength=940,justify="left")
        instruction.pack(fill="x",padx=12,pady=4)
        editor=ttk.Frame(content)
        editor.pack(before=tree, fill="x",padx=12,pady=4)
        labels={"pending":"Pending","needs_followup":"Needs follow-up","evidence_noted":"Evidence noted"}
        values={v:k for k,v in labels.items()}
        state=tk.StringVar(value=labels["pending"])
        reference=tk.StringVar(value="")
        ttk.Label(editor,text="State").grid(row=0,column=0,sticky="w")
        ttk.Combobox(editor,textvariable=state,values=list(labels.values()),state="readonly",width=22).grid(row=0,column=1,sticky="w")
        ttk.Label(editor,text="Evidence reference (no credentials or personal data)").grid(row=1,column=0,sticky="w",pady=6)
        ttk.Entry(editor,textvariable=reference).grid(row=1,column=1,sticky="ew",padx=8)
        editor.columnconfigure(1,weight=1)
        message=ttk.Label(content,wraplength=940,justify="left")
        message.pack(fill="x",padx=12,pady=6)
        data=None
        tasks: dict[str, dict] = {}
        def select(event=None):
            selection=tree.selection()
            task=tasks.get(selection[0]) if selection else None
            if task:
                instruction.configure(text=task["instruction"])
                state.set(labels[task["state"]])
                reference.set(task["reference"])
        def populate(result,selected=None):
            nonlocal data
            progress = qualification_progress(row, result)
            data=result
            tasks.clear()
            for item in tree.get_children():
                tree.delete(item)
            for task in result["tasks"]:
                tasks[task["key"]]=task
                tree.insert("","end",iid=task["key"],values=(task["instruction"],labels[task["state"]]))
            summary.configure(text=progress["text"])
            next_button.configure(state="normal" if progress["next_key"] else "disabled")
            if tasks:
                tree.selection_set(selected if selected in tasks else progress["next_key"] or next(iter(tasks)))
                select()
        def clear_checklist():
            nonlocal data
            data = None
            saved_review.clear()
            tasks.clear()
            for item in tree.get_children():
                tree.delete(item)
            state.set(labels["pending"])
            reference.set("")
            instruction.configure(text="")
            next_button.configure(state="disabled")
            summary.configure(text="Review unavailable. Reopen this notice to check the current holds.")
        def next_outstanding():
            if data is None:
                return
            try:
                with ChecklistStore(directory / "scout-todo.sqlite3") as store:
                    fresh = store.load(current_context(), halted=stop.is_set())
                if fresh["revision"] != data["revision"]:
                    raise ResultChangedError("Notes changed.")
                key = qualification_progress(row, fresh)["next_key"]
                if key is not None:
                    tree.selection_set(key)
                    tree.see(key)
                    select()
                    message.configure(text="Follow-ups come first, then pending checks.")
            except Exception:
                clear_checklist()
                message.configure(text="Review changed or stopped. Reload or reopen the notice.")
        def reload():
            selection = tree.selection()
            clear_checklist()
            try:
                with ChecklistStore(directory / "scout-todo.sqlite3") as store:
                    populate(store.load(current_context(),halted=stop.is_set()),
                             selection[0] if selection else None)
                message.configure(text="Local review notes loaded.")
            except Exception:
                message.configure(text="Unable to load current context. Refresh Scout history or resume.")
        def save():
            selection=tree.selection()
            if not selection or data is None:
                return
            try:
                with ChecklistStore(directory / "scout-todo.sqlite3") as store:
                    result=store.save(current_context(),selection[0],values[state.get()],reference.get(),
                        now=datetime.now(timezone.utc),expected_revision=data["revision"],halted=stop.is_set(),
                        before_commit=confirm_save)
                populate(result,selection[0])
                message.configure(text="Saved locally. No commercial authority granted.")
            except (ResultChangedError, PermissionError):
                clear_checklist()
                message.configure(text="Save blocked. Resume and reopen the notice to review current holds.")
            except ValueError as exc:
                message.configure(text=str(exc))
            except Exception:
                message.configure(text="Save failed. Reload before retrying.")
        def pick_evidence(path=None):
            if not tree.selection() or data is None:
                return False
            try:
                current_context()
                if path is None:
                    path=filedialog.askopenfilename(parent=window,title="Select local evidence file")
                if not path:
                    return False
                ref=fingerprint(path,halted=stop.is_set(),halt_check=stop.is_set)
                current_context()
                state.set(labels["evidence_noted"])
                reference.set(ref)
                message.configure(text="File fingerprint created. Save selected task to retain it. Contents and path are not stored.")
                return True
            except (ResultChangedError,PermissionError):
                clear_checklist()
                message.configure(text="Fingerprint blocked. Reopen the notice to review current holds.")
                return False
            except (EvidenceError,ValueError):
                message.configure(text="File fingerprint unavailable, invalid or context changed. Reload and select a local file.")
                return False
            except Exception:
                message.configure(text="Unable to fingerprint file.")
                return False
        def check_evidence(path=None):
            selection=tree.selection()
            if not selection or data is None:
                return None
            key=selection[0]
            try:
                with ChecklistStore(directory / "scout-todo.sqlite3") as store:
                    latest=store.load(current_context(),halted=stop.is_set())
                if latest["revision"]!=data["revision"]:
                    raise ValueError("Checklist changed")
                saved=next(t for t in latest["tasks"] if t["key"]==key)
                if saved["state"]!="evidence_noted" or not saved["reference"].startswith("sha256:"):
                    message.configure(text="Save a file fingerprint for this task first.")
                    return None
                if path is None:
                    path=filedialog.askopenfilename(parent=window,title="Reselect evidence file to check")
                if not path:
                    return None
                result=verify_reference(path,saved["reference"],halted=stop.is_set(),halt_check=stop.is_set)
                with ChecklistStore(directory / "scout-todo.sqlite3") as store:
                    again=store.load(current_context(),halted=stop.is_set())
                if again["revision"]!=latest["revision"]:
                    raise ValueError("Checklist changed")
                message.configure(text=("Byte fingerprint matches saved reference." if result["byte_match"]
                    else "File differs from saved fingerprint.")+" Content accuracy, origin and authorization remain unverified.")
                return result
            except (ResultChangedError,PermissionError):
                clear_checklist()
                message.configure(text="Check blocked. Reopen the notice to review current holds.")
                return None
            except (EvidenceError,ValueError):
                message.configure(text="Check unavailable or evidence/context changed. Reload before retrying.")
                return None
            except Exception:
                message.configure(text="Unable to check local evidence.")
                return None
        buttons=ttk.Frame(content)
        buttons.pack(before=tree, anchor="w", padx=12, pady=4)
        ttk.Button(buttons,text="Fingerprint evidence file",command=pick_evidence).pack(side="left",padx=5)
        ttk.Button(buttons,text="Check saved fingerprint",command=check_evidence).pack(side="left",padx=5)
        ttk.Button(buttons,text="Save selected task",command=save).pack(side="left")
        ttk.Button(buttons,text="Reload",command=reload).pack(side="left",padx=8)
        next_button = ttk.Button(buttons, text="Next outstanding", command=next_outstanding)
        next_button.pack(side="left")
        tree.bind("<<TreeviewSelect>>",select)
        reload()
        if smoke:
            if data is None or not tasks:
                raise RuntimeError("checklist GUI failed to load")
            synthetic=directory / "aegis-smoke-evidence.txt"
            synthetic.write_bytes(b"Synthetic evidence fixture")
            if not pick_evidence(synthetic):
                raise RuntimeError("evidence GUI failed to fingerprint")
            save()
            if data["evidence_noted"]!=1:
                raise RuntimeError("checklist GUI failed to save")
            reload()
            if data is None or data["evidence_noted"]!=1:
                raise RuntimeError("checklist GUI failed to reload")
            checked=check_evidence(synthetic)
            if checked is None or not checked["byte_match"] or checked["independently_verified"]:
                raise RuntimeError("evidence GUI failed to compare saved fingerprint")
            next_outstanding()
            if (data is None or tree.selection() != (data["tasks"][1]["key"],)
                    or "Independent verification pending" not in summary.cget("text")):
                raise RuntimeError("checklist GUI failed to advance")
            synthetic.unlink()
        return window
    def ranked_matrix(initial_source=None,parent=None):
        return open_ranking_window(root if parent is None else parent,directory=directory,
            halt_check=stop.is_set,review_tasks=checklist_window,
            council_action=council_action,council_blocked=council_blocked,
            operator_action=operator_action,operator_blocked=council_blocked,csv_action=csv_action,
            initial_source=initial_source)
    def open_home_notice(source, notice):
        # One exact archived observation, reused by every local review handoff.
        if stop.is_set():
            return
        try:
            row = resolve_notice_details(directory, source, notice, now=datetime.now(timezone.utc),
                                         halted=stop.is_set())
            show_notice_details(row)
        except (ValueError, PermissionError, OSError, sqlite3.Error, KeyError):
            messagebox.showinfo("Notice details", "Saved notice could not be verified. Review Reports or refresh Scout.", parent=root)

    def show_notice_details(row):
        if stop.is_set():
            return
        value = saved_notice_text(row)
        initial = context_for(row)
        window, content = open_workspace(root, "Nexus Exchange | Opportunity details", 850, 600)
        controls = ttk.Frame(content)
        controls.pack(fill="x", padx=8, pady=4)
        status = ttk.Label(content, wraplength=770, justify="left",
                           text="Current checks on the saved notice. No live refresh or commercial actions.")
        status.pack(fill="x", padx=8, pady=4)

        def review(kind):
            if council_blocked():
                status.configure(text="Research halted or a task is running. Retry after it finishes.")
                return
            try:
                current = resolve_saved_notice(directory, initial, now=datetime.now(timezone.utc),
                                               halted=stop.is_set())
                if current["blockers"] != row["blockers"]:
                    raise ValueError("Notice holds changed")
                if council_blocked():
                    raise PermissionError("Research halted or busy.")
                if kind == "checklist":
                    checklist_window(current, window)
                else:
                    if initial["profile_revision"] is None:
                        status.configure(text="Save search preferences before opening a hypothetical Council plan.")
                        return
                    open_scenario_window(window, current, directory=directory, halt_check=stop.is_set,
                        council_action=council_action, council_blocked=council_blocked,
                        operator_action=operator_action, operator_blocked=council_blocked, csv_action=csv_action)
            except (ValueError, PermissionError, OSError, sqlite3.Error, KeyError):
                status.configure(text="Observation, preferences or runtime state changed. Reopen the notice to review.")

        ttk.Button(controls, text="Review checklist", command=lambda: review("checklist")).pack(side="left", padx=3)
        ttk.Button(controls, text="Plan / Council", command=lambda: review("scenario")).pack(side="left", padx=3)
        details = ScrolledText(content, wrap="word", padx=12, pady=12)
        details.pack(fill="both", expand=True, padx=8, pady=8)
        details.insert("1.0", value)
        details.configure(state="disabled")

    def browse_leads(initial_source=None):
        if initial_source is not None and initial_source not in PROFILE_SOURCES:
            raise ValueError("Unsupported Scout source")
        window, content = open_workspace(root, "Nexus Exchange | Unified Scout history", 1050, 720)
        ttk.Label(content,text="SCOUT — Historical lead memory",font=("Segoe UI",18)).pack(pady=8)
        ttk.Label(content,text="Saved observations only. Owner profile changes review order, never eligibility.").pack()
        filters=ttk.Frame(content)
        filters.pack(fill="x",padx=12,pady=8)
        source=tk.StringVar(value=initial_source or "All")
        search=tk.StringVar(value="")
        ttk.Combobox(filters,textvariable=source,values=[initial_source] if initial_source else ["All",*PROFILE_SOURCES],
            state="readonly",width=18).pack(side="left",padx=5)
        ttk.Entry(filters,textvariable=search,width=40).pack(side="left",padx=5)
        summary=ttk.Label(content)
        summary.pack()
        tree=ttk.Treeview(content,columns=("source","title","fit","deadline"),show="headings",height=10)
        for col,label,width in (("source","Source",105),("title","Notice",420),
                ("fit","Review priority",235),("deadline","Reported deadline",175)):
            tree.heading(col,text=label)
            tree.column(col,width=width,anchor="w")
        tree.pack(fill="x",padx=12,pady=6)
        details=ScrolledText(content,height=15,wrap="word",state="disabled")
        details.pack(fill="both",expand=True,padx=12,pady=8)
        report=None
        rows: dict[str, dict] = {}
        def write(value):
            details.configure(state="normal")
            details.delete("1.0","end")
            details.insert("end",value)
            details.configure(state="disabled")
        def selected():
            selection=tree.selection()
            return rows.get(selection[0]) if selection else None
        def display(event=None):
            row=selected()
            if row is not None:
                write("\n".join([saved_notice_text(row),"Historical only; execution blocked.",
                    *(f"{k}: {v or 'Unknown'}" for k,v in row.get("award_metadata",{}).items()),
                    "Retrieved: "+row["retrieved_at"],
                    "Profile: "+row.get("profile_fit",{}).get("reason","No saved profile"),
                    "","TO DO",
                    *("[ ] "+t["instruction"] for t in row["todo"])]))
        def reload():
            nonlocal report
            report=None
            rows.clear()
            for item in tree.get_children():
                tree.delete(item)
            try:
                with ProfileStore(directory / "owner-profile.sqlite3") as profiles:
                    profile=profiles.load(halted=stop.is_set())
                with LeadStore(directory / "scout-leads.sqlite3") as store:
                    report=store.browse(now=datetime.now(timezone.utc),profile=profile,
                        source=None if source.get()=="All" else source.get(),
                        query=search.get(),halted=stop.is_set())
                for i,row in enumerate(report["leads"]):
                    rows[str(i)]=row
                    tree.insert("","end",iid=str(i),values=(row["source"],row["title"],
                        row.get("profile_fit",{}).get("reason","Unranked"),row["deadline"] or row["earliest_deadline_date"] or "Unverified"))
                summary.configure(text=f"{report['returned']} shown / {report['matched']} matching historical notices")
                if rows:
                    tree.selection_set("0")
                    display()
                else:
                    write("No saved discoveries match.")
            except (ValueError,PermissionError,OSError) as exc:
                summary.configure(text="Archive unavailable")
                write(type(exc).__name__)
            except Exception as exc:
                summary.configure(text="Archive unavailable")
                write(type(exc).__name__)
        def open_selected():
            row=selected()
            if row is not None and not stop.is_set():
                try:
                    _,link_for=LEAD_FORMATS[row["format"]]
                    webbrowser.open(link_for(row["notice_id"]),new=2)
                except (ValueError,OSError):
                    write("Official notice unavailable.")
        def export():
            if report is None or stop.is_set():
                return
            path=filedialog.asksaveasfilename(parent=window,defaultextension=".json",
                filetypes=[("JSON","*.json")],initialfile="nexus-scout-history.json")
            if path and not stop.is_set() and report is not None:
                try:
                    export_report(path,report)
                except OSError as exc:
                    messagebox.showerror("Export failed",type(exc).__name__,parent=window)
        ttk.Button(filters,text="Filter / refresh",command=reload).pack(side="left",padx=5)
        buttons=ttk.Frame(content)
        buttons.pack(before=tree, anchor="w", padx=12, pady=4)
        ttk.Button(buttons,text="Open official notice",command=open_selected).pack(side="left")
        def review_tasks():
            row=selected()
            if row is not None:
                try:
                    checklist_window(row,window)
                except (ValueError,PermissionError):
                    write("Checklist context changed or halted. Refresh history.")
                except Exception:
                    write("Checklist unavailable.")
        def review_scenarios():
            row=selected()
            if row is not None:
                try:
                    open_scenario_window(window,row,directory=directory,halt_check=stop.is_set,
                        council_action=council_action,council_blocked=council_blocked,
                        operator_action=operator_action,operator_blocked=council_blocked,csv_action=csv_action)
                except (ValueError,PermissionError):
                    write("Save an owner profile and refresh Scout history; scenario context changed or research halted.")
                except Exception:
                    write("Scenario workspace unavailable.")
        def review_atlas():
            row=selected()
            if row is not None and not stop.is_set() and not busy():
                scope=(row["source"],row["key"],row["observation_sha256"])
                open_atlas_window(window,halt_check=stop.is_set,busy_check=busy,
                    scout_scope=scope,archive_path=directory/"scout-leads.sqlite3")
        action_menu(buttons, "Review selected notice", (
            ("Review To Do", review_tasks), ("Plan scenario", review_scenarios),
            ("Review Atlas", review_atlas))).pack(side="left",padx=5)
        action_menu(buttons, "Advanced", (
            ("Ranked Matrix", lambda: ranked_matrix(
                initial_source=initial_source or (None if source.get()=="All" else source.get()),
                parent=window)), ("Export history JSON", export),
            ("Owner profile", owner_profile_window))).pack(side="left",padx=5)
        tree.bind("<<TreeviewSelect>>",display)
        reload()
        return window
    archive_page = None
    def browse_archive():
        nonlocal archive_page
        if archive_page is not None and archive_page.winfo_exists():
            tabs.select(reports)
            review.tabs.select(archive_page)
            return archive_page
        window = archive_page = ttk.Frame(review.tabs, padding=(5, 3))
        review.tabs.add(window, text="Archive")
        tabs.select(reports)
        review.tabs.select(window)
        filters = ttk.Frame(window)
        filters.pack(fill="x")
        ttk.Label(filters, text="Search archive").pack(side="left")
        query = tk.StringVar()
        ttk.Entry(filters, textvariable=query, width=15).pack(side="left", fill="x", expand=True, padx=4)
        view = ScrolledText(window, wrap="word", width=1, height=4)
        view.pack(fill="both", expand=True, pady=4)
        snapshot = None
        displayed = None
        def render(*_):
            nonlocal displayed
            displayed = None
            if snapshot is None:
                value = "Archive unavailable. Resume research and refresh the archive."
            else:
                needle = query.get().casefold().strip()
                rows = [r for r in snapshot["rows"] if any(needle in str(r[k]).casefold()
                        for k in ("title", "source", "key", "external_id"))]
                displayed = dict(snapshot, rows=rows)
                lines = [f"{len(rows)} matches in the latest {len(snapshot['rows'])} historical observations.",
                         "As of " + snapshot["evaluated_at"],
                         capacity_message(snapshot["capacity"]),
                         rollover_message(snapshot["rollover_inventory"]),
                         "V2 scenario references are local historical pins, not verified facts or authority."]
                for r in rows:
                    lines.extend(("", archive_check_text(r),
                                  r["title"], r["source"] + " · " + r["external_id"],
                                  "Reported deadline: " + (r["deadline"] or "Unknown"), r["source_url"],
                                  "opportunity_key: " + r["key"], "retrieved_at: " + r["retrieved_at"],
                                  "archive_observation_sha256: " + (r["archive_observation_sha256"]
                                    or "Superseded within this release; no pin")))
                value = "\n".join(lines)
            view.configure(state="normal")
            view.delete("1.0", "end")
            view.insert("end", value)
            view.configure(state="disabled")
        def reload():
            nonlocal snapshot
            try:
                snapshot = None if stop.is_set() else archive_report(directory / "archive.sqlite3", now=datetime.now(timezone.utc))
            except (OSError, ValueError, sqlite3.Error):
                snapshot = None
            render()
        def export():
            if displayed is None or stop.is_set():
                return
            path = filedialog.asksaveasfilename(parent=root, defaultextension=".json",
                      filetypes=[("JSON","*.json")], initialfile="nexus-history.json")
            if path and not stop.is_set():
                try:
                    export_report(path, displayed)
                except OSError as exc:
                    messagebox.showerror("Export failed", type(exc).__name__, parent=root)
        ttk.Button(filters, text="Refresh", command=reload).pack(side="left")
        ttk.Button(filters, text="Export JSON", command=export).pack(side="left", padx=3)
        query.trace_add("write", render)
        reload()
        return window

    def summarize(brief):
        found = sum(item["found"] for item in brief["sources"])
        jobs = brief["jobs"]
        return (f"{review.journal_status(brief)}\nReport: {brief['status']} · Notices {found} · {engagement.shortlist_summary(brief)}"
                f" · Files created {jobs['produced']} · Files held {jobs['held']}")

    def open_brief():
        review.show_latest()
        tabs.select(reports)
        review.tabs.select(review.summary)

    def start_cycle():
        nonlocal future, next_due
        if cycle_timer.pending or not engaged or stop.is_set():
            return
        if busy():
            cycle_timer.schedule(1000, start_cycle)
            return
        next_due = None
        work = partial(engagement.cycle, directory, stop.is_set, updates.put, starter=True)
        if gui_smoke:
            def fixture_search(source, *args, **options):
                if not release_search.wait(10):
                    raise RuntimeError("Timed out waiting for the live GUI fixture")
                fmt = {"uk_tender": "nexus-fts-research-v1", "canada": "nexus-canada-research-v1",
                       "ted": "nexus-ted-research-v1", "uk_contracts": "nexus-cf-research-v1"}[source]
                return dict(format=fmt, returned=0, leads=[], truncated=False, page_sha256=["0"*64])
            work = partial(work, starter_fetch=fixture_search, default_search=fixture_search)
        future = executor.submit(work)
        root.after(100, poll_cycle, future)

    def poll_cycle(pending: Future):
        nonlocal future, next_due, latest_brief, cycle_maintenance
        if pending is not future:
            return
        while True:
            try:
                stage = updates.get_nowait()
            except Empty:
                break
            if engaged:
                cycle_status.configure(text=stage + "…")
        if not pending.done():
            root.after(100, poll_cycle, pending)
            return
        try:
            brief = pending.result()
            next_status = summarize(brief)
            review.update_cycles(brief)
            latest_brief = brief
        except engagement.CycleMaintenanceRequired:
            # The worker cannot persist a RuntimeGuard halt (owner thread only).
            # Stop scheduling before any refresh; keep resume blocked this session.
            cycle_maintenance = True
            future = None
            try:
                stop.set()
            except Exception:
                pass  # The in-memory halt is asserted before persistence.
            show_halted("HALTED — Scout storage requires maintenance and a new startup review.")
            resume_button.configure(state="disabled")
            try:
                refresh()
            except (ValueError, sqlite3.DatabaseError):
                pass
            return
        except Exception:
            next_status = "Cycle interrupted. Review Reports for the recorded task status."
        future = None
        refresh()
        if engaged and not stop.is_set():
            next_due = datetime.now(timezone.utc) + timedelta(hours=1)
            next_time = next_due.astimezone().strftime("%H:%M")
            cycle_status.configure(text=next_status + f"\nNext search at {next_time} local time.")
            refresh_accounts()
            cycle_timer.schedule(3600000, start_cycle)
            refresh()

    def engage():
        nonlocal engaged
        if engaged:
            return
        if busy():
            cycle_status.configure(text="A task is finishing. Select Engage when it is done.")
            return
        resume()
        if stop.is_set():
            return
        engaged = True
        engage_button.configure(text="Engaged", state="disabled")
        halt_status.configure(text="Scout is engaged · Emergency halt stops this session.")
        cycle_status.configure(text="Starting baseline research…")
        start_cycle()

    def account_task(work, done, *, resume_allowed=True):
        nonlocal future
        if busy():
            done("A task is running. Try again after it finishes.")
            return False
        if resume_allowed:
            resume()
        if stop.is_set():
            done("Account setup is paused pending runtime recovery.")
            return False
        if engaged:
            halt_status.configure(text="Scout is engaged · Account setup in progress.")
        account_id = uuid4().hex
        mark_activity(account_id, "Account connection", "Engaged", "Waiting for the provider or local account setup.")
        future = executor.submit(work, stop.is_set)
        def finish(pending: Future):
            nonlocal future
            if pending is not future:
                return
            if not pending.done():
                root.after(125, finish, pending)
                return
            try:
                message = pending.result()
                state = "Completed"
            except Exception:
                state = "Needs attention"
                message = "Connection incomplete. Check provider access in Accounts and reconnect if needed."
            future = None
            mark_activity(account_id, "Account connection", "Stopped" if stop.is_set() else state,
                          "See Accounts for the connection status.")
            done("Account setup stopped." if stop.is_set() else message)
            if engaged:
                halt_status.configure(text="Scout is engaged · Emergency halt stops this session.")
        root.after(125, finish, future)
        return True

    safety_buttons = ttk.Frame(chrome.safety)
    safety_buttons.pack(fill="x")
    ttk.Label(safety_buttons, image=logo, compound="left", text=" Nexus Exchange", style="Header.TLabel", font=("Segoe UI", 15, "bold")).pack(side="left")
    halt_button = ttk.Button(safety_buttons, text="Emergency halt", command=halt, style="Halt.TButton")
    halt_button.pack(side="right")
    resume_button = ttk.Button(settings, text="Resume offline", command=resume)
    # Advanced manual tools can be enabled separately in Settings.
    halt_status = ttk.Label(chrome.safety, text="Halted · For local review, choose Settings → Resume offline.")
    halt_status.pack(fill="x", pady=(2, 0))
    if stop.status()["advisory_cleanup_unconfirmed"]:
        halt_status.configure(text="HALTED — previous advisory worker cleanup is unconfirmed. "
                              "Do not delete local data or resume; independent recovery review is required.")
    elif stop.recovered_count or stop.council_recovered_count or stop.advisory_recovered_count:
        halt_status.configure(text=f"Halted · Recovered {stop.recovered_count} tasks, "
                              f"{stop.council_recovered_count} Council and {stop.advisory_recovered_count} advisory attempts. Select Engage on Home.")
    chrome.safety.bind("<Configure>",lambda event:halt_status.configure(wraplength=max(160,event.width-12)),add="+")

    engage_button = ttk.Button(home_actions, text="Engage", command=engage)
    engage_button.pack(side="left")
    ttk.Button(home_actions, text="View latest brief", command=open_brief).pack(side="left", padx=5)
    try:
        previous = cycle_history.latest(directory)
        review.update_cycles(previous)
        latest_brief = previous
        refresh()
        cycle_status.configure(text=("Last cycle · " + summarize(previous)) if previous else "Ready for the first search.")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError, sqlite3.Error):
        latest_brief = None
        review.update_cycles(None, error="Select Engage to rebuild the latest brief from the lead archive.")
        cycle_status.configure(text="Select Engage to rebuild the latest brief.")
    refresh_accounts = install_accounts(accounts, directory, account_task, busy, webbrowser.open)
    refresh_licensing = install_licensing(licensing, directory, busy, stop.is_set)
    heading(research, "Find opportunities")
    find_actions = action_row(research)
    tools_host.button(find_actions, "Explore sources", revenue_workspace).pack(side="left")
    tools_host.button(find_actions, "Plan a search", discovery_window).pack(side="left", padx=5)
    heading(research, "Review saved leads")
    lead_actions = action_row(research)
    tools_host.button(lead_actions, "Browse leads", browse_leads).pack(side="left")
    tools_host.button(lead_actions, "Compare leads", ranked_matrix).pack(side="left", padx=5)
    tools_host.button(lead_actions, "Atlas counterparties",
        lambda: open_atlas_window(root, halt_check=stop.is_set, busy_check=busy,
            compiled_archive_path=(directory / "archive.sqlite3").absolute(),
            dispatch_sec=sec_dispatch.start,
            council_review=stop.council_corporate_context,
            council_plans=stop.council_corporate_plan_summaries,
            council_inquiry=stop.council_corporate_inquiry,
            history_discovery=stop.council_corporate_correspondence_candidates,
            history_review=stop.council_corporate_correspondence)).pack(side="left", padx=5)
    sync_history_admission = install_history_panel(
        research, stop.read_transaction_history,
        lambda: busy() is not False or stop.is_set(),
        preview_retention=stop.preview_transaction_retention,
        apply_retention=stop.apply_transaction_retention)
    # A fixture can be reviewed without connecting a source or engaging a Scout cycle.
    example_review = add_review(research, lambda: (
        "example", ("EXACT_DEADLINE_TIMEZONE_UNVERIFIED", "CASH_EXPOSURE_UNKNOWN")
    ), example=True)
    example_review.frame.pack(fill="x", pady=(0, 9))
    heading(research, "Work from a file")
    file_actions = action_row(research)
    importer = ttk.Button(file_actions, text="Import opportunities", command=import_file)
    importer.pack(side="left")
    simulator = ttk.Button(file_actions, text="Evaluate a scenario", command=import_scenario)
    simulator.pack(side="left", padx=5)
    preparer = ttk.Button(file_actions, text="Prepare V4 scenario", command=prepare_scenario)
    preparer.pack(side="left", padx=5)
    ttk.Label(research, text="Prepare from a declarations JSON with an exact archive pin; export the review bundle or exact V4 manifest from Reports.",
              wraplength=460, justify="left").pack(anchor="w")
    reference_actions = action_row(research)
    reference_inspector = ttk.Button(reference_actions, text="Inspect historical references",
                                     command=inspect_references)
    reference_inspector.pack(side="left")
    ttk.Label(research, text="Select up to 32 local scenario JSON files (4 MiB total). Historical matches do not verify all references, assessments or removal authority.",
              wraplength=460, justify="left").pack(anchor="w")

    ttk.Button(report_actions, text="Opportunity archive", command=browse_archive).pack(side="left")
    exporter = ttk.Button(report_actions, text="Export latest report", command=export_scenario, state="disabled")
    exporter.pack(side="left", padx=5)
    manifest_exporter = ttk.Button(report_actions, text="Export V4 manifest",
        command=export_manifest, state="disabled")
    manifest_exporter.pack(side="left", padx=5)

    heading(settings, "Advanced preferences")
    resume_button.pack(anchor="w", pady=(0,4))
    tools_host.button(settings, "Search settings", owner_profile_window).pack(anchor="w")
    heading(settings, "Appearance")
    ttk.Checkbutton(settings, text="Animate stars", variable=chrome.motion).pack(anchor="w")
    install_sam_accounting(settings, stop.sam_accounting_status, busy)
    heading(settings, "Recovery")
    ttk.Button(settings, text="Recover interrupted Council attempts", command=recover_council).pack(anchor="w")
    ttk.Button(settings, text="Recover interrupted advisory attempts", command=recover_advisory).pack(anchor="w")

    heading(help_page, "Getting started")
    for line in ("1. Choose Engage on Home. Select a source tile for retained findings, or use the task list for work status.",
                  "2. Reports retains full live activity, up to 30 recent cycle briefs and their file results. Choose a cycle to review it.",
                 "3. Emergency halt stops scheduling. After closing and reopening the application, choose Engage to start again."):
        ttk.Label(help_page, text=line, wraplength=440, justify="left").pack(anchor="w", pady=2)
    ttk.Label(help_page, text="In Reports → Work files, open the inbox to add CSVs or flat JSON records with text values. Scout checks CSV columns and converts JSON to CSV. Select a file to see its result or what needs attention.", wraplength=490, justify="left").pack(anchor="w", pady=4)
    heading(help_page, "Check the local research tools")
    diagnostics = action_row(help_page)
    launch = ttk.Button(diagnostics, text="Run example", command=run)
    launch.pack(side="left")
    diagnostic_buttons=[]
    for fixture_id,label in (("procurement","Run procurement fixture"),("digital_services","Run digital services fixture")):
        button=ttk.Button(diagnostics,text=label,command=partial(browser_diagnostic,fixture_id))
        button.pack(side="left",padx=2)
        diagnostic_buttons.append(button)
    for button in (launch,importer,simulator,preparer,reference_inspector,*diagnostic_buttons):
        button.configure(state="disabled")
    if gui_smoke:
        try:
            smoke_cockpit(root,halt_button)
        except BaseException:
            close()
            raise
        if (not stop.is_set() or str(launch.cget("state"))!="disabled"
                or str(reference_inspector.cget("state"))!="disabled"):
            raise RuntimeError("desktop did not start halted")
        def check_review_controls(halted):
            if (local_job.pending() or example_review.own
                    or not example_review.stop.instate(["disabled"])
                    or any(button.instate(["disabled"]) != halted for button in example_review.ask)
                    or ("Halted" in example_review.label.cget("text")) != halted):
                raise RuntimeError("Local review controls diverged from the Governor")
        check_review_controls(True)
        from time import monotonic, sleep
        root.geometry("800x550")
        root.deiconify()
        for tab_name, page_widget in pages.items():
            tabs.select(page_widget)
            root.update_idletasks()
            if (tabs.tab(tabs.select(), "text") != tab_name or not halt_button.winfo_ismapped()
                    or halt_button.winfo_rooty() >= page_widget.winfo_rooty() or not stop.is_set()):
                raise RuntimeError("Tab navigation lost the global halt control or changed runtime state")
        tabs.select(research)
        research_buttons = find_actions.winfo_children()
        root.update()
        research_buttons[0].focus_force()
        research_buttons[0].invoke()
        first_tool = tools_host.stack[-1]
        if (first_tool.winfo_toplevel() is not root or tabs.select() != str(tools_host.page)
                or any(isinstance(w, tk.Toplevel) for w in root.winfo_children())):
            raise RuntimeError("Research opened a second native window")
        tabs.select(research)
        research_buttons[0].invoke()
        if tools_host.stack != [first_tool] or not halt_button.winfo_viewable():
            raise RuntimeError("Reopening Research added a duplicate tool or hid Emergency halt")
        tools_host.back.invoke()
        if tools_host.stack or tabs.select() != str(research) or str(tools_host.page) in tabs.tabs():
            raise RuntimeError("Back did not return to Research and remove the empty Tools tab")
        root.update()
        if root.focus_get() != research_buttons[0]:
            raise RuntimeError("Back did not restore focus to the launching control")
        if logo.width() != 32 or logo.height() != 32 or not logo.transparency_get(0, 0):
            raise RuntimeError("Expected a proportional transparent header logo")
        tabs.select(home)
        if os.name == "nt":
            from nexus_exchange.account_vault import AccountVault
            native = AccountVault(directory)
            native.save("sam", {"key": "synthetic-gui-check"})
            if native.load("sam") != {"key": "synthetic-gui-check"}:
                raise RuntimeError("Packaged Windows credential protection round trip failed")
            native.forget("sam")
        work_folder(directory, INBOX).joinpath("demo.json").write_text('[{"name":"Scout"}]', encoding="utf-8")
        work_folder(directory, INBOX).joinpath("fix.csv").write_text("id\n=formula\n", encoding="utf-8")
        from threading import Event
        release_search = Event()
        # Exercise the upgrade path through the packaged UI using a previous-format brief.
        old_brief = dict(format="nexus-engagement-brief-v1", finished="2025-05-01T10:00:00+00:00",
                         status="Partial coverage", sources=[], notes=["Earlier cycle fixture"], shortlist=[],
                         jobs=dict(produced=0, existing=0, held=0, full=False, items=[]), external_actions=0)
        (directory / cycle_history.BRIEF).write_text(json.dumps(old_brief), encoding="utf-8")
        engage_button.invoke()
        deadline = monotonic() + 8
        try:
            while monotonic() < deadline:
                root.update()
                if any(row[1:3] == ("Engaged", "UK Find a Tender") for row in home_live.visible.values()):
                    break
                sleep(0.01)
            if (not home_live.visible or not any(row[1] == "Engaged" for row in home_live.visible.values())
                    or not any(row[1:3] == ("Pending", "CanadaBuys") for row in review.activity.visible.values())
                    or future is None or future.done()):
                raise RuntimeError("Both live views must show work before the source returns")
        finally:
            release_search.set()
        deadline = monotonic() + 20
        while future is not None and monotonic() < deadline:
            root.update()
            sleep(0.01)
        brief = cycle_history.latest(directory)
        if future is not None or not engaged or not brief or len(brief["sources"]) != len(PUBLIC_SOURCES) + 1 or not cycle_timer.pending:
            raise RuntimeError("One-click first-run engagement did not compile and schedule the next search")
        sam_result = next(item for item in brief["sources"] if item["source"] == "sam")
        if sam_result["status"] != "Skipped" or "Accounts" not in sam_result["detail"]:
            raise RuntimeError("Missing SAM key was not reported on the initial cycle")
        open_brief()
        if tabs.select() != str(reports) or review.tabs.select() != str(review.summary):
            raise RuntimeError("Home did not open the full-window report")
        if ("Journal: succeeded (report digest matches; local evidence only)" not in review.text.get("1.0", "end")
                or "Journal: succeeded (report digest matches; local evidence only)" not in cycle_status.cget("text")):
            raise RuntimeError("Current report did not distinguish the task journal outcome")
        review.tabs.select(review.files)
        root.update_idletasks()
        if (not review.listing.winfo_ismapped() or len(review.items) != 2
                or "fix.csv" not in review.detail.cget("text") or brief["jobs"]["produced"] != 1):
            raise RuntimeError("Work files did not show the completed and held inbox jobs")
        picker = review.pickers[1]
        picker.current(1)
        picker.event_generate("<<ComboboxSelected>>")
        root.update()
        if (review.items or "Earlier cycle fixture" not in review.text.get("1.0", "end")
                or "Journal: legacy report" not in review.text.get("1.0", "end")):
            raise RuntimeError("Cycle selector did not switch the brief and its file results together")
        review.update_cycles(brief)
        if not review.pinned or review.items:
            raise RuntimeError("Live update changed the selected historical cycle")
        open_brief()
        if review.pinned is not None or len(review.items) != 2:
            raise RuntimeError("Home did not restore the latest report")
        # Accelerate exactly one real scheduled repeat in this owned GUI smoke.
        # The production cadence above remains one hour; use the same timer path.
        first_id = brief["cycle_id"]
        completed_files = work_folder(directory, OUTPUTS)
        before_files = {path.name: path.read_bytes() for path in completed_files.glob("*.csv")}
        cycle_timer.cancel()
        cycle_timer.schedule(1, start_cycle)
        deadline = monotonic() + 20
        while monotonic() < deadline:
            root.update()
            if (future is None and latest_brief is not None
                    and latest_brief["cycle_id"] != first_id and cycle_timer.pending):
                break
            sleep(0.01)
        repeated = cycle_history.latest(directory)
        if (future is not None or not cycle_timer.pending or not repeated
                or repeated["cycle_id"] == first_id or repeated["external_actions"] != 0
                or repeated["jobs"]["produced"] != 0 or repeated["jobs"]["existing"] != 1
                or repeated["jobs"]["held"] != 1 or not before_files
                or {path.name: path.read_bytes() for path in completed_files.glob("*.csv")} != before_files
                or "Journal: succeeded (report digest matches; local evidence only)" != review.journal_status(repeated)):
            raise RuntimeError("Scheduled Scout repeat failed or altered completed work")
        if "Compared with the previous brief" not in review.text.get("1.0", "end"):
            raise RuntimeError("Scheduled repeat did not compare the two journal-bound briefs")
        tabs.select(home)
        halt_button.invoke()
        if cycle_timer.pending or engaged or not stop.is_set():
            raise RuntimeError("Emergency halt did not cancel recurring engagement")
        resume_button.invoke()
        if stop.is_set() or str(launch.cget("state"))!="normal":
            raise RuntimeError("explicit offline resume failed")
        launch.invoke()
        deadline = monotonic() + 20
        while future is not None:
            if monotonic() >= deadline:
                raise RuntimeError("Home example did not finish")
            root.update()
            sleep(0.01)
        if not result_panel.winfo_ismapped() or not output.get("1.0", "end").strip():
            raise RuntimeError("Home did not show the example result")
        tabs.select(reports)
        review.tabs.select(review.live_page)
        refresh()
        review.activity.query.set("OFFLINE SCREENING")
        if len(review.activity.visible) != 1 or next(iter(review.activity.visible.values()))[1] != "Completed":
            raise RuntimeError("Live report did not show the completed manual task")
        home_live.query.set("fix.csv")
        if len(home_live.visible) != 2 or any(row[1] != "Needs attention" for row in home_live.visible.values()):
            raise RuntimeError("Home live search did not retain a held file")
        review.activity.query.set("no such event")
        if review.activity.visible or not home_live.visible:
            raise RuntimeError("Live activity filters leaked across tabs")
        home_live.query.set("")
        review.activity.query.set("")
        halt()
        if (not stop.is_set() or str(launch.cget("state"))!="disabled"
                or str(preparer.cget("state"))!="disabled"
                or str(reference_inspector.cget("state"))!="disabled"
                or not manifest_exporter.instate(["disabled"])):
            raise RuntimeError("desktop emergency halt failed")
        check_review_controls(True)
        resume()
        check_review_controls(False)
        if stop.is_set():
            raise RuntimeError("desktop smoke resume failed")
        if any(str(button.cget("state"))!="normal" for button in (preparer, reference_inspector, *diagnostic_buttons)):
            raise RuntimeError("Scout diagnostic did not enable after resume")
        root.withdraw()
        def wait_for_diagnostic():
            deadline=monotonic()+20
            while stop.browser_process_pending():
                if monotonic()>=deadline:
                    raise RuntimeError("Scout GUI diagnostic did not drain")
                root.update()
                sleep(0.01)
            root.update()
        for fixture_id in ("procurement","digital_services"):
            if not browser_diagnostic(fixture_id) or not stop.browser_process_pending():
                raise RuntimeError("Scout native process did not reserve")
            if not council_blocked() or any(str(button.cget("state"))!="disabled"
                                          for button in diagnostic_buttons):
                raise RuntimeError("Scout concurrent controls not blocked")
            wait_for_diagnostic()
            shown=output.get("1.0","end")
            report=json.loads(shown.split("\n",1)[1])
            if (report["fixture_id"]!=fixture_id or not report["child_process_completed"]
                    or report["worker_pid"]==os.getpid() or report["network_enabled"]
                    or report["fixture_report"]["attempts"]!=2):
                raise RuntimeError("Scout native process smoke failed")
        if not browser_diagnostic("procurement"):
            raise RuntimeError("Scout cancellation fixture did not reserve")
        halt()
        resume()
        if not stop.is_set() or not stop.browser_process_pending():
            raise RuntimeError("Scout halt did not block resume before drain")
        wait_for_diagnostic()
        if (any(str(button.cget("state"))!="disabled" for button in diagnostic_buttons)
                or browser_diagnostic("procurement")
                or output.get("1.0","end").strip()):
            raise RuntimeError("Scout diagnostic halt suppression failed")
        resume()
        window = browse_archive()
        if window.winfo_toplevel() != root or review.tabs.select() != str(window):
            raise RuntimeError("Opportunity archive must open inside Reports")
        leads_window = browse_leads()
        profile_window = owner_profile_window()
        pathway_window = revenue_workspace()
        trade_window = trade_catalog()
        routes_window = trade_routes_window()
        sample_id = "0"*32
        sample_lead = dict(notice_id=sample_id,title="Synthetic GUI fixture",deadline=None,
            source_url=notice_url(sample_id),research_candidate=False,
            blockers=["SYNTHETIC_FIXTURE"],todo=[dict(instruction=text) for _,text in CHECKS])
        ted_sample=dict(sample_lead,notice_id="1-2026",source_url=ted_notice_url("1-2026"),
            earliest_deadline_date="2026-12-03",title="Synthetic TED fixture",
            blockers=["EXACT_LOT_DEADLINE_UNVERIFIED", "OWNER_APPROVAL_REQUIRED"])
        ted_window=show_source_results(dict(format="nexus-ted-research-v1",returned=1,
            requests=0,leads=[ted_sample],truncated=False))
        fts_sample=dict(sample_lead,notice_id="000001-2026",source_url=fts_notice_url("000001-2026"),
            title="Synthetic UK FTS fixture", blockers=["COLLECTION_WINDOW_INCOMPLETE"])
        fts_window=show_source_results(dict(format="nexus-fts-research-v1",returned=1,
            requests=0,leads=[fts_sample],truncated=False))
        canada_sample=dict(sample_lead,notice_id="cb-1",source_url=canada_notice_url("cb-1"),
            title="Synthetic CanadaBuys fixture",earliest_deadline_date="2026-12-01",
            blockers=["DATASET_STALE", "EXACT_DEADLINE_TIMEZONE_UNVERIFIED"])
        canada_window=show_source_results(dict(format="nexus-canada-research-v1",returned=1,
            requests=0,leads=[canada_sample],truncated=False))
        spending_sample=dict(sample_lead,notice_id="CONT_AWD_SYNTHETIC_9700_-NONE-_-NONE-",
            source_url=award_url("CONT_AWD_SYNTHETIC_9700_-NONE-_-NONE-"),title="Synthetic prime award",
            blockers=["HISTORICAL_AWARD_NOT_SOLICITATION", "CASH_EXPOSURE_UNKNOWN"])
        spending_window=show_source_results(dict(format="nexus-usaspending-research-v1",returned=1,
            requests=0,leads=[spending_sample],truncated=False))
        # Populate a synthetic local history row for the checklist smoke.
        stamp=datetime.now(timezone.utc)
        todo_fixture=dict(sample_lead,retrieved_at=stamp.isoformat(),execution_eligible=False,
            external_authority=False,cash_exposure=None,
            blockers=["SYNTHETIC_FIXTURE","CASH_EXPOSURE_UNKNOWN","OWNER_APPROVAL_REQUIRED"])
        saved_report = dict(format="nexus-sam-research-v1", returned=1, requests=1, leads=[todo_fixture],
                            truncated=False, page_sha256=["0"*64])
        with LeadStore(directory / "scout-leads.sqlite3") as fixture_store:
            fixture_store.record(saved_report, now=stamp, halted=False)
            todo_row=fixture_store.browse(now=stamp,source="sam",halted=False)["leads"][0]
        # Live source tiles use the same retained finding rows as their drill-down.
        feed.put("source-dashboard-fixture", [
            finding_row("sam", SOURCE_LABELS["sam"], todo_fixture),
            finding_row("ted", SOURCE_LABELS["ted"], ted_sample)], stamp)
        refresh()
        tabs.select(home)
        home_sources.tiles["sam"].invoke()
        if (home_sources.selected_source != "sam" or len(home_live.visible) != 1
                or next(iter(home_live.visible.values()))[2] != todo_fixture["title"]
                or not home_sources.tiles["sam"].cget("text").splitlines()[-1].startswith("1 ·")):
            raise RuntimeError("Home source dashboard did not scope its retained findings")
        home_sources.browse.invoke()
        if tabs.select() != str(tools_host.page) or tools_host.stack[-1].winfo_toplevel() != root:
            raise RuntimeError("Source dashboard did not open the inline history workspace")
        tools_host.go_back()
        tabs.select(home)
        home_sources.back.invoke()
        if home_sources.selected_source is not None or any(row[1] == "Finding" for row in home_live.visible.values()):
            raise RuntimeError("Home task list mixed source findings after Back")
        todo_window=checklist_window(todo_row,root,smoke=True)
        if local_job.pending():
            raise RuntimeError("Opening a Scout view must never run a local model")
        # Use the first-run workflow to set up the profile needed by the receipt smoke.
        def descendants(parent):
            for child in parent.winfo_children():
                yield child
                yield from descendants(child)

        def control(parent, kind, label):
            return next(widget for widget in descendants(parent)
                        if isinstance(widget, kind) and widget.cget("text") == label)

        for pane in (research, todo_window, ted_window, fts_window, canada_window, spending_window):
            for title in ("Ask Gemma 4", "Ask DeepSeek", "Stop review"):
                control(pane, ttk.Button, title)
        for pane, expected in ((ted_window, "each lot"), (fts_window, "incomplete"),
                               (canada_window, "newest dataset"), (spending_window, "separate open notice")):
            widget = next(w for w in descendants(pane) if isinstance(w, ScrolledText))
            first = widget.get("1.0", "1.end")
            if not first.startswith("Next check — ") or expected not in first or str(widget["state"]) != "disabled":
                raise RuntimeError("Scout next check missing or editable")

        ted_text = next(w for w in descendants(ted_window) if isinstance(w, ScrolledText))
        if "OWNER_APPROVAL_REQUIRED" not in ted_text.get("1.0", "end"):
            raise RuntimeError("Scout next check hid the owner hold")

        # Exercise the actual Atlas Tools pane with a user-selected synthetic manifest.
        atlas_path = directory / "atlas-smoke.json"
        atlas_codes = [dict(scheme="CPV", code="30200000")]
        declaration = dict(scheme="EXAMPLE", identifier="buyer", name="Synthetic buyer",
            roles=["buyer"], classifications=atlas_codes, regions=["US-CA"], currency="USD",
            capacity="2000", source_url="https://example.org/registry", observed_at=stamp.isoformat())
        atlas_fixture = dict(format="nexus-atlas-review-v1",
            opportunity=dict(source="example", external_id="atlas-smoke", title="Synthetic Atlas notice",
                source_url="https://example.org/notice", retrieved_at=stamp.isoformat(),
                deadline=(stamp+timedelta(days=1)).isoformat(), currency="USD", amount="1000"),
            buyer=declaration, suppliers=[
                dict(declaration, identifier="held", name="Synthetic held", roles=["supplier"], capacity="999"),
                dict(declaration, identifier="eligible", name="Synthetic eligible", roles=["supplier"])],
            classifications=atlas_codes, region="US-CA")
        atlas_path.write_text(json.dumps(atlas_fixture), encoding="utf-8")
        atlas_window = open_atlas_window(root, halt_check=stop.is_set, busy_check=busy,
            select_file=lambda **_kwargs: str(atlas_path.resolve()))
        atlas_button = control(atlas_window, ttk.Button, "Review local manifest")
        atlas_button.invoke()
        atlas_tree = next(w for w in descendants(atlas_window) if isinstance(w, ttk.Treeview))
        atlas_rows = atlas_tree.get_children()
        if (atlas_window.winfo_toplevel() != root or len(atlas_rows) != 2 or
                [atlas_tree.set(row, "disposition") for row in atlas_rows] != ["Eligible / unverified", "Held"]):
            raise RuntimeError("Atlas native shortlist did not retain eligible and held declarations")
        atlas_tree.selection_set(atlas_rows[1])
        atlas_tree.event_generate("<<TreeviewSelect>>")
        root.update()
        atlas_details = next(w for w in descendants(atlas_window) if isinstance(w, ScrolledText))
        if "SUPPLIER_CAPACITY_INSUFFICIENT" not in atlas_details.get("1.0", "end"):
            raise RuntimeError("Atlas native shortlist lost the held candidate reason")
        atlas_path.write_bytes(b"{}")
        atlas_button.invoke()
        if atlas_tree.get_children() or atlas_details.get("1.0", "end").strip():
            raise RuntimeError("Rejected Atlas manifest retained a previous shortlist")
        atlas_window.destroy()

        # The compiled archive mode binds normalized observations, not party claims.
        from nexus_exchange.local_import import FORMAT as COMPILED_FORMAT
        compiled = dict(format=COMPILED_FORMAT, publisher="atlas-smoke",
            source_url="https://example.org/compiled", retrieved_at=stamp.isoformat(),
            releases=[dict(ocid="ocds-atlas-smoke", id="release-1",
                date=(stamp-timedelta(hours=1)).isoformat(), tag=["compiled"],
                buyer={"id":"b"}, parties=[
                    dict(id="b", roles=["buyer"], identifier={"scheme":"NEXUS-SEC-CIK","id":"123"}),
                    dict(id="s", roles=["supplier"], identifier={"scheme":"EXAMPLE","id":"supplier"})],
                tender=dict(status="active", title="Synthetic compiled Atlas notice",
                    value=dict(amount=1000, currency="USD"),
                    tenderPeriod=dict(endDate=(stamp+timedelta(days=1)).isoformat())))])
        compiled_archive = (directory / "archive.sqlite3").absolute()
        with OpportunityArchive(compiled_archive) as archive:
            archive.record([r.observation for r in evaluate_snapshots(compiled["publisher"],
                compiled["releases"], compiled["source_url"], compiled["retrieved_at"],
                now=stamp, halted=False)])
        atlas_path.write_text(json.dumps(compiled), encoding="utf-8")
        removal_confirmations = iter((False, True))
        retention_confirmations = iter((False, True, True))
        sec_confirmations = iter((False, True))
        provider_confirmations = iter((False, True, True))
        def confirm_provider(_title, message, **kwargs):
            if (kwargs.get("default") != messagebox.NO or "fixture@example.test" not in message
                    or "GET https://data.sec.gov/" not in message):
                raise RuntimeError("SEC provider consent did not disclose exact transmission or default No")
            return next(provider_confirmations)
        requester_values = iter(("Synthetic fixture", "fixture@example.test") * 3)
        sec_path = directory / "atlas-sec-smoke.json"
        sec_raw = json.dumps(dict(cik="123", entityType="operating", name="SYNTHETIC COMPANY",
            phone="PRIVATE_NOT_PROJECTED", filings=dict(recent=dict(
                accessionNumber=[], filingDate=[], form=[])))).encode("utf-8")
        sec_path.write_bytes(sec_raw)
        atlas_window = open_atlas_window(root, halt_check=stop.is_set, busy_check=busy,
            select_file=lambda **kwargs: str((sec_path if kwargs.get("filetypes") ==
                [("Local SEC submissions JSON", "*.json")] else atlas_path).resolve()),
            compiled_archive_path=compiled_archive,
            confirm_revoke=lambda *_args, **_kwargs: next(removal_confirmations),
            confirm_retention=lambda *_args, **_kwargs: next(retention_confirmations),
            confirm_sec=lambda *_args, **_kwargs: next(sec_confirmations),
            dispatch_sec=sec_dispatch.start, confirm_sec_provider=confirm_provider,
            ask_sec_requester=lambda *_args, **_kwargs: next(requester_values))
        archive_button = control(atlas_window, ttk.Button, "Match compiled archive")
        archive_button.invoke()
        atlas_details = next(w for w in descendants(atlas_window) if isinstance(w, ScrolledText))
        if ("Saved compiled observation SHA-256:" not in atlas_details.get("1.0", "end")
                or "PARTY_CLAIMS_NOT_ARCHIVED" not in atlas_details.get("1.0", "end")):
            raise RuntimeError("Compiled Atlas archive match lost provenance or holds")
        # The two-file correlation uses exact historical scope and cannot promote a party.
        from hashlib import sha256
        from nexus_exchange.ocds_parties import inspect_archived_organization_batch
        from nexus_exchange.atlas_workspace import CORRELATION_FORMAT
        with OpportunityArchive.open_read_only(compiled_archive) as archive:
            evidence, = inspect_archived_organization_batch(atlas_path.read_bytes(),
                archive=archive, now=stamp, halted=False)
        from nexus_exchange.atlas_memory_recall import review_claim_receipt
        preview_button = control(atlas_window, ttk.Button, "Preview retention")
        retain_button = control(atlas_window, ttk.Button, "Retain selected receipt")
        recall_button = control(atlas_window, ttk.Button, "Recall stored claims")
        picker = next(w for w in recall_button.master.winfo_children() if isinstance(w, ttk.Combobox))
        preview_picker = next(w for w in retain_button.master.winfo_children() if isinstance(w, ttk.Combobox))
        def select_preview():
            preview_button.invoke()
            if not retain_button.instate(("disabled",)):
                raise RuntimeError("Atlas retention allowed save before explicit selection")
            preview_picker.current(0)
            preview_picker.event_generate("<<ComboboxSelected>>")
            root.update()
            if (evidence.archive_observation_sha256 not in atlas_details.get("1.0", "end")
                    or retain_button.instate(("disabled",))):
                raise RuntimeError("Atlas retention preview lost exact evidence or selection")
        def saved_receipt():
            return review_claim_receipt(compiled_archive_path=compiled_archive,
                opportunity_key=evidence.opportunity_key, manifest_sha256=evidence.manifest_sha256,
                approved=True, halt_check=lambda: False)
        select_preview()
        retain_button.invoke()  # Decline.
        if saved_receipt() is not None or preview_picker.get():
            raise RuntimeError("Declined retention wrote a receipt or kept a stale preview")
        select_preview()
        original = atlas_path.read_bytes()
        atlas_path.write_bytes(original + b" ")
        retain_button.invoke()  # Confirmed but the source changed.
        if saved_receipt() is not None or preview_picker.get():
            raise RuntimeError("Changed source survived Atlas retention confirmation")
        atlas_path.write_bytes(original)
        select_preview()
        retain_button.invoke()
        receipt = saved_receipt()
        if (receipt is None or receipt.external_authority or preview_picker.get()
                or "HISTORICAL STORED CLAIMS ONLY" not in atlas_details.get("1.0", "end")):
            raise RuntimeError("Atlas confirmed retention did not persist one unverified receipt")
        control(atlas_window, ttk.Button, "List stored organization receipts").invoke()
        picker.current(0)
        control(atlas_window, ttk.Button, "Recall stored claims").invoke()
        recalled = atlas_details.get("1.0", "end")
        if (receipt.manifest_sha256 not in recalled
                or "HISTORICAL STORED CLAIMS ONLY" not in recalled
                or "NO INDEPENDENT VERIFICATION OR AUTHORITY" not in recalled):
            raise RuntimeError("Atlas native receipt recall lost scope or mandatory holds")
        sec_button = control(atlas_window, ttk.Button, "Review local SEC JSON")
        sec_picker = next(w for w in sec_button.master.winfo_children() if isinstance(w, ttk.Combobox))
        cik_entry = next(w for w in sec_button.master.winfo_children() if type(w) is ttk.Entry)
        def select_sec_claim():
            if len(sec_picker.cget("values")) != 1 or not sec_button.instate(("disabled",)):
                raise RuntimeError("Atlas SEC review must require exactly selected recalled claim")
            sec_picker.current(0)
            sec_picker.event_generate("<<ComboboxSelected>>")
            root.update()
            cik_entry.insert(0, "123")
            if sec_button.instate(("disabled",)):
                raise RuntimeError("Atlas SEC claim selection was not enabled")
        select_sec_claim()
        sec_button.invoke()  # Decline.
        if sec_picker.get() or cik_entry.get() or atlas_details.get("1.0", "end").strip():
            raise RuntimeError("Declined SEC review retained transient evidence")
        recall_button.invoke()
        select_sec_claim()
        sec_button.invoke()
        sec_details = atlas_details.get("1.0", "end")
        if (sha256(sec_raw).hexdigest() not in sec_details or receipt.observation_sha256 not in sec_details
                or "LOCAL_RESPONSE_ORIGIN_UNAUTHENTICATED" not in sec_details
                or "NO INDEPENDENT VERIFICATION OR AUTHORITY" not in sec_details
                or "PRIVATE_NOT_PROJECTED" in sec_details or "SYNTHETIC COMPANY" in sec_details
                or sec_picker.get() or cik_entry.get() or saved_receipt() != receipt):
            raise RuntimeError("Atlas local SEC comparison lost evidence holds or retained transient input")
        # Exercise the shared root dispatch slot with an owned synthetic worker.
        # The injected callable is captured by executor.submit; no SEC transport is used.
        from nexus_exchange import atlas_sec_task as sec_task
        from nexus_exchange import atlas_sec_provider as sec_provider
        claim_key = next(key for key, scheme, role in receipt.claims if scheme == "NEXUS-SEC-CIK")
        consent = sec_provider.prepare_sec_provider_consent(selected_receipt=receipt,
            organization_key=claim_key, declared_cik="123", requester_organization="Synthetic fixture",
            requester_email="fixture@example.test")
        sec_entered, sec_release = Event(), Event()
        delivered = []
        def synthetic_sec_read(*_args):
            sec_entered.set()
            if not sec_release.wait(10):
                raise RuntimeError("SEC fixture release timed out")
            return sec_provider.SecProviderReview(receipt.opportunity_key, receipt.manifest_sha256,
                receipt.observation_sha256, claim_key, consent.role, consent.endpoint,
                sha256(sec_raw).hexdigest(), datetime.now(timezone.utc), ("SOURCE_ASSERTIONS_ONLY",))
        original_sec_read = sec_task._read_once
        sec_task._read_once = synthetic_sec_read
        try:
            sec_dispatch.start(preview=consent, compiled_archive_path=compiled_archive,
                approved=True, owner_current=lambda: True, deliver=delivered.append)
            if not busy() or not sec_entered.wait(3):
                raise RuntimeError("SEC root dispatch did not reserve the shared worker")
            halt()
            resume()
            if not stop.is_set() or not busy():
                raise RuntimeError("SEC pending work did not interlock resume")
            sec_release.set()
            deadline = monotonic() + 15
            while busy() and monotonic() < deadline:
                root.update()
                sleep(0.01)
            if busy() or [item.state for item in delivered] != ["DISCARDED"]:
                raise RuntimeError("SEC halted work was not drained and withheld")
            resume()
            if stop.is_set():
                raise RuntimeError("SEC drained work blocked explicit offline resume")
            sec_dispatch.start(preview=consent, compiled_archive_path=compiled_archive,
                approved=True, owner_current=lambda: True, deliver=delivered.append)
            deadline = monotonic() + 15
            while busy() and monotonic() < deadline:
                root.update()
                sleep(0.01)
            if busy() or [item.state for item in delivered] != ["DISCARDED", "COMPLETE"]:
                raise RuntimeError("SEC root did not deliver one synthetic terminal result")
            provider_button = control(atlas_window, ttk.Button, "Fetch SEC metadata")
            recall_button.invoke()
            select_sec_claim()
            sec_entered.clear()
            provider_button.invoke()  # Default-No fixture declines.
            if busy() or sec_entered.is_set() or cik_entry.get():
                raise RuntimeError("Declined native SEC consent launched or retained input")
            recall_button.invoke()
            select_sec_claim()
            sec_release.clear()
            provider_button.invoke()
            if not busy() or not sec_entered.wait(3):
                raise RuntimeError("Confirmed native SEC consent did not reserve worker")
            atlas_window.host.tabs.select(atlas_window.origin)
            root.update()
            sec_release.set()
            deadline = monotonic() + 15
            while busy() and monotonic() < deadline:
                root.update()
                sleep(0.01)
            atlas_window.host.show(atlas_window)
            root.update()
            if busy() or "HISTORICAL SEC PROVIDER METADATA" in atlas_details.get("1.0", "end"):
                raise RuntimeError("Hidden Atlas pane published a cancelled SEC response")
            recall_button.invoke()
            select_sec_claim()
            provider_button.invoke()
            deadline = monotonic() + 15
            while busy() and monotonic() < deadline:
                root.update()
                sleep(0.01)
            result_text = atlas_details.get("1.0", "end")
            if (busy() or "HISTORICAL SEC PROVIDER METADATA" not in result_text
                    or sha256(sec_raw).hexdigest() not in result_text
                    or receipt.observation_sha256 not in result_text
                    or "fixture@example.test" in result_text or "Synthetic fixture" in result_text
                    or cik_entry.get() or saved_receipt() != receipt):
                raise RuntimeError("Native SEC result lost provenance or retained requester input")
        finally:
            sec_release.set()
            sec_dispatch.cancel()
            sec_task._read_once = original_sec_read
        sec_path.unlink()
        remove_button = control(atlas_window, ttk.Button, "Remove selected receipt")
        remove_button.invoke()  # Declined confirmation; the stored receipt must survive.
        control(atlas_window, ttk.Button, "Recall stored claims").invoke()
        if "HISTORICAL STORED CLAIMS ONLY" not in atlas_details.get("1.0", "end"):
            raise RuntimeError("Declined Atlas receipt removal changed the archive")
        remove_button.invoke()  # Explicit confirmation of the same selected digest pair.
        if ("Removed one local receipt" not in atlas_details.get("1.0", "end")
                or picker.get() or picker.cget("values")):
            raise RuntimeError("Atlas receipt removal failed or retained stale selection")
        control(atlas_window, ttk.Button, "List stored organization receipts").invoke()
        if picker.cget("values"):
            raise RuntimeError("Removed Atlas receipt still appears in fresh inventory")
        with OpportunityArchive.open_read_only(compiled_archive) as archive:
            if not archive.history_for(receipt.opportunity_key, now=stamp, limit=1):
                raise RuntimeError("Atlas receipt removal deleted its saved observation")
        declaration_path = directory / "atlas-declarations-smoke.json"
        correlation = dict(format=CORRELATION_FORMAT, opportunity_key=evidence.opportunity_key,
            compiled_manifest_sha256=sha256(atlas_path.read_bytes()).hexdigest(),
            archive_observation_sha256=evidence.archive_observation_sha256,
            buyer=dict(declaration, scheme="NEXUS-SEC-CIK", identifier="123"),
            suppliers=[dict(declaration, identifier="supplier", roles=["supplier"])],
            classifications=atlas_codes, region="US-CA")
        declaration_path.write_text(json.dumps(correlation), encoding="utf-8")
        atlas_window.destroy()
        selections = iter((str(atlas_path.resolve()), str(declaration_path.resolve())))
        atlas_window = open_atlas_window(root, halt_check=stop.is_set, busy_check=busy,
            select_file=lambda **_kwargs: next(selections), compiled_archive_path=compiled_archive)
        control(atlas_window, ttk.Button, "Correlate archived declarations").invoke()
        atlas_details = next(w for w in descendants(atlas_window) if isinstance(w, ScrolledText))
        if ("ALL CANDIDATES HELD" not in atlas_details.get("1.0", "end")
                or "INDEPENDENT_PARTY_VERIFICATION_REQUIRED" not in atlas_details.get("1.0", "end")
                or "Supplier role asserted: yes" not in atlas_details.get("1.0", "end")):
            raise RuntimeError("Atlas correlation lost role overlap or mandatory holds")
        atlas_window.destroy()
        declaration_path.unlink()
        atlas_window = open_atlas_window(root, halt_check=stop.is_set, busy_check=busy,
            select_file=lambda **_kwargs: str(atlas_path.resolve()), compiled_archive_path=compiled_archive)
        archive_button = control(atlas_window, ttk.Button, "Match compiled archive")
        archive_button.invoke()
        atlas_details = next(w for w in descendants(atlas_window) if isinstance(w, ScrolledText))
        compiled["releases"][0]["tender"]["title"] = "Changed compiled notice"
        atlas_path.write_text(json.dumps(compiled), encoding="utf-8")
        archive_button.invoke()
        if atlas_details.get("1.0", "end").strip():
            raise RuntimeError("Rejected compiled archive comparison retained old claims")
        atlas_window.destroy()
        atlas_fixture.pop("opportunity")
        atlas_fixture["format"]="nexus-atlas-scout-declarations-v1"
        atlas_path.write_text(json.dumps(atlas_fixture), encoding="utf-8")
        atlas_scope=(todo_row["source"],todo_row["key"],todo_row["observation_sha256"])
        atlas_window=open_atlas_window(root,halt_check=stop.is_set,busy_check=busy,
            select_file=lambda **_kwargs: str(atlas_path.resolve()),scout_scope=atlas_scope,
            archive_path=directory/"scout-leads.sqlite3")
        control(atlas_window,ttk.Button,"Review local manifest").invoke()
        atlas_tree=next(w for w in descendants(atlas_window) if isinstance(w,ttk.Treeview))
        atlas_rows=atlas_tree.get_children()
        atlas_details=next(w for w in descendants(atlas_window) if isinstance(w,ScrolledText))
        if (len(atlas_rows)!=2 or any(atlas_tree.set(row,"disposition")!="Held" for row in atlas_rows)
                or atlas_scope[2] not in atlas_details.get("1.0","end")
                or "SCOUT_SCOPE_NOT_VERIFIED" not in atlas_details.get("1.0","end")):
            raise RuntimeError("Scout-bound Atlas native review failed to preserve scope and holds")
        atlas_window.destroy()
        atlas_path.unlink()

        run(lambda *, halted: saved_report, target="Synthetic search result", scout=True)
        deadline = monotonic() + 20
        while future is not None:
            if monotonic() >= deadline:
                raise RuntimeError("Synthetic result did not reach Home")
            root.update()
            sleep(0.01)
        if latest_results_window is None or latest_results_window.winfo_toplevel() != root:
            raise RuntimeError("Home did not retain the completed search results")
        tabs.select(home)
        recorded = store.read()
        select_result()
        results_window = latest_results_window
        if not results_window.winfo_exists() or store.read() != recorded or busy():
            raise RuntimeError("Reopening search results must reuse the completed report")
        control(results_window, ttk.Button, "Review checklist").invoke()
        reopened = results_window.nametowidget("checklist")
        if reopened.winfo_toplevel() != root:
            raise RuntimeError("Checklist opened outside the main window")
        review_tasks = next(widget for widget in descendants(reopened) if isinstance(widget, ttk.Treeview))
        if not any(review_tasks.set(item, "state") == "Evidence noted" for item in review_tasks.get_children()):
            raise RuntimeError("Search result failed to reopen its saved checklist notes")
        control(reopened, ttk.Button, "Back to notices").invoke()
        empty_window = show_source_results(dict(saved_report, returned=0, leads=[]))
        if not control(empty_window, ttk.Button, "Review checklist").instate(["disabled"]):
            raise RuntimeError("Empty search result enabled checklist review")
        empty_window.destroy()

        setup = discovery_window()
        start_search = control(setup, ttk.Button, "Search selected plan")
        if not start_search.instate(["disabled"]):
            raise RuntimeError("A fresh planner must wait for search settings")
        control(setup, ttk.Button, "Search settings").invoke()
        editor = tools_host.stack[-1]
        if editor is setup or editor.previous is not setup or editor.winfo_toplevel() is not root:
            raise RuntimeError("Search settings did not open inside the current workspace")
        hours = next(widget for widget in descendants(editor) if widget.winfo_name() == "hours")
        hours.delete(0, "end")
        hours.insert(0, "20")
        for source in PUBLIC_SOURCES:
            checkbox = control(editor, ttk.Checkbutton, SOURCE_LABELS[source])
            if not checkbox.instate(["selected"]):
                raise RuntimeError("Fresh search settings did not preselect public sources")
            checkbox.invoke()
        control(editor, ttk.Checkbutton, "SAM.gov").invoke()
        control(editor, ttk.Button, "Save and return").invoke()
        declared = load_profile(directory, halt_check=stop.is_set)
        if (editor.winfo_exists() or start_search.instate(["disabled"])
                or declared["sources"] != ["sam"] or declared["hours_per_week"] != 20 or busy()):
            raise RuntimeError("Saving search settings must return to a ready, idle planner")
        setup.destroy()
        # Bind the existing owned synthetic observation to an exact search receipt.
        # No provider call, key, or additional observation is needed.
        from nexus_exchange.scout_discovery import build_plan
        from nexus_exchange.operator_capabilities import CSV_ID
        fixture_plan=build_plan(declared,CSV_ID,now=stamp,halted=False)
        fixture_option=next(row for row in fixture_plan["options"] if row["procurement_type"]=="k")
        _,fixture_query=resolve_query(fixture_plan,fixture_option["option_id"],declared,now=stamp,halted=False)
        with LeadStore(directory/"scout-leads.sqlite3") as fixture_store:
            inserted=fixture_store.record(dict(format="nexus-sam-research-v1",returned=1,
                leads=[todo_fixture],truncated=False,page_sha256=["0"*64],
                query=fixture_query.parameters(stamp),requests=1),now=stamp,halted=False,
                discovery=dict(plan=fixture_plan,option_id=fixture_option["option_id"],
                               profile=declared,started_at=stamp,task_id=uuid4().hex))
            if inserted!=0:
                raise RuntimeError("Synthetic receipt duplicated an existing observation")
        discovery=discovery_window(smoke=True)
        discovery.destroy()
        with LeadStore(directory / "scout-leads.sqlite3") as fixture_store:
            scenario_row=fixture_store.browse(now=datetime.now(timezone.utc),source="sam",profile=declared,halted=False)["leads"][0]
        scenario_window=open_scenario_window(root,scenario_row,directory=directory,halt_check=stop.is_set,
            council_action=council_action,council_blocked=council_blocked,
            operator_action=operator_action,operator_blocked=council_blocked,csv_action=csv_action,smoke=True)
        ranking_window=open_ranking_window(root,directory=directory,halt_check=stop.is_set,
            review_tasks=checklist_window,council_action=council_action,council_blocked=council_blocked,
            operator_action=operator_action,operator_blocked=council_blocked,csv_action=csv_action,
            smoke=True,initial_source="sam")
        # Synthetic saved-plan Council review and owner-drained recovery.
        from nexus_exchange.scenario_store import ScenarioStore
        from nexus_exchange.council_attempts import CouncilAttemptStore
        from nexus_exchange.scenario_council import ScenarioCouncil
        from nexus_exchange.council_coordinator import _prepare
        with ScenarioStore(directory/"scout-leads.sqlite3") as fixture_plans:
            saved=fixture_plans.list(context_for(scenario_row),halted=False)
            key=saved[0]["plan_id"]
        reviewed=council_action("history",key)
        if (reviewed["attempts_used"]!=1 or reviewed["external_authority"]
                or reviewed["attempts"][0]["audit_state"]!="RECORDED"):
            raise RuntimeError("Council runtime review smoke failed")
        # Reserve a second synthetic attempt, but do not dispatch it.
        fixture_council=ScenarioCouncil(directory,halt_check=stop.is_set)
        with fixture_council._snapshot(key) as (_snapshot,task,_artifacts):
            handoff,_=_prepare(task,2)
            with CouncilAttemptStore(directory/"council.sqlite3") as fixture_ledger:
                fixture_ledger.reserve(handoff,now=datetime.now(timezone.utc),halted=False)
        halt()
        resume()
        if not stop.is_set():
            raise RuntimeError("Council reservation did not block resume")
        recovered=recover_council()
        if recovered!=dict(recovered=1,escalated=0) or not stop.is_set():
            raise RuntimeError("Council recovery did not preserve halt")
        resume()
        if stop.is_set():
            raise RuntimeError("Council explicit resume failed")
        history=stop.council_action("history",key)
        if [item["audit_state"] for item in history["attempts"]]!=["RECORDED","INTERRUPTED_NO_REPORT"]:
            raise RuntimeError("Council recovery lost historical audit")
        # Owned fixture only: reserve reference metadata, not a model call.
        from nexus_exchange.advisory_attempts import AdvisoryAttemptStore, DB_NAME
        advisory_snapshot=stop.council_action("inspect",key)
        with AdvisoryAttemptStore(directory/DB_NAME) as advisory_store:
            advisory_store.reserve(advisory_snapshot,"d"*64,now=datetime.now(timezone.utc),
                                   approved=True,halted=stop.is_set())
        halt()
        resume()
        if not stop.is_set():
            raise RuntimeError("Advisory reservation did not block resume")
        recovered=recover_advisory()
        if recovered!=dict(recovered=1,escalated=0) or not stop.is_set():
            raise RuntimeError("Advisory recovery did not preserve halt")
        resume()
        if stop.is_set():
            raise RuntimeError("Advisory explicit resume failed")
        with AdvisoryAttemptStore(directory/DB_NAME,existing_only=True) as advisory_store:
            if advisory_store.status(key,halted=False)["state"]!="INTERRUPTED":
                raise RuntimeError("Advisory reservation replay or recovery mismatch")
        # Run only an owned deterministic child in the GUI/frozen smoke.
        # This does not dispatch a real model or consume a saved-plan attempt.
        from nexus_exchange.advisory_process import run_advisory_fixture
        advisory_fixture=run_advisory_fixture(stop.council_action("inspect",key),
                                             approved=True,halt_check=stop.is_set)
        if (advisory_fixture["worker_pid"]==os.getpid()
                or advisory_fixture["child_process_completed"] is not True
                or advisory_fixture["review"]["source_hold"] is None
                or advisory_fixture["model_executed"] is not False
                or advisory_fixture["external_authority"] is not False):
            raise RuntimeError("Advisory child fixture scope or lifecycle mismatch")
        # Separate synthetic research-candidate fixture: keep earlier source-held
        # scenario and ranking smoke unchanged. Never query a live source.
        operator_stamp=datetime.now(timezone.utc)
        operator_notice="1"*32
        operator_fixture=dict(todo_fixture,notice_id=operator_notice,
            source_url=notice_url(operator_notice),title="Synthetic RFQ opportunity",
            retrieved_at=operator_stamp.isoformat(),
            deadline=(operator_stamp+timedelta(days=7)).isoformat(),
            research_candidate=True,blockers=["CASH_EXPOSURE_UNKNOWN","OWNER_APPROVAL_REQUIRED"])
        with ScenarioStore(directory/"scout-leads.sqlite3") as fixture_plans:
            fixture_plans.record(dict(format="nexus-sam-research-v1",returned=1,
                leads=[operator_fixture],truncated=False,page_sha256=["1"*64]),
                now=operator_stamp,halted=False)
            operator_row=next(row for row in fixture_plans.browse(now=operator_stamp,
                source="sam",profile=declared,halted=False)["leads"] if row["notice_id"]==operator_notice)
            operator_key=fixture_plans.save(context_for(operator_row),saved[0]["scenario"],
                saved[0]["plan"],profile=declared,now=operator_stamp,halted=False)
        operator_window=open_operator_window(root,plan_id=operator_key,action=operator_action,
            blocked_check=council_blocked,smoke=True)
        operator_window.destroy()
        csv_source=directory/"synthetic-csv-input.csv"
        csv_destination=directory/"synthetic-csv-output.csv"
        csv_source.write_bytes(b"name,id\nBeta,002\nAlpha,001\n")
        csv_evidence=directory/"synthetic-obligation-evidence.txt"
        csv_evidence.write_bytes(b"Owned synthetic evidence fixture; no real customer acceptance.")
        try:
            from hashlib import sha256
            from nexus_exchange.ranking_workspace import RankingWorkspace
            from nexus_exchange.scout_requirements_form import open_service_requirements_window
            owned=csv_source.read_bytes()
            expected_scoped=b'"id","name"\r\n"001","Alpha"\r\n"002","Beta"\r\n'
            scoped_window=open_service_requirements_window(root,
                RankingWorkspace(directory,halt_check=stop.is_set),context_for(operator_row),
                operator_row["title"],plan_id=operator_key,sample_action=csv_action,
                blocked_check=council_blocked,smoke_sample=(csv_source,len(owned),sha256(owned).hexdigest(),expected_scoped,
                    directory/"synthetic-scoped-output.csv"))
            scoped_window.destroy()
            csv_window=open_csv_window(root,plan_id=operator_key,action=csv_action,
                blocked_check=council_blocked,smoke_paths=(csv_source,csv_destination),smoke_evidence=csv_evidence)
            csv_window.destroy()
            json_source=directory/"synthetic-json-input.json"
            json_destination=directory/"synthetic-json-output.csv"
            json_source.write_bytes(b'[{"name":"Beta","id":"002"},{"id":"001","name":"Alpha"}]')
            json_window=open_csv_window(root,plan_id=operator_key,action=csv_action,
                blocked_check=council_blocked,source_format="UTF8_JSON_RECORDS",
                smoke_paths=(json_source,json_destination))
            json_window.destroy()
            if json_destination.read_bytes()!=csv_destination.read_bytes():
                raise RuntimeError("JSON conversion native output mismatch")
            profile_destination=directory/"synthetic-csv-profile.csv"
            profile_window=open_csv_window(root,plan_id=operator_key,action=csv_action,
                blocked_check=council_blocked,operation="COLUMN_PROFILE",
                smoke_paths=(csv_source,profile_destination))
            profile_window.destroy()
            expected_profile=(b'"column","row_count","empty_count","whitespace_only_count","nonblank_count","distinct_nonblank_count","min_chars","max_chars"\r\n'
                b'"id","2","0","0","2","2","3","3"\r\n"name","2","0","0","2","2","4","5"\r\n')
            if profile_destination.read_bytes()!=expected_profile:
                raise RuntimeError("CSV quality report native output mismatch")
            right_csv=directory/"synthetic-csv-right.csv"
            right_csv.write_bytes(b"id,name\n001,Alfa\n003,Gamma\n")
            reconcile_destination=directory/"synthetic-csv-reconciliation.csv"
            reconcile_window=open_csv_window(root,plan_id=operator_key,action=csv_action,
                blocked_check=council_blocked,operation="RECONCILE",
                smoke_paths=(csv_source,right_csv,reconcile_destination))
            reconcile_window.destroy()
            expected_reconciliation=(b'"record_key","status","changed_field_count","changed_name"\r\n'
                b'"001","CHANGED","1","YES"\r\n"002","LEFT_ONLY","0","NOT_COMPARED"\r\n"003","RIGHT_ONLY","0","NOT_COMPARED"\r\n')
            if reconcile_destination.read_bytes()!=expected_reconciliation:
                raise RuntimeError("CSV reconciliation native output mismatch")
        except BaseException:
            close()
            raise
        root.update_idletasks()
        root.update()
        ranking_window.destroy()
        scenario_window.destroy()
        todo_window.destroy()
        spending_window.destroy()
        profile_window.destroy()
        leads_window.destroy()
        canada_window.destroy()
        fts_window.destroy()
        ted_window.destroy()
        window.destroy()
        pathway_window.destroy()
        trade_window.destroy()
        routes_window.destroy()
        results_window.destroy()
        # Start an explicitly approved synthetic reservation immediately before
        # closing. Even an already-finished child is busy until owner collection.
        from nexus_exchange.council_workspace import CouncilWorkspace
        # Separate saved plan: exercise the root's normal completion callback
        # before the original plan's interrupted shutdown path.
        completed_workspace=CouncilWorkspace(operator_key,action=council_action,blocked_check=council_blocked)
        completed_ticket=completed_workspace.launch_advisory(lambda preview: True)
        try:
            if completed_ticket["attempt"]!=1 or not busy():
                raise RuntimeError("Native advisory did not reserve a first attempt")
            deadline=monotonic()+20
            while busy():
                if monotonic()>=deadline:
                    raise RuntimeError("Native advisory owner collection timed out")
                root.update()
                sleep(0.01)
            displayed=output.get("1.0","end")
            if (stop.is_set() or "SYNTHETIC ADVISORY — historical local fixture only" not in displayed
                    or operator_key not in displayed or not exporter.instate(["disabled"])
                    or launch.instate(["disabled"])
                    or completed_workspace.advisory_status()["state"]!="REVIEWED"
                    or completed_workspace.advisory_status()["next_attempt"] is not None):
                raise RuntimeError("Native advisory completion was not safely displayed")
            halt()
            if operator_key in output.get("1.0","end") or not stop.is_set():
                raise RuntimeError("Halt did not withhold historical advisory output")
            resume()
            if stop.is_set():
                raise RuntimeError("Reviewed advisory unexpectedly blocked explicit resume")
        except BaseException:
            close()
            raise
        shutdown_workspace=CouncilWorkspace(key,action=council_action,blocked_check=council_blocked)
        shutdown_ticket=shutdown_workspace.launch_advisory(lambda preview: True)
        try:
            if (shutdown_ticket["attempt"]!=2 or not busy() or not council_blocked()
                    or not stop.status()["advisory_cleanup_unconfirmed"]):
                raise RuntimeError("Desktop did not interlock reserved advisory worker")
        finally:
            close()
        # The normal close path must halt and drain before releasing ownership.
        # Startup may reconcile the interrupted attempt, never publish its result.
        with RuntimeGuard(directory) as restarted:
            if (not restarted.is_set() or restarted.status()["advisory_cleanup_unconfirmed"]
                    or restarted.advisory_recovered_count!=1):
                raise RuntimeError("Desktop advisory shutdown did not recover safely")
            with AdvisoryAttemptStore(directory/DB_NAME,existing_only=True) as ledger:
                state=ledger.status(key,halted=False)
                if state["state"]!="INTERRUPTED" or state["attempts_used"]!=2:
                    raise RuntimeError("Desktop shutdown replayed or lost an advisory attempt")
        return
    root.mainloop()

if __name__ == "__main__":
    from multiprocessing import freeze_support
    freeze_support()
    if "--recovery-self-test" in sys.argv:
        if sys.argv[1:]!=["--recovery-self-test"]:
            sys.exit(1)
        from nexus_exchange.database_backup import run_recovery_self_test
        run_recovery_self_test()
        sys.exit(0)
    if "--genesis-self-test" in sys.argv:
        from nexus_exchange.genesis_diagnostic import run_desktop_diagnostic
        from nexus_exchange.preview_bundle import verify_genesis_self_test
        args=sys.argv[1:]
        prefix="--genesis-expected-sha256="
        expected=None
        if len(args)==2 and args[0]=="--genesis-self-test" and args[1].startswith(prefix):
            expected=args[1][len(prefix):]
        elif args!=["--genesis-self-test"]:
            sys.exit(1)
        try:
            verify_genesis_self_test(run_desktop_diagnostic(confirmed=True),expected_sha=expected)
        except ValueError:
            sys.exit(1)
        sys.exit(0)
    if "--fixture-process-self-test" in sys.argv:
        from nexus_exchange.browser_process import run_isolated_fixture
        for fixture_id in ("procurement","digital_services"):
            result=run_isolated_fixture(fixture_id,halted=False)
            if (result["fixture_id"]!=fixture_id or result["worker_pid"]==os.getpid()
                    or not result["child_process_completed"]
                    or result["network_enabled"] or result["browser_executed"]):
                sys.exit(1)
        sys.exit(0)
    if "--gui-self-test" in sys.argv:
        from nexus_exchange.database_backup import run_recovery_self_test
        from tempfile import TemporaryDirectory
        # Both source and frozen GUI smoke runs must pass closed-state recovery.
        run_recovery_self_test()
        with TemporaryDirectory() as directory:
            main(data_directory=directory,gui_smoke=True)
        # Exercise a real on-disk legacy recovery rejection and owner release.
        with TemporaryDirectory() as directory:
            with RuntimeGuard(directory) as fixture_guard:
                fixture_feed = ActivityFeed(fixture_guard.events.db)
                fixture_feed.put("fixture", [("fixture", "Engaged", "Fixture", "")],
                                 datetime.now(timezone.utc))
                fixture_guard.events.db.execute(
                    "UPDATE scout_activity SET state='invalid-fixture-state' WHERE item='fixture'")
                before = fixture_guard.events.db.execute("SELECT * FROM scout_activity").fetchall()
            try:
                main(data_directory=directory,gui_smoke=True)
            except ActivityMaintenanceRequired:
                pass
            else:
                raise RuntimeError("Invalid activity storage did not block desktop startup")
            with RuntimeGuard(directory) as restarted:
                after = restarted.events.db.execute("SELECT * FROM scout_activity").fetchall()
                if not restarted.is_set() or before != after:
                    raise RuntimeError("Maintenance startup changed activity or failed to retain halt")
        sys.exit(0)
    if "--self-test" in sys.argv:
        import tkinter
        if not callable(tkinter.Tk):
            raise RuntimeError("Tk desktop unavailable")
        result=demo()
        sys.exit(0 if len(result)==1 and result[0].screening.eligible_for_review else 1)
    main()
