"""Offline, closed-instance database backup and new-directory recovery.

Trusted cooperating local application/filesystem only. No network, encryption,
authenticity claim, live migration, overwrite, or automatic recovery/resume.
Explicitly excludes user-selected evidence files and exported artifacts.
"""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from tempfile import TemporaryDirectory

from .runtime_guard import _lock, MAX_REVISION, RuntimeGuard
from .event_store import read_projection
from .windows_names import reserved_component
from .opportunity_archive import validate_observation_snapshot
from .advisory_attempts import validate_ledger_snapshot
from .quote_history_store import (DB_NAME as QUOTE_HISTORY_DB, MAX_DB_BYTES as MAX_QUOTE_HISTORY_DB_BYTES,
                                  validate_history_snapshot)
from . import advisory_launch_marker, scout_snapshot
from .scout import _timestamp
from .cycle_history import BRIEF, MAX_BYTES as MAX_REPORT_BYTES, decode as decode_report, validate_archive

FORMAT="nexus-local-database-backup-v1"
REPORT_FORMAT="nexus-local-database-backup-v2"
MANIFEST="BACKUP.json"
MAX_DB_BYTES=128*1024*1024
MAX_TOTAL_BYTES=512*1024*1024
MAX_MANIFEST_BYTES=16384
REQUIRED="events.sqlite3"
LOCK="runtime.lock"
# Required subset of tables, not a migration or exhaustive schema audit.
DATABASES={
    REQUIRED:("events","runtime_guard_v1"),
    "archive.sqlite3":("observations_v1",),
    "scout-leads.sqlite3":("scout_observations_v1",),
    "owner-profile.sqlite3":("owner_profile_v1",),
    "scout-todo.sqlite3":("scout_checklists_v1",),
    "council.sqlite3":("council_attempts_v1",),
    "local-advisory.sqlite3":("advisory_attempts_v1",),
    "operator.sqlite3":("operator_drafts_v1",),
    "operator-recipients.sqlite3":("operator_recipients_v1",),
    "operator-threads.sqlite3":("operator_threads_v1",),
    "operator-obligations.sqlite3":("csv_obligations_v1","csv_obligation_notes_v1"),
    "operator-simulated-invoices.sqlite3":("sim_invoices_v1","sim_receipts_v1"),
    QUOTE_HISTORY_DB:("quote_history_v1",),
}
_FLAGS=("encrypted","publisher_authenticated","independently_verified",
        "production_ready","automatic_resume","external_authority")


def _confirm(value):
    if value is not True:
        raise PermissionError("explicit offline maintenance confirmation required")


def _json(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)


def _digest(value):
    return sha256(_json(value).encode("ascii")).hexdigest()


def _pairs(pairs):
    out={}
    for key,value in pairs:
        if key in out:
            raise ValueError("duplicate backup metadata key")
        out[key]=value
    return out


def _no_constant(_):
    raise ValueError("invalid backup metadata constant")


def _path(value):
    try:
        raw=os.fspath(value)
        if (type(raw) is not str or not os.path.isabs(raw) or len(raw)>4096
                or raw.startswith(("//","\\\\")) or ".." in Path(raw).parts):
            raise ValueError()
        path=Path(raw)
        if os.name=="nt" and any(reserved_component(part) for part in path.parts[1:]):
            raise ValueError()
        # Resolve the existing parent but deny final links. This is not
        # protection from malicious ancestor swaps or mapped network drives.
        return path.parent.resolve(strict=True)/path.name
    except (OSError,ValueError,TypeError,OverflowError):
        raise ValueError("select an absolute trusted local directory") from None


def _directory(value):
    path=_path(value)
    try:
        info=path.lstat()
    except OSError:
        raise ValueError("existing local directory required") from None
    if (not stat.S_ISDIR(info.st_mode)
            or getattr(info,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("existing local directory required")
    return path


def _destination(value,source):
    path=_path(value)
    if (path==source or source in path.parents or path in source.parents
            or os.path.lexists(path)):
        raise ValueError("select a distinct new sibling/external directory")
    return path


def _regular(path):
    info=path.lstat()
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("regular local backup file required")
    return info


def _identity(info):
    return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)


def _maximum(name):
    if name==QUOTE_HISTORY_DB:
        return MAX_QUOTE_HISTORY_DB_BYTES
    return MAX_REPORT_BYTES if name==BRIEF else MAX_DB_BYTES


def _scan(source,*,backup=False,include_report=False):
    """Reject known SQLite sidecars and unknown database-like names."""
    files=[]
    for entry in source.iterdir():
        name=entry.name
        lower=name.lower()
        if name in DATABASES or (include_report and name==BRIEF):
            info=_regular(entry)
            if not 1<=info.st_size<=_maximum(name):
                raise ValueError("database outside backup size bound")
            files.append(name)
        elif backup:
            if name!=MANIFEST:
                raise ValueError("unexpected file in backup directory")
        elif (lower.endswith((".sqlite",".sqlite3",".db",".db3","-wal","-shm","-journal"))
              or any(lower.startswith(n.lower()+"-") for n in DATABASES)):
            raise ValueError("unknown database or SQLite sidecar; close and review first")
    files.sort()
    if REQUIRED not in files:
        raise ValueError("runtime database required")
    return files


def _stream(path,maximum,*,output=None,retain=False):
    """Hash/copy regular bytes without following final links."""
    initial=_regular(path)
    if not 1<=initial.st_size<=maximum:
        raise ValueError("backup file outside size bound")
    flags=os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0)
    fd=os.open(path,flags)
    try:
        before=os.fstat(fd)
        if (not stat.S_ISREG(before.st_mode) or initial.st_size!=before.st_size
                or (initial.st_ino and before.st_ino and
                    (initial.st_dev,initial.st_ino)!=(before.st_dev,before.st_ino))):
            raise ValueError("backup file changed")
        digest=sha256()
        data=bytearray()
        size=0
        while True:
            block=os.read(fd,min(65536,maximum+1-size))
            if not block:
                break
            size+=len(block)
            if size>maximum:
                raise ValueError("backup file outside size bound")
            digest.update(block)
            if output is not None and output.write(block)!=len(block):
                raise OSError("short backup write")
            if retain:
                data.extend(block)
        if (size!=before.st_size or _identity(before)!=_identity(os.fstat(fd))
                or _identity(initial)!=_identity(_regular(path))):
            raise ValueError("backup file changed")
    finally:
        os.close(fd)
    return dict(bytes=size,sha256=digest.hexdigest()),bytes(data) if retain else None


def _state(raw):
    if (type(raw) is not dict or set(raw)!={"state","reason","revision","changed_at"}
            or raw["state"]!="halted" or raw["reason"]!="shutdown"
            or type(raw["revision"]) is not int or not 1<=raw["revision"]<=MAX_REVISION
            or type(raw["changed_at"]) is not str
            or _timestamp(raw["changed_at"]).isoformat(timespec="microseconds")!=raw["changed_at"]):
        raise ValueError("cleanly shut-down runtime required")
    return raw


def _read_runtime_rows(db):
    """Bound the runtime row projection before values cross into Python."""
    return db.execute("""
        SELECT CASE WHEN typeof(slot)='integer' THEN slot END,
               CASE WHEN typeof(state)='text' AND length(CAST(state AS BLOB))<=32 THEN state END,
               CASE WHEN typeof(reason)='text' AND length(CAST(reason AS BLOB))<=32 THEN reason END,
               CASE WHEN typeof(revision)='integer' THEN revision END,
               CASE WHEN typeof(changed_at)='text' AND length(CAST(changed_at AS BLOB))<=128 THEN changed_at END
        FROM main.runtime_guard_v1 LIMIT 2
    """).fetchall()


def _configure_snapshot_connection(db):
    """Fail closed if SQLite does not enforce the required read policy."""
    for pragma in ("trusted_schema", "ignore_check_constraints", "writable_schema", "read_uncommitted"):
        db.execute(f"PRAGMA {pragma}=OFF")
        if db.execute(f"PRAGMA {pragma}").fetchone() != (0,):
            raise ValueError("SQLite snapshot connection policy mismatch")
    db.execute("PRAGMA query_only=ON")
    if db.execute("PRAGMA query_only").fetchone() != (1,):
        raise ValueError("SQLite snapshot connection policy mismatch")


def _require_snapshot_schema(db, required):
    """Check only the known required names; never project arbitrary schema text."""
    for name in required:
        if db.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' "
                      "AND name COLLATE BINARY=? LIMIT 1", (name,)).fetchone() != (1,):
            raise ValueError("SQLite snapshot schema mismatch")


@contextmanager
def _open_snapshot(path):
    """Do not initialize schemas or create sidecars during closed-copy checks."""
    uri = path.resolve(strict=True).as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        _configure_snapshot_connection(db)
        db.execute("BEGIN")
        yield db


def _database(path,name,*,validate_journal=False):
    """Read only, with no SQLite sidecars. Requires a closed trusted snapshot."""
    with _open_snapshot(path) as db:
        if db.execute("PRAGMA quick_check(1)").fetchall()!=[("ok",)]:
            raise ValueError("SQLite snapshot integrity failure")
        _require_snapshot_schema(db, DATABASES[name])
        if name==REQUIRED:
            rows=_read_runtime_rows(db)
            if len(rows)!=1 or rows[0][0]!=1:
                raise ValueError("invalid runtime state")
            state=_state(dict(zip(("state","reason","revision","changed_at"),rows[0][1:])))
            if validate_journal:
                # SQLite quick_check validates pages, not event transitions.
                # Preserve valid interrupted/unconfirmed history without replay.
                read_projection(db)
                validate_archive(db)
                advisory_launch_marker.validate_snapshot(db)
            return state
        if name == "archive.sqlite3" and validate_journal:
            validate_observation_snapshot(db)
        if name == "local-advisory.sqlite3" and validate_journal:
            validate_ledger_snapshot(db)
        # Receipts need semantic validation in both backup formats.
        if name == QUOTE_HISTORY_DB:
            validate_history_snapshot(db)
    return None


def _manifest(files,state,build_id=None):
    if build_id is not None and (type(build_id) is not str or not re.fullmatch("[0-9a-f]{40}",build_id)):
        raise ValueError("exact application commit required")
    allowed=set(DATABASES)|({BRIEF} if build_id is not None else set())
    if type(files) is not list or not 1<=len(files)<=len(allowed):
        raise ValueError("invalid backup file list")
    names=[]
    total=0
    for row in files:
        if (type(row) is not dict or set(row)!={"name","bytes","sha256"}
                or type(row["name"]) is not str or row["name"] not in allowed
                or type(row["bytes"]) is not int or not 1<=row["bytes"]<=_maximum(row["name"])
                or type(row["sha256"]) is not str or not re.fullmatch("[0-9a-f]{64}",row["sha256"])):
            raise ValueError("invalid backup file descriptor")
        names.append(row["name"])
        total+=row["bytes"]
    if names!=sorted(set(names)) or REQUIRED not in names or total>MAX_TOTAL_BYTES:
        raise ValueError("invalid backup inventory")
    payload=dict(format=FORMAT,kind="LOCAL_DATABASES_ONLY",files=files,
                 total_bytes=total,runtime_state=_state(state),**dict.fromkeys(_FLAGS,False))
    if build_id is not None:
        payload.update(format=REPORT_FORMAT,kind="LOCAL_DATABASES_AND_LATEST_SCOUT",
                       application_commit_asserted=build_id,latest_report_present=BRIEF in names)
    return dict(payload,manifest_sha256=_digest(payload))


def _metadata(raw):
    try:
        data=json.loads(raw.decode("ascii"),object_pairs_hook=_pairs,parse_constant=_no_constant)
        if type(data) is not dict:
            raise ValueError()
        expected=_manifest(data.get("files"),data.get("runtime_state"),
                           data.get("application_commit_asserted") if data.get("format")==REPORT_FORMAT else None)
        if (_json(expected)+"\n").encode("ascii")!=raw:
            raise ValueError()
        return expected
    except (ValueError,TypeError,UnicodeError,RecursionError):
        raise ValueError("invalid backup manifest") from None


def _validate_snapshot(path,name,*,validate_journal=False):
    if name==BRIEF:
        _,raw=_stream(path,MAX_REPORT_BYTES,retain=True)
        decode_report(raw)
        return None
    return _database(path,name,validate_journal=validate_journal)


def _expected_manifest_pin(value):
    if value is not None and (type(value) is not str or not re.fullmatch("[0-9a-f]{64}",value)):
        raise ValueError("invalid expected backup manifest SHA-256")
    return value


def verify_backup(directory,*,expected_manifest_sha256=None):
    """Verify exact known file inventory, hashes, SQLite and halted state.

    An optional separately recorded digest selects one exact manifest; it
    is a content identity, not authentication or authorization to restore.
    """
    pin=_expected_manifest_pin(expected_manifest_sha256)
    path=_directory(directory)
    _,raw=_stream(path/MANIFEST,MAX_MANIFEST_BYTES,retain=True)
    manifest=_metadata(raw)
    if pin is not None and manifest["manifest_sha256"]!=pin:
        raise ValueError("expected backup manifest SHA-256 mismatch")
    if _scan(path,backup=True,include_report=manifest["format"]==REPORT_FORMAT)!=[row["name"] for row in manifest["files"]]:
        raise ValueError("backup inventory mismatch")
    for row in manifest["files"]:
        observed,_=_stream(path/row["name"],_maximum(row["name"]))
        if observed!={k:row[k] for k in ("bytes","sha256")}:
            raise ValueError("backup file digest mismatch")
        state=_validate_snapshot(path/row["name"],row["name"],
                                 validate_journal=manifest["format"]==REPORT_FORMAT)
        if row["name"]==REQUIRED and state!=manifest["runtime_state"]:
            raise ValueError("backup halt state mismatch")
    # Check links across databases only after every named file has passed
    # its own byte, SQLite and schema checks. Rehash the full set below.
    scout_snapshot.validate(path, {row["name"] for row in manifest["files"]}, _open_snapshot)
    # Semantic checks open SQLite separately from the first byte pass. Detect
    # observed drift during those checks, including changes to earlier files.
    # This is bounded revalidation, not an atomic hostile-filesystem snapshot.
    for row in manifest["files"]:
        observed,_=_stream(path/row["name"],_maximum(row["name"]))
        if observed!={k:row[k] for k in ("bytes","sha256")}:
            raise ValueError("backup file changed during verification")
    _,final_raw=_stream(path/MANIFEST,MAX_MANIFEST_BYTES,retain=True)
    if final_raw!=raw:
        raise ValueError("backup manifest changed during verification")
    if _scan(path,backup=True,include_report=manifest["format"]==REPORT_FORMAT)!=[row["name"] for row in manifest["files"]]:
        raise ValueError("backup inventory changed during verification")
    return manifest


def _copy_new(source,destination,expected=None,*,created,remaining=None):
    """Register ownership after exclusive creation; enforce the copy budget."""
    maximum=_maximum(source.name)
    # A restored file must never consume more than its verified manifest size.
    # Reject growth before writing excess bytes, not after copying and hashing.
    if expected is not None:
        maximum=min(maximum,expected["bytes"])
    if remaining is not None:
        maximum=min(maximum,remaining)
    if maximum<1:
        raise ValueError("backup total size limit")
    with destination.open("xb") as handle:
        created.append(destination)
        observed,_=_stream(source,maximum,output=handle)
        handle.flush()
        os.fsync(handle.fileno())
    if expected is not None and observed!=expected:
        raise ValueError("snapshot changed since verification")
    return observed


def _cleanup(path,created):
    # Only unlink files created by this operation, never recursively delete.
    # Trusted local filesystem required; cleanup failure is surfaced.
    try:
        for item in reversed(created):
            item.unlink(missing_ok=True)
        path.rmdir()
    except OSError:
        raise ValueError("backup cleanup incomplete; inspect new directory") from None


def create_backup(source,destination,*,confirmed=None,build_id=None):
    _confirm(confirmed)
    if build_id is not None and (type(build_id) is not str or not re.fullmatch("[0-9a-f]{40}",build_id)):
        raise ValueError("exact application commit required")
    include_report=build_id is not None
    source=_directory(source)
    destination=_destination(destination,source)
    _regular(source/LOCK)
    try:
        lock=_lock(source/LOCK)
    except OSError:
        raise PermissionError("close application before backup") from None
    created: list[Path]=[]
    try:
        names=_scan(source,include_report=include_report)
        state=_database(source/REQUIRED,REQUIRED)
        if sum(_regular(source/name).st_size for name in names)>MAX_TOTAL_BYTES:
            raise ValueError("backup total size limit")
        destination.mkdir(mode=0o700)
        try:
            files=[]
            remaining=MAX_TOTAL_BYTES
            for name in names:
                target=destination/name
                observed=_copy_new(source/name,target,created=created,remaining=remaining)
                remaining-=observed["bytes"]
                if _validate_snapshot(target,name,validate_journal=include_report)!= (state if name==REQUIRED else None):
                    raise ValueError("copied runtime state mismatch")
                files.append(dict(name=name,**observed))
            if _scan(source,include_report=include_report)!=names or _database(source/REQUIRED,REQUIRED)!=state:
                raise ValueError("source inventory or shutdown state changed")
            # Rehash while holding the cooperative runtime lock.
            for row in files:
                observed,_=_stream(source/row["name"],_maximum(row["name"]))
                if observed!={k:row[k] for k in ("bytes","sha256")}:
                    raise ValueError("source changed during backup")
            manifest=_manifest(files,state,build_id)
            target=destination/MANIFEST
            with target.open("xb") as handle:
                created.append(target)
                handle.write((_json(manifest)+"\n").encode("ascii"))
                handle.flush()
                os.fsync(handle.fileno())
            verified=verify_backup(destination)
            if verified!=manifest:
                raise ValueError("created backup manifest changed")
            return verified
        except BaseException:
            _cleanup(destination,created)
            raise
    finally:
        lock.close()


def restore_backup(source,destination,*,confirmed=None,expected_manifest_sha256=None):
    _confirm(confirmed)
    pin=_expected_manifest_pin(expected_manifest_sha256)
    source=_directory(source)
    destination=_destination(destination,source)
    manifest=(verify_backup(source) if pin is None else
              verify_backup(source,expected_manifest_sha256=pin))
    destination.mkdir(mode=0o700)
    created: list[Path]=[]
    try:
        for row in manifest["files"]:
            target=destination/row["name"]
            expected={k:row[k] for k in ("bytes","sha256")}
            _copy_new(source/row["name"],target,expected,created=created)
            observed,_=_stream(target,_maximum(row["name"]))
            if observed!=expected:
                raise ValueError("restored file digest mismatch")
            state=_validate_snapshot(target,row["name"],
                                     validate_journal=manifest["format"]==REPORT_FORMAT)
            if row["name"]==REQUIRED and state!=manifest["runtime_state"]:
                raise ValueError("restored halt state mismatch")
        if verify_backup(source)!=manifest or _scan(destination,include_report=manifest["format"]==REPORT_FORMAT)!=[r["name"] for r in manifest["files"]]:
            raise ValueError("restore inventory changed")
        # Later semantic checks and source revalidation can take time. Rehash
        # every destination file before reporting success, not just at copy.
        # Bounded drift detection on a cooperating filesystem, not isolation.
        for row in manifest["files"]:
            observed,_=_stream(destination/row["name"],_maximum(row["name"]))
            if observed!={k:row[k] for k in ("bytes","sha256")}:
                raise ValueError("restored file changed during verification")
        if sorted(entry.name for entry in destination.iterdir())!=[r["name"] for r in manifest["files"]]:
            raise ValueError("restore inventory changed")
        # Lock file is deliberately not copied; RuntimeGuard creates it on
        # first launch and persists halted startup before any operation.
        return dict(backup_manifest_sha256=manifest["manifest_sha256"],
                    restored_files=len(manifest["files"]),runtime_state=manifest["runtime_state"],
                    restored=True,**dict.fromkeys(_FLAGS,False))
    except BaseException:
        _cleanup(destination,created)
        raise


def verify_restored_state(source, restored, *, confirmed=None, expected_manifest_sha256=None):
    """Recheck an unused restoration against a separately recorded backup pin.

    Only closed, trusted local directories are supported. No writes, launch,
    authentication or permission to resume; after startup, bytes may differ.
    """
    _confirm(confirmed)
    pin=_expected_manifest_pin(expected_manifest_sha256)
    if pin is None:
        raise ValueError("expected backup manifest SHA-256 required")
    source=_directory(source)
    restored=_directory(restored)
    if source==restored or source in restored.parents or restored in source.parents:
        raise ValueError("select distinct backup and restored directories")
    manifest=verify_backup(source,expected_manifest_sha256=pin)
    names={row["name"] for row in manifest["files"]}

    def check_inventory():
        seen=set()
        for entry in restored.iterdir():
            if entry.name not in names:
                raise ValueError("restored inventory mismatch; verify before first launch")
            seen.add(entry.name)
        if seen!=names:
            raise ValueError("restored inventory mismatch")

    def check_digest(row):
        observed,_=_stream(restored/row["name"],_maximum(row["name"]))
        if observed!={k:row[k] for k in ("bytes","sha256")}:
            raise ValueError("restored file digest mismatch")

    check_inventory()
    for row in manifest["files"]:
        check_digest(row)
        state=_validate_snapshot(restored/row["name"],row["name"],
                                 validate_journal=manifest["format"]==REPORT_FORMAT)
        if row["name"]==REQUIRED and state!=manifest["runtime_state"]:
            raise ValueError("restored halt state mismatch")
    if verify_backup(source,expected_manifest_sha256=pin)!=manifest:
        raise ValueError("backup changed during restored-state verification")
    for row in manifest["files"]:
        check_digest(row)
    check_inventory()
    return dict(backup_manifest_sha256=pin, verified_restored_files=len(names),
                runtime_state=manifest["runtime_state"],exact_restored_state_verified=True,
                **dict.fromkeys(_FLAGS,False))


def run_recovery_self_test():
    """Exercise closed-state recovery with owned synthetic data only."""
    with TemporaryDirectory(prefix="nexus-recovery-self-test-") as temporary:
        root=Path(temporary).resolve()
        source,backup,restored=(root/name for name in ("source","backup","restored"))
        stamp="2020-01-01T00:00:00Z"
        with RuntimeGuard(source) as guard:
            if not guard.is_set():
                raise ValueError("recovery fixture did not start halted")
            for task_id,states in (("recovery-fixture",("queued","running","succeeded")),
                                   ("recovery-queued",("queued",)),
                                   ("recovery-running",("queued","running"))):
                for state in states:
                    guard.events.append(dict(task_id=task_id,target="Synthetic recovery",
                        state=state,timestamp=stamp))
            journal=guard.events.read()
        manifest=create_backup(source,backup,confirmed=True)
        pin=manifest["manifest_sha256"]
        result=restore_backup(backup,restored,confirmed=True,expected_manifest_sha256=pin)
        checked=verify_restored_state(backup,restored,confirmed=True,expected_manifest_sha256=pin)
        if (result.get("restored") is not True or result.get("backup_manifest_sha256")!=pin
                or checked.get("exact_restored_state_verified") is not True
                or checked.get("backup_manifest_sha256")!=pin
                or checked.get("verified_restored_files")!=len(manifest["files"])):
            raise ValueError("recovery fixture restored state not verified")
        with RuntimeGuard(restored) as restarted:
            status=restarted.status()
            if (not restarted.is_set() or status["state"]!="halted"
                    or status["persisted_state"]!="halted" or status["reason"]!="startup"
                    or status["revision"]!=manifest["runtime_state"]["revision"]+1
                    or status["external_authority"] is not False):
                raise ValueError("recovery fixture halted first launch failed")
            recovered=restarted.events.read()
            tail=recovered[len(journal):]
            if (restarted.recovered_count!=2 or len(journal)!=6
                    or recovered[:len(journal)]!=journal or len(tail)!=2
                    or {row["task_id"] for row in tail}!={"recovery-queued","recovery-running"}
                    or any(row["state"]!="interrupted" or row["target"]!="Synthetic recovery"
                           for row in tail)):
                raise ValueError("recovery fixture interruption reconciliation failed")
        with RuntimeGuard(restored) as repeated:
            status=repeated.status()
            if (not repeated.is_set() or status["state"]!="halted"
                    or status["persisted_state"]!="halted" or status["reason"]!="startup"
                    or status["revision"]!=manifest["runtime_state"]["revision"]+3
                    or status["external_authority"] is not False
                    or repeated.recovered_count!=0 or repeated.events.read()!=recovered):
                raise ValueError("recovery fixture repeat launch changed reconciled state")
        if verify_backup(backup,expected_manifest_sha256=pin)!=manifest:
            raise ValueError("recovery fixture backup changed")
        return dict(restored_files=len(manifest["files"]),journal_events=len(recovered),
                    recovered_tasks=2,repeat_recovery_verified=True,
                    halted_first_launch=True,external_authority=False)


def main():
    parser=argparse.ArgumentParser(description="Offline database backup/recovery; never overwrite or resume")
    sub=parser.add_subparsers(dest="operation",required=True)
    for name in ("backup","restore"):
        cmd=sub.add_parser(name)
        cmd.add_argument("source")
        cmd.add_argument("destination")
        cmd.add_argument("--confirm-offline",action="store_true")
        if name=="backup":
            cmd.add_argument("--build-id",help="Assert exact 40-character application commit; include latest Scout report")
        else:
            cmd.add_argument("--expected-manifest-sha256",help="Require a separately recorded backup manifest digest")
    cmd=sub.add_parser("verify")
    cmd.add_argument("source")
    cmd.add_argument("--expected-manifest-sha256",help="Require a separately recorded backup manifest digest")
    cmd=sub.add_parser("verify-restored")
    cmd.add_argument("source")
    cmd.add_argument("restored")
    cmd.add_argument("--confirm-offline",action="store_true")
    cmd.add_argument("--expected-manifest-sha256",required=True,
                     help="Separately recorded backup manifest digest")
    args=parser.parse_args()
    if args.operation=="backup":
        result=create_backup(args.source,args.destination,confirmed=args.confirm_offline,build_id=args.build_id)
    elif args.operation=="restore":
        result=restore_backup(args.source,args.destination,confirmed=args.confirm_offline,
                              expected_manifest_sha256=args.expected_manifest_sha256)
    elif args.operation=="verify-restored":
        result=verify_restored_state(args.source,args.restored,confirmed=args.confirm_offline,
                                     expected_manifest_sha256=args.expected_manifest_sha256)
    else:
        result=verify_backup(args.source,expected_manifest_sha256=args.expected_manifest_sha256)
    print(_json(result))


if __name__=="__main__":
    main()
