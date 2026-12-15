import unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexus_exchange.database_backup import (create_backup,restore_backup,verify_backup,
    verify_restored_state,MANIFEST)
from nexus_exchange.runtime_guard import RuntimeGuard
from nexus_exchange.owner_profile import ProfileStore, normalize_profile
from test_owner_profile import profile


class DatabaseBackupTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.source=self.root/"original"
        self.backup=self.root/"backup"
        self.dest=self.root/"restored"
        self.now=datetime(2026,11,24,12,tzinfo=timezone.utc)
        self.clock=lambda:self.now
        with RuntimeGuard(self.source,clock=self.clock) as guard:
            guard.resume()
            with ProfileStore(self.source/"owner-profile.sqlite3") as store:
                store.save(profile(),halted=False)
        (self.source/"external-evidence.txt").write_bytes(b"owned synthetic private file")

    def create(self,**changes):
        args=dict(confirmed=True)
        args.update(changes)
        return create_backup(self.source,self.backup,**args)

    def test_real_backup_restore_and_startup_halted(self):
        original=(self.source/"events.sqlite3").read_bytes()
        result=self.create()
        self.assertEqual(verify_backup(self.backup),result)
        self.assertEqual([r["name"] for r in result["files"]],
                         ["events.sqlite3","owner-profile.sqlite3"])
        self.assertFalse(result["encrypted"])
        self.assertFalse(result["external_authority"])
        restored=restore_backup(self.backup,self.dest,confirmed=True)
        self.assertEqual(restored["restored_files"],2)
        self.assertFalse(restored["automatic_resume"])
        self.assertFalse((self.dest/"external-evidence.txt").exists())
        self.assertFalse((self.dest/"runtime.lock").exists())
        self.assertEqual((self.dest/"events.sqlite3").read_bytes(),original)
        self.assertEqual((self.source/"events.sqlite3").read_bytes(),original)
        self.now+=timedelta(seconds=1)
        with RuntimeGuard(self.dest,clock=self.clock) as guard:
            self.assertTrue(guard.is_set())
            guard.resume()
            with ProfileStore(self.dest/"owner-profile.sqlite3") as store:
                self.assertEqual(store.load(halted=False),normalize_profile(profile()))

    def test_confirmation_denied_before_destination(self):
        for value in (None,False,1,"true"):
            with self.assertRaises(PermissionError):
                self.create(confirmed=value)
        self.assertFalse(self.backup.exists())
        self.create()
        with self.assertRaises(PermissionError):
            restore_backup(self.backup,self.dest,confirmed=False)
        self.assertFalse(self.dest.exists())

    def test_running_instance_denied_even_halted(self):
        with RuntimeGuard(self.source,clock=self.clock):
            with self.assertRaises(PermissionError):
                self.create()
        self.assertFalse(self.backup.exists())

    def test_existing_destination_and_nested_paths_denied(self):
        self.backup.mkdir()
        sentinel=self.backup/"sentinel"
        sentinel.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            self.create()
        self.assertEqual(sentinel.read_bytes(),b"keep")
        with self.assertRaises(ValueError):
            create_backup(self.source,self.source/"nested",confirmed=True)

    def test_unknown_database_and_sidecar_denied(self):
        for name in ("events.sqlite3-wal","unknown.db","events.sqlite3-journal"):
            path=self.source/name
            path.write_bytes(b"fixture")
            with self.assertRaises(ValueError):
                self.create()
            path.unlink()
        self.assertFalse(self.backup.exists())

    def test_corruption_and_extra_file_rejected_before_restore(self):
        self.create()
        file=self.backup/"owner-profile.sqlite3"
        original=file.read_bytes()
        file.write_bytes(original+b"x")
        with self.assertRaises(ValueError):
            restore_backup(self.backup,self.dest,confirmed=True)
        self.assertFalse(self.dest.exists())
        file.write_bytes(original)
        (self.backup/"extra.txt").write_bytes(b"extra")
        with self.assertRaises(ValueError):
            verify_backup(self.backup)

    def test_verification_rejects_earlier_database_drift_during_semantic_checks(self):
        from nexus_exchange.database_backup import _validate_snapshot
        self.create()
        target=self.backup/"events.sqlite3"
        def change(path,name,**kwargs):
            result=_validate_snapshot(path,name,**kwargs)
            if name=="owner-profile.sqlite3":
                with target.open("ab") as handle:
                    handle.write(b"owned drift")
            return result
        with patch("nexus_exchange.database_backup._validate_snapshot",side_effect=change):
            with self.assertRaisesRegex(ValueError,"backup file changed during verification"):
                verify_backup(self.backup)
        self.assertTrue(target.read_bytes().endswith(b"owned drift"))

    def test_verification_rejects_manifest_drift_during_semantic_checks(self):
        from nexus_exchange.database_backup import _validate_snapshot
        self.create()
        target=self.backup/MANIFEST
        def change(path,name,**kwargs):
            result=_validate_snapshot(path,name,**kwargs)
            if name=="owner-profile.sqlite3":
                with target.open("ab") as handle:
                    handle.write(b" ")
            return result
        with patch("nexus_exchange.database_backup._validate_snapshot",side_effect=change):
            with self.assertRaisesRegex(ValueError,"backup manifest changed during verification"):
                verify_backup(self.backup)
        self.assertTrue(target.read_bytes().endswith(b" "))

    def test_verification_rejects_inventory_drift_during_semantic_checks(self):
        from nexus_exchange.database_backup import _validate_snapshot
        self.create()
        target=self.backup/"unexpected.txt"
        def change(path,name,**kwargs):
            result=_validate_snapshot(path,name,**kwargs)
            if name=="owner-profile.sqlite3":
                target.write_bytes(b"owned drift")
            return result
        with patch("nexus_exchange.database_backup._validate_snapshot",side_effect=change):
            with self.assertRaisesRegex(ValueError,"unexpected file in backup directory"):
                verify_backup(self.backup)
        self.assertEqual(target.read_bytes(),b"owned drift")

    def test_restore_rejects_earlier_destination_drift_during_semantic_checks(self):
        from nexus_exchange.database_backup import _validate_snapshot
        self.create()
        target=self.dest/"events.sqlite3"
        original=(self.backup/"events.sqlite3").read_bytes()
        def change(path,name,**kwargs):
            result=_validate_snapshot(path,name,**kwargs)
            if path.parent==self.dest and name=="owner-profile.sqlite3":
                with target.open("ab") as handle:
                    handle.write(b"owned restore drift")
            return result
        with patch("nexus_exchange.database_backup._validate_snapshot",side_effect=change):
            with self.assertRaisesRegex(ValueError,"restored file changed during verification"):
                restore_backup(self.backup,self.dest,confirmed=True)
        self.assertFalse(self.dest.exists())
        self.assertEqual((self.backup/"events.sqlite3").read_bytes(),original)
        self.assertEqual((self.source/"events.sqlite3").read_bytes(),original)

    def test_restore_rejects_destination_drift_during_final_source_verification(self):
        self.create(build_id="a"*40)
        original=(self.backup/"events.sqlite3").read_bytes()
        target=self.dest/"events.sqlite3"
        def change(path):
            result=verify_backup(path)
            if self.dest.exists():
                with target.open("ab") as handle:
                    handle.write(b"owned late drift")
            return result
        with patch("nexus_exchange.database_backup.verify_backup",side_effect=change):
            with self.assertRaisesRegex(ValueError,"restored file changed during verification"):
                restore_backup(self.backup,self.dest,confirmed=True)
        self.assertFalse(self.dest.exists())
        self.assertEqual((self.backup/"events.sqlite3").read_bytes(),original)
        self.assertEqual((self.source/"events.sqlite3").read_bytes(),original)

    def test_backup_preserves_file_that_preempts_exclusive_copy(self):
        target=self.backup/"owner-profile.sqlite3"
        original_open=Path.open
        def preempt(path,mode="r",*args,**kwargs):
            if path==target and mode=="xb":
                with original_open(path,"xb") as handle:
                    handle.write(b"independent writer")
            return original_open(path,mode,*args,**kwargs)
        with patch.object(Path,"open",preempt):
            with self.assertRaisesRegex(ValueError,"cleanup incomplete"):
                self.create()
        self.assertEqual(target.read_bytes(),b"independent writer")
        self.assertFalse((self.backup/"events.sqlite3").exists())

    def test_backup_preserves_file_that_preempts_exclusive_manifest(self):
        target=self.backup/MANIFEST
        original_open=Path.open
        def preempt(path,mode="r",*args,**kwargs):
            if path==target and mode=="xb":
                with original_open(path,"xb") as handle:
                    handle.write(b"independent manifest")
            return original_open(path,mode,*args,**kwargs)
        with patch.object(Path,"open",preempt):
            with self.assertRaisesRegex(ValueError,"cleanup incomplete"):
                self.create()
        self.assertEqual(target.read_bytes(),b"independent manifest")
        self.assertFalse((self.backup/"events.sqlite3").exists())
        self.assertFalse((self.backup/"owner-profile.sqlite3").exists())

    def test_restore_preserves_file_that_preempts_exclusive_copy(self):
        self.create()
        target=self.dest/"owner-profile.sqlite3"
        original_open=Path.open
        def preempt(path,mode="r",*args,**kwargs):
            if path==target and mode=="xb":
                with original_open(path,"xb") as handle:
                    handle.write(b"independent writer")
            return original_open(path,mode,*args,**kwargs)
        with patch.object(Path,"open",preempt):
            with self.assertRaisesRegex(ValueError,"cleanup incomplete"):
                restore_backup(self.backup,self.dest,confirmed=True)
        self.assertEqual(target.read_bytes(),b"independent writer")
        self.assertFalse((self.dest/"events.sqlite3").exists())
        self.assertEqual(verify_backup(self.backup)["files"][0]["name"],"events.sqlite3")

    def test_partial_owned_copy_is_removed_after_write_failure(self):
        from nexus_exchange.database_backup import _stream
        def fail(path,maximum,**kwargs):
            output=kwargs.get("output")
            if output is not None:
                output.write(b"partial owned output")
                raise OSError("synthetic partial write")
            return _stream(path,maximum,**kwargs)
        with patch("nexus_exchange.database_backup._stream",side_effect=fail):
            with self.assertRaisesRegex(OSError,"synthetic partial write"):
                self.create()
        self.assertFalse(self.backup.exists())

    def test_backup_rejects_growth_beyond_remaining_copy_budget(self):
        from nexus_exchange.database_backup import _validate_snapshot
        source_profile=self.source/"owner-profile.sqlite3"
        budget=sum((self.source/name).stat().st_size
                   for name in ("events.sqlite3","owner-profile.sqlite3"))
        original=source_profile.read_bytes()
        inspected=[]
        def grow(path,name,**kwargs):
            if path.parent==self.backup:
                inspected.append(name)
            result=_validate_snapshot(path,name,**kwargs)
            if path.parent==self.backup and name=="events.sqlite3":
                with source_profile.open("ab") as handle:
                    handle.write(b"synthetic concurrent growth")
            return result
        with patch("nexus_exchange.database_backup.MAX_TOTAL_BYTES",budget), \
             patch("nexus_exchange.database_backup._validate_snapshot",side_effect=grow):
            with self.assertRaisesRegex(ValueError,"backup file outside size bound"):
                self.create()
        self.assertEqual(inspected,["events.sqlite3"])
        self.assertFalse(self.backup.exists())
        self.assertEqual(source_profile.read_bytes(),original+b"synthetic concurrent growth")

    def test_backup_accepts_exact_total_copy_budget(self):
        budget=sum((self.source/name).stat().st_size
                   for name in ("events.sqlite3","owner-profile.sqlite3"))
        with patch("nexus_exchange.database_backup.MAX_TOTAL_BYTES",budget):
            result=self.create()
            self.assertEqual(result["total_bytes"],budget)
            self.assertEqual(verify_backup(self.backup),result)

    def test_backup_rejects_valid_but_different_final_manifest(self):
        from nexus_exchange.database_backup import _manifest, _json
        original=(self.source/"events.sqlite3").read_bytes()
        def substitute(path):
            observed=verify_backup(path)
            replacement=_manifest(observed["files"],observed["runtime_state"],"b"*40)
            (path/MANIFEST).write_bytes((_json(replacement)+"\n").encode("ascii"))
            return verify_backup(path)
        with patch("nexus_exchange.database_backup.verify_backup",side_effect=substitute):
            with self.assertRaisesRegex(ValueError,"created backup manifest changed"):
                self.create(build_id="a"*40)
        self.assertFalse(self.backup.exists())
        self.assertEqual((self.source/"events.sqlite3").read_bytes(),original)

    def test_restore_rejects_source_growth_before_copying_excess(self):
        from nexus_exchange.database_backup import _cleanup
        manifest=self.create()
        source_profile=self.backup/"owner-profile.sqlite3"
        original=source_profile.read_bytes()
        copied=[]
        def grow(path):
            result=verify_backup(path)
            with source_profile.open("ab") as handle:
                handle.write(b"synthetic growth after verification")
            return result
        def inspect_cleanup(path,created):
            copied.extend((item.name,item.stat().st_size) for item in created)
            return _cleanup(path,created)
        with patch("nexus_exchange.database_backup.verify_backup",side_effect=grow), \
             patch("nexus_exchange.database_backup._cleanup",side_effect=inspect_cleanup):
            with self.assertRaisesRegex(ValueError,"backup file outside size bound"):
                restore_backup(self.backup,self.dest,confirmed=True)
        self.assertEqual(copied,[(manifest["files"][0]["name"],manifest["files"][0]["bytes"]),
                                 ("owner-profile.sqlite3",0)])
        self.assertFalse(self.dest.exists())
        self.assertEqual(source_profile.read_bytes(),original+b"synthetic growth after verification")
        self.assertEqual((self.source/"owner-profile.sqlite3").read_bytes(),original)

    def test_restore_accepts_exact_verified_inventory_budget(self):
        manifest=self.create(build_id="a"*40)
        with patch("nexus_exchange.database_backup.MAX_TOTAL_BYTES",manifest["total_bytes"]):
            result=restore_backup(self.backup,self.dest,confirmed=True)
        self.assertEqual(result["restored_files"],len(manifest["files"]))
        self.assertEqual(sum(p.stat().st_size for p in self.dest.iterdir()),manifest["total_bytes"])
        self.assertFalse(result["automatic_resume"])
        self.assertFalse(result["external_authority"])

    def test_failed_copy_removes_only_new_owned_files(self):
        with patch("nexus_exchange.database_backup._copy_new",side_effect=OSError("synthetic write error")):
            with self.assertRaises(OSError):
                self.create()
        self.assertFalse(self.backup.exists())
        self.assertTrue((self.source/"external-evidence.txt").exists())

    def test_rejects_non_shutdown_runtime(self):
        import sqlite3
        db=sqlite3.connect(self.source/"events.sqlite3")
        try:
            db.execute("UPDATE runtime_guard_v1 SET state='offline_ready', reason='explicit_resume'")
            db.commit()
        finally:
            db.close()
        with self.assertRaises(ValueError):
            self.create()
        self.assertFalse(self.backup.exists())

    def test_malformed_manifest_and_no_restore_overwrite(self):
        self.create()
        self.dest.mkdir()
        (self.dest/"sentinel").write_bytes(b"existing")
        with self.assertRaises(ValueError):
            restore_backup(self.backup,self.dest,confirmed=True)
        self.assertEqual((self.dest/"sentinel").read_bytes(),b"existing")
        (self.backup/MANIFEST).write_bytes(b'{"x":1,"x":2}\n')
        with self.assertRaises(ValueError):
            verify_backup(self.backup)


    def test_v2_exact_report_bytes_and_declared_build(self):
        import json
        from hashlib import sha256
        from nexus_exchange.cycle_history import BRIEF
        raw=json.dumps(dict(format="nexus-engagement-brief-v1",status="completed",
                            finished=self.now.isoformat(),jobs={},notes=["é"],
                            shortlist=[],sources=[]),ensure_ascii=False).encode("utf-16")
        (self.source/BRIEF).write_bytes(raw)
        result=self.create(build_id="a"*40)
        self.assertEqual(result["application_commit_asserted"],"a"*40)
        self.assertTrue(result["latest_report_present"])
        self.assertEqual(result["format"],"nexus-local-database-backup-v2")
        row=next(r for r in result["files"] if r["name"]==BRIEF)
        self.assertEqual(row["sha256"],sha256(raw).hexdigest())
        self.assertEqual(verify_backup(self.backup),result)
        restore_backup(self.backup,self.dest,confirmed=True)
        self.assertEqual((self.dest/BRIEF).read_bytes(),raw)
        self.assertEqual((self.source/BRIEF).read_bytes(),raw)

    def test_v2_absent_report_and_bad_build_id(self):
        for value in ("",True,"A"*40,"a"*39):
            with self.assertRaises(ValueError):
                self.create(build_id=value)
        self.assertFalse(self.backup.exists())
        result=self.create(build_id="b"*40)
        self.assertFalse(result["latest_report_present"])
        self.assertEqual(verify_backup(self.backup),result)

    def test_v2_invalid_report_preserves_original(self):
        from nexus_exchange.cycle_history import BRIEF
        path=self.source/BRIEF
        path.write_bytes(b'{"invalid":true}')
        with self.assertRaises(ValueError):
            self.create(build_id="c"*40)
        self.assertFalse(self.backup.exists())
        self.assertEqual(path.read_bytes(),b'{"invalid":true}')

    def test_v2_report_tampering_rejected_before_restore(self):
        import json
        from nexus_exchange.cycle_history import BRIEF
        raw=json.dumps(dict(format="nexus-engagement-brief-v1",status="completed",
                            finished=self.now.isoformat(),jobs={},notes=[],
                            shortlist=[],sources=[])).encode()
        (self.source/BRIEF).write_bytes(raw)
        self.create(build_id="d"*40)
        (self.backup/BRIEF).write_bytes(raw+b" ")
        with self.assertRaises(ValueError):
            restore_backup(self.backup,self.dest,confirmed=True)
        self.assertFalse(self.dest.exists())

    def test_v1_report_exclusion_remains_explicit(self):
        from nexus_exchange.cycle_history import BRIEF
        (self.source/BRIEF).write_bytes(b"legacy excluded bytes")
        result=self.create()
        self.assertEqual(result["kind"],"LOCAL_DATABASES_ONLY")
        self.assertFalse((self.backup/BRIEF).exists())



    def test_v2_semantically_invalid_journal_rejected_without_source_change(self):
        import json
        import sqlite3
        from contextlib import closing
        path=self.source/"events.sqlite3"
        # Valid SQLite pages, but a terminal event without a predecessor.
        with closing(sqlite3.connect(path)) as db:
            db.execute("INSERT INTO events(payload) VALUES (?)", (json.dumps(
                dict(task_id="orphan",target="synthetic",state="succeeded",
                     timestamp=self.now.isoformat())),))
            db.commit()
        original=path.read_bytes()
        with self.assertRaisesRegex(ValueError,"invalid transition"):
            self.create(build_id="e"*40)
        self.assertFalse(self.backup.exists())
        self.assertEqual(path.read_bytes(),original)

    def test_v2_rehashed_invalid_journal_rejected_on_verify_and_restore(self):
        import json
        import sqlite3
        from contextlib import closing
        from hashlib import sha256
        from nexus_exchange.database_backup import _manifest, _json
        manifest=self.create(build_id="f"*40)
        path=self.backup/"events.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            db.execute("INSERT INTO events(payload) VALUES (?)", (json.dumps(
                dict(task_id="orphan",target="synthetic",state="succeeded",
                     timestamp=self.now.isoformat())),))
            db.commit()
        raw=path.read_bytes()
        files=[dict(row,bytes=len(raw),sha256=sha256(raw).hexdigest())
               if row["name"]=="events.sqlite3" else row for row in manifest["files"]]
        updated=_manifest(files,manifest["runtime_state"],"f"*40)
        (self.backup/MANIFEST).write_bytes((_json(updated)+"\n").encode("ascii"))
        with self.assertRaisesRegex(ValueError,"invalid transition"):
            verify_backup(self.backup)
        with self.assertRaisesRegex(ValueError,"invalid transition"):
            restore_backup(self.backup,self.dest,confirmed=True)
        self.assertFalse(self.dest.exists())
        self.assertEqual(path.read_bytes(),raw)

    def test_v2_abrupt_owner_exit_recovery_then_restore_stays_halted(self):
        import subprocess
        import sys
        from nexus_exchange.cycle_history import BRIEF
        from nexus_exchange.dashboard_events import project
        script=(
            "from nexus_exchange.runtime_guard import RuntimeGuard\n"
            "from nexus_exchange.cycle_history import BRIEF\n"
            "from datetime import datetime, timezone\n"
            "from pathlib import Path\n"
            "import json, os, sys\n"
            "n=datetime(2026,11,24,12,tzinfo=timezone.utc)\n"
            "g=RuntimeGuard(sys.argv[1],clock=lambda:n)\n"
            "g.resume()\n"
            "for state in ('queued','running'):\n"
            "    g.events.append(dict(task_id='a'*32,target='Autonomous Scout cycle',"
            "state=state,timestamp=n.isoformat()))\n"
            "raw=json.dumps(dict(format='nexus-engagement-brief-v1',status='completed',"
            "cycle_id='a'*32,finished=n.isoformat(),jobs={},notes=[],shortlist=[],sources=[])).encode()\n"
            "with (Path(sys.argv[1])/BRIEF).open('wb') as handle:\n"
            "    handle.write(raw); handle.flush(); os.fsync(handle.fileno())\n"
            "os._exit(17)\n"
        )
        result=subprocess.run([sys.executable,"-c",script,str(self.source)],
                              capture_output=True,timeout=30)
        self.assertEqual(result.returncode,17,result.stderr.decode(errors="replace"))
        original=(self.source/BRIEF).read_bytes()
        with self.assertRaises(ValueError):
            self.create(build_id="1"*40)
        self.assertFalse(self.backup.exists())
        self.now+=timedelta(seconds=1)
        with RuntimeGuard(self.source,clock=self.clock) as guard:
            self.assertTrue(guard.is_set())
            self.assertEqual(guard.recovered_count,1)
            view=project(guard.events.read())
            self.assertEqual(view["history"][-1].state,"interrupted")
            self.assertEqual(view["successful_tasks"],0)
        self.create(build_id="1"*40)
        restore_backup(self.backup,self.dest,confirmed=True)
        self.assertEqual((self.dest/BRIEF).read_bytes(),original)
        self.now+=timedelta(seconds=1)
        with RuntimeGuard(self.dest,clock=self.clock) as guard:
            self.assertTrue(guard.is_set())
            self.assertEqual(guard.recovered_count,0)
            view=project(guard.events.read())
            self.assertEqual(len(view["history"]),3)
            self.assertEqual(view["history"][-1].state,"interrupted")
            self.assertEqual(view["successful_tasks"],0)
            self.assertFalse(guard.status()["external_authority"])


    def test_v2_archive_validation_on_create_verify_and_restore(self):
        import sqlite3
        from contextlib import closing
        from hashlib import sha256
        from nexus_exchange.cycle_history import CycleHistory, encode
        from nexus_exchange.database_backup import _manifest, _json
        original = self.source / "events.sqlite3"
        brief = dict(format="nexus-engagement-brief-v1", status="Completed",
                     finished=self.now.isoformat(), jobs={}, notes=[], shortlist=[], sources=[])
        body = encode(brief)
        with closing(sqlite3.connect(original)) as db:
            CycleHistory(db)
            db.execute("INSERT INTO cycle_briefs VALUES (?,?,?,?)",
                       (sha256(body).hexdigest(), brief["finished"], brief["status"], body))
            db.execute("UPDATE cycle_briefs SET status='forged'")
            db.commit()
        damaged = original.read_bytes()
        with self.assertRaisesRegex(ValueError, "metadata mismatch"):
            self.create(build_id="2"*40)
        self.assertFalse(self.backup.exists())
        self.assertEqual(original.read_bytes(), damaged)
        with closing(sqlite3.connect(original)) as db:
            db.execute("UPDATE cycle_briefs SET status='Completed'")
            db.commit()
        manifest = self.create(build_id="2"*40)
        self.assertEqual(verify_backup(self.backup), manifest)
        restore_backup(self.backup, self.dest, confirmed=True)
        self.assertEqual((self.dest / "events.sqlite3").read_bytes(), original.read_bytes())
        damaged_backup = self.backup / "events.sqlite3"
        with closing(sqlite3.connect(damaged_backup)) as db:
            db.execute("UPDATE cycle_briefs SET status='forged'")
            db.commit()
        raw = damaged_backup.read_bytes()
        files = [dict(row, bytes=len(raw), sha256=sha256(raw).hexdigest())
                 if row["name"] == "events.sqlite3" else row for row in manifest["files"]]
        updated = _manifest(files, manifest["runtime_state"], "2"*40)
        (self.backup / MANIFEST).write_bytes((_json(updated)+"\n").encode("ascii"))
        with self.assertRaisesRegex(ValueError, "metadata mismatch"):
            verify_backup(self.backup)
        other = self.root / "rejected"
        with self.assertRaisesRegex(ValueError, "metadata mismatch"):
            restore_backup(self.backup, other, confirmed=True)
        self.assertFalse(other.exists())
        self.assertEqual(damaged_backup.read_bytes(), raw)


    def test_v2_advisory_ledger_semantics_and_preservation(self):
        import sqlite3
        from contextlib import closing
        from hashlib import sha256
        from nexus_exchange.advisory_attempts import AdvisoryAttemptStore
        from nexus_exchange.advisory_process import FIXTURE_MODEL_SHA256
        from nexus_exchange.database_backup import _manifest, _json
        from test_context_packet import snapshot, NOW

        name = "local-advisory.sqlite3"
        path = self.source / name
        original = snapshot()
        with AdvisoryAttemptStore(path) as store:
            store.reserve(original, FIXTURE_MODEL_SHA256, now=NOW,
                          approved=True, halted=False)
        valid = path.read_bytes()
        with closing(sqlite3.connect(path)) as db:
            db.execute("UPDATE advisory_attempts_v1 SET payload='{}'")
            db.commit()
        damaged = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "advisory ledger"):
            self.create(build_id="3"*40)
        self.assertFalse(self.backup.exists())
        self.assertEqual(path.read_bytes(), damaged)
        path.write_bytes(valid)
        manifest = self.create(build_id="3"*40)
        restore_backup(self.backup, self.dest, confirmed=True)
        self.assertEqual((self.dest / name).read_bytes(), valid)
        with AdvisoryAttemptStore(self.dest / name, existing_only=True) as store:
            self.assertEqual(store.status(original["plan_id"], halted=False)["state"], "RESERVED")
        target = self.backup / name
        with closing(sqlite3.connect(target)) as db:
            db.execute("UPDATE advisory_attempts_v1 SET payload='{}'")
            db.commit()
        raw = target.read_bytes()
        files = [dict(row, bytes=len(raw), sha256=sha256(raw).hexdigest())
                 if row["name"] == name else row for row in manifest["files"]]
        updated = _manifest(files, manifest["runtime_state"], "3"*40)
        (self.backup / MANIFEST).write_bytes((_json(updated)+"\n").encode("ascii"))
        with self.assertRaisesRegex(ValueError, "advisory ledger"):
            verify_backup(self.backup)
        rejected = self.root / "rejected"
        with self.assertRaisesRegex(ValueError, "advisory ledger"):
            restore_backup(self.backup, rejected, confirmed=True)
        self.assertFalse(rejected.exists())
        self.assertEqual(target.read_bytes(), raw)

    def test_v2_launch_marker_preserved_and_malformed_rejected(self):
        import sqlite3
        from contextlib import closing
        path = self.source / "events.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            db.execute("INSERT INTO advisory_launch_v1 VALUES (1,?)", ("a"*64,))
            db.commit()
        manifest = self.create(build_id="4"*40)
        self.assertEqual(verify_backup(self.backup), manifest)
        restore_backup(self.backup, self.dest, confirmed=True)
        self.assertEqual((self.dest / "events.sqlite3").read_bytes(), path.read_bytes())
        with closing(sqlite3.connect(path)) as db:
            db.execute("UPDATE advisory_launch_v1 SET reservation_id='broken'")
            db.commit()
        invalid = path.read_bytes()
        rejected = self.root / "bad-marker"
        with self.assertRaisesRegex(ValueError, "advisory launch"):
            create_backup(self.source, rejected, confirmed=True, build_id="4"*40)
        self.assertFalse(rejected.exists())
        self.assertEqual(path.read_bytes(), invalid)

    def test_v2_marker_trigger_rejected_on_create_verify_and_restore(self):
        import sqlite3
        from contextlib import closing
        from hashlib import sha256
        from nexus_exchange.database_backup import _manifest, _json
        name = "events.sqlite3"
        path = self.source / name
        trigger = ("CREATE TRIGGER broken AFTER INSERT ON advisory_launch_v1 "
                   "BEGIN DELETE FROM advisory_launch_v1; END")
        with closing(sqlite3.connect(path)) as db:
            db.execute(trigger)
            db.commit()
        damaged = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "advisory launch trigger"):
            self.create(build_id="5"*40)
        self.assertFalse(self.backup.exists())
        self.assertEqual(path.read_bytes(), damaged)
        with closing(sqlite3.connect(path)) as db:
            db.execute("DROP TRIGGER broken")
            db.commit()
        manifest = self.create(build_id="5"*40)
        target = self.backup / name
        with closing(sqlite3.connect(target)) as db:
            db.execute(trigger)
            db.commit()
        raw = target.read_bytes()
        files = [dict(row, bytes=len(raw), sha256=sha256(raw).hexdigest())
                 if row["name"] == name else row for row in manifest["files"]]
        updated = _manifest(files, manifest["runtime_state"], "5"*40)
        (self.backup / MANIFEST).write_bytes((_json(updated)+"\n").encode("ascii"))
        with self.assertRaisesRegex(ValueError, "advisory launch trigger"):
            verify_backup(self.backup)
        with self.assertRaisesRegex(ValueError, "advisory launch trigger"):
            restore_backup(self.backup, self.dest, confirmed=True)
        self.assertFalse(self.dest.exists())
        self.assertEqual(target.read_bytes(), raw)

    def test_v2_archive_semantic_validation_and_recovery(self):
        import sqlite3
        from contextlib import closing
        from nexus_exchange.opportunity_archive import OpportunityArchive
        from test_opportunity_archive import observation
        path=self.source/"archive.sqlite3"
        with OpportunityArchive(path) as archive:
            archive.record([observation()])
        valid=path.read_bytes()
        with closing(sqlite3.connect(path)) as db:
            db.execute("UPDATE observations_v1 SET payload='{}'")
            db.commit()
        damaged=path.read_bytes()
        with self.assertRaisesRegex(ValueError,"invalid stored observation"):
            self.create(build_id="a"*40)
        self.assertFalse(self.backup.exists())
        self.assertEqual(path.read_bytes(),damaged)
        path.write_bytes(valid)
        manifest=self.create(build_id="a"*40)
        self.assertEqual(verify_backup(self.backup),manifest)
        restore_backup(self.backup,self.dest,confirmed=True)
        self.assertEqual((self.dest/"archive.sqlite3").read_bytes(),valid)

    def test_v2_rehashed_archive_corruption_still_rejects_restore(self):
        import sqlite3
        from contextlib import closing
        from hashlib import sha256
        from nexus_exchange.database_backup import _manifest, _json
        from nexus_exchange.opportunity_archive import OpportunityArchive
        from test_opportunity_archive import observation
        path=self.source/"archive.sqlite3"
        with OpportunityArchive(path) as archive:
            archive.record([observation()])
        manifest=self.create(build_id="a"*40)
        target=self.backup/"archive.sqlite3"
        with closing(sqlite3.connect(target)) as db:
            db.execute("UPDATE observations_v1 SET payload='{}'")
            db.commit()
        damaged=target.read_bytes()
        entries=[dict(row,bytes=len(damaged),sha256=sha256(damaged).hexdigest())
                 if row["name"]=="archive.sqlite3" else row for row in manifest["files"]]
        rehashed=_manifest(entries,manifest["runtime_state"],"a"*40)
        (self.backup/MANIFEST).write_bytes((_json(rehashed)+"\n").encode("ascii"))
        with self.assertRaisesRegex(ValueError,"invalid stored observation"):
            verify_backup(self.backup)
        with self.assertRaisesRegex(ValueError,"invalid stored observation"):
            restore_backup(self.backup,self.dest,confirmed=True)
        self.assertFalse(self.dest.exists())
        self.assertEqual(target.read_bytes(),damaged)


    def test_v2_lineage_preservation_and_rehashed_corruption(self):
        import sqlite3
        from contextlib import closing
        from hashlib import sha256
        from nexus_exchange.database_backup import _manifest, _json
        from nexus_exchange.opportunity_archive import OpportunityArchive
        from test_opportunity_archive import observation
        path = self.source / "archive.sqlite3"
        with OpportunityArchive(path) as archive:
            archive.record_for_process("test", "ocds-test-1", {"r1": observation()})
        valid = path.read_bytes()
        with closing(sqlite3.connect(path)) as db:
            db.execute("UPDATE process_lineage_v1 SET release_id='other'")
            db.commit()
        invalid = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "archive lineage"):
            self.create(build_id="b"*40)
        self.assertFalse(self.backup.exists())
        self.assertEqual(path.read_bytes(), invalid)
        path.write_bytes(valid)
        manifest = self.create(build_id="b"*40)
        self.assertEqual(verify_backup(self.backup), manifest)
        restore_backup(self.backup, self.dest, confirmed=True)
        self.assertEqual((self.dest / "archive.sqlite3").read_bytes(), valid)
        target = self.backup / "archive.sqlite3"
        with closing(sqlite3.connect(target)) as db:
            db.execute("UPDATE process_lineage_v1 SET release_id='other'")
            db.commit()
        damaged = target.read_bytes()
        entries = [dict(row, bytes=len(damaged), sha256=sha256(damaged).hexdigest())
                   if row["name"] == "archive.sqlite3" else row for row in manifest["files"]]
        rehashed = _manifest(entries, manifest["runtime_state"], "b"*40)
        (self.backup / MANIFEST).write_bytes((_json(rehashed)+"\n").encode("ascii"))
        with self.assertRaisesRegex(ValueError, "archive lineage"):
            verify_backup(self.backup)
        rejected = self.root / "rejected-lineage"
        with self.assertRaisesRegex(ValueError, "archive lineage"):
            restore_backup(self.backup, rejected, confirmed=True)
        self.assertFalse(rejected.exists())
        self.assertEqual(target.read_bytes(), damaged)


    def test_expected_manifest_pin_roundtrip(self):
        for build_id in (None,"a"*40):
            backup=self.root/("pin-backup-v1" if build_id is None else "pin-backup-v2")
            dest=self.root/("pin-restored-v1" if build_id is None else "pin-restored-v2")
            manifest=create_backup(self.source,backup,confirmed=True,build_id=build_id)
            pin=manifest["manifest_sha256"]
            before={row["name"]:(backup/row["name"]).read_bytes() for row in manifest["files"]}
            self.assertEqual(verify_backup(backup,expected_manifest_sha256=pin),manifest)
            result=restore_backup(backup,dest,confirmed=True,expected_manifest_sha256=pin)
            self.assertEqual(result["backup_manifest_sha256"],pin)
            self.assertFalse(result["automatic_resume"])
            self.assertFalse(result["external_authority"])
            for name,data in before.items():
                self.assertEqual((dest/name).read_bytes(),data)
                self.assertEqual((backup/name).read_bytes(),data)

    def test_expected_manifest_pin_rejects_different_valid_backup_before_lookup(self):
        selected=self.create(build_id="a"*40)
        alternate=self.root/"other-valid-backup"
        other=create_backup(self.source,alternate,confirmed=True,build_id="b"*40)
        self.assertNotEqual(other["manifest_sha256"],selected["manifest_sha256"])
        self.assertEqual(verify_backup(alternate),other)
        before={p.name:p.read_bytes() for p in alternate.iterdir()}
        with patch("nexus_exchange.database_backup._scan") as scan:
            with self.assertRaisesRegex(ValueError,"expected backup manifest SHA-256 mismatch"):
                verify_backup(alternate,expected_manifest_sha256=selected["manifest_sha256"])
            with self.assertRaisesRegex(ValueError,"expected backup manifest SHA-256 mismatch"):
                restore_backup(alternate,self.dest,confirmed=True,
                               expected_manifest_sha256=selected["manifest_sha256"])
            scan.assert_not_called()
        self.assertFalse(self.dest.exists())
        self.assertEqual({p.name:p.read_bytes() for p in alternate.iterdir()},before)

    def test_expected_manifest_pin_invalid_before_path_access(self):
        with patch("nexus_exchange.database_backup._directory") as directory:
            for value in (True,1,[],b"a"*64,"A"*64,"a"*63,"a"*64+"\n",""):
                with self.subTest(value=value),self.assertRaisesRegex(ValueError,"invalid expected backup manifest"):
                    verify_backup(self.backup,expected_manifest_sha256=value)
                with self.subTest(value=value),self.assertRaisesRegex(ValueError,"invalid expected backup manifest"):
                    restore_backup(self.backup,self.dest,confirmed=True,expected_manifest_sha256=value)
            directory.assert_not_called()
        self.assertFalse(self.dest.exists())

    def test_expected_manifest_pin_never_skips_confirmation_or_integrity(self):
        manifest=self.create()
        pin=manifest["manifest_sha256"]
        with self.assertRaises(PermissionError):
            restore_backup(self.backup,self.dest,confirmed=False,expected_manifest_sha256=pin)
        file=self.backup/"owner-profile.sqlite3"
        damaged=file.read_bytes()+b"owned synthetic corruption"
        file.write_bytes(damaged)
        with self.assertRaisesRegex(ValueError,"backup file digest mismatch"):
            verify_backup(self.backup,expected_manifest_sha256=pin)
        with self.assertRaisesRegex(ValueError,"backup file digest mismatch"):
            restore_backup(self.backup,self.dest,confirmed=True,expected_manifest_sha256=pin)
        self.assertEqual(file.read_bytes(),damaged)
        self.assertFalse(self.dest.exists())

    def test_expected_manifest_pin_cli(self):
        import io
        import json
        import sys
        from contextlib import redirect_stdout
        from nexus_exchange.database_backup import main
        manifest=self.create()
        pin=manifest["manifest_sha256"]
        with patch.object(sys,"argv",["backup","verify",str(self.backup),
                         "--expected-manifest-sha256",pin]),redirect_stdout(io.StringIO()) as output:
            main()
            self.assertEqual(json.loads(output.getvalue()),manifest)
        with patch.object(sys,"argv",["backup","restore",str(self.backup),str(self.dest),
                         "--confirm-offline","--expected-manifest-sha256","0"*64]):
            with self.assertRaisesRegex(ValueError,"expected backup manifest SHA-256 mismatch"):
                main()
        self.assertFalse(self.dest.exists())
        with patch.object(sys,"argv",["backup","restore",str(self.backup),str(self.dest),
                         "--confirm-offline","--expected-manifest-sha256",pin]),redirect_stdout(io.StringIO()) as output:
            main()
            self.assertEqual(json.loads(output.getvalue())["backup_manifest_sha256"],pin)
        self.assertTrue(self.dest.is_dir())


    def test_verify_restored_exact_state_before_first_launch(self):
        for build_id in (None,"a"*40):
            with self.subTest(build_id=build_id):
                backup=self.root/("check-backup-"+str(build_id))
                restored=self.root/("check-restored-"+str(build_id))
                manifest=create_backup(self.source,backup,confirmed=True,build_id=build_id)
                pin=manifest["manifest_sha256"]
                restore_backup(backup,restored,confirmed=True,expected_manifest_sha256=pin)
                before={p.name:p.read_bytes() for p in restored.iterdir()}
                result=verify_restored_state(backup,restored,confirmed=True,
                                             expected_manifest_sha256=pin)
                self.assertTrue(result["exact_restored_state_verified"])
                self.assertEqual(result["backup_manifest_sha256"],pin)
                self.assertEqual(result["verified_restored_files"],len(manifest["files"]))
                self.assertEqual(result["runtime_state"],manifest["runtime_state"])
                for flag in ("automatic_resume","external_authority","independently_verified",
                             "production_ready","publisher_authenticated"):
                    self.assertIs(result[flag],False)
                self.assertEqual({p.name:p.read_bytes() for p in restored.iterdir()},before)

    def test_verify_restored_requires_independent_pin_and_offline_confirmation(self):
        with patch("nexus_exchange.database_backup._directory") as directory:
            with self.assertRaises(PermissionError):
                verify_restored_state(self.backup,self.dest,confirmed=False)
            for pin in (None,True,"","A"*64):
                with self.subTest(pin=pin),self.assertRaises(ValueError):
                    verify_restored_state(self.backup,self.dest,confirmed=True,
                                          expected_manifest_sha256=pin)
            directory.assert_not_called()
        self.assertFalse(self.dest.exists())
        manifest=self.create()
        pin=manifest["manifest_sha256"]
        restore_backup(self.backup,self.dest,confirmed=True,expected_manifest_sha256=pin)
        with self.assertRaisesRegex(ValueError,"distinct"):
            verify_restored_state(self.backup,self.backup,confirmed=True,
                                  expected_manifest_sha256=pin)
        with self.assertRaisesRegex(ValueError,"expected backup manifest SHA-256 mismatch"):
            verify_restored_state(self.backup,self.dest,confirmed=True,
                                  expected_manifest_sha256="0"*64)

    def test_verify_restored_rejects_extra_missing_and_changed_files_without_cleanup(self):
        pin=self.create()["manifest_sha256"]
        restore_backup(self.backup,self.dest,confirmed=True,expected_manifest_sha256=pin)
        extra=self.dest/"runtime.lock"
        extra.write_bytes(b"owned fixture")
        with self.assertRaisesRegex(ValueError,"inventory"):
            verify_restored_state(self.backup,self.dest,confirmed=True,expected_manifest_sha256=pin)
        self.assertEqual(extra.read_bytes(),b"owned fixture")
        extra.unlink()
        target=self.dest/"owner-profile.sqlite3"
        original=target.read_bytes()
        target.unlink()
        with self.assertRaisesRegex(ValueError,"inventory"):
            verify_restored_state(self.backup,self.dest,confirmed=True,expected_manifest_sha256=pin)
        changed=original+b"owned fixture"
        target.write_bytes(changed)
        with self.assertRaisesRegex(ValueError,"digest"):
            verify_restored_state(self.backup,self.dest,confirmed=True,expected_manifest_sha256=pin)
        self.assertEqual(target.read_bytes(),changed)

    def test_verify_restored_rechecks_destination_after_final_source_check(self):
        pin=self.create()["manifest_sha256"]
        restore_backup(self.backup,self.dest,confirmed=True,expected_manifest_sha256=pin)
        target=self.dest/"events.sqlite3"
        changed=target.read_bytes()+b"owned fixture"
        calls=[]
        def verify_then_change(*args,**kwargs):
            result=verify_backup(*args,**kwargs)
            calls.append(kwargs.get("expected_manifest_sha256"))
            if len(calls)==2:
                target.write_bytes(changed)
            return result
        with patch("nexus_exchange.database_backup.verify_backup",side_effect=verify_then_change):
            with self.assertRaisesRegex(ValueError,"digest"):
                verify_restored_state(self.backup,self.dest,confirmed=True,expected_manifest_sha256=pin)
        self.assertEqual(calls,[pin,pin])
        self.assertEqual(target.read_bytes(),changed)

    def test_verify_restored_cli(self):
        import io,json,sys
        from contextlib import redirect_stdout
        from nexus_exchange.database_backup import main
        pin=self.create()["manifest_sha256"]
        restore_backup(self.backup,self.dest,confirmed=True,expected_manifest_sha256=pin)
        with patch.object(sys,"argv",["backup","verify-restored",str(self.backup),str(self.dest),
                         "--confirm-offline","--expected-manifest-sha256",pin]),redirect_stdout(io.StringIO()) as output:
            main()
            self.assertTrue(json.loads(output.getvalue())["exact_restored_state_verified"])



    def test_synthetic_recovery_self_test(self):
        from nexus_exchange.database_backup import run_recovery_self_test
        before={p.name:p.read_bytes() for p in self.source.iterdir() if p.is_file()}
        result=run_recovery_self_test()
        self.assertEqual(result,dict(restored_files=1,journal_events=8,
            recovered_tasks=2,repeat_recovery_verified=True,
            halted_first_launch=True,external_authority=False))
        self.assertEqual({p.name:p.read_bytes() for p in self.source.iterdir() if p.is_file()},before)

    def test_synthetic_recovery_self_test_denies_unverified_launch(self):
        from nexus_exchange.database_backup import run_recovery_self_test
        with patch("nexus_exchange.database_backup.RuntimeGuard",wraps=RuntimeGuard) as guard:
            with patch("nexus_exchange.database_backup.verify_restored_state",
                       return_value={"exact_restored_state_verified":False}):
                with self.assertRaisesRegex(ValueError,"restored state not verified"):
                    run_recovery_self_test()
            self.assertEqual(guard.call_count,1)
            self.assertFalse(guard.call_args.args[0].exists())


    def test_recovery_self_test_detects_unreconciled_tasks(self):
        from nexus_exchange.database_backup import run_recovery_self_test
        from nexus_exchange.event_store import EventStore
        with patch("nexus_exchange.database_backup.RuntimeGuard",wraps=RuntimeGuard) as guard:
            with patch.object(EventStore,"recover_interrupted",return_value=0):
                with self.assertRaisesRegex(PermissionError,"active worker must drain before local maintenance"):
                    run_recovery_self_test()
            self.assertEqual(guard.call_count,2)

    def test_recovery_self_test_detects_wrong_first_recovery_count(self):
        from nexus_exchange.database_backup import run_recovery_self_test
        from nexus_exchange.event_store import EventStore
        original=EventStore.recover_interrupted
        counts=[]
        def recover(store,*,now):
            count=original(store,now=now)
            counts.append(count)
            return 0 if len(counts)==2 else count
        with patch("nexus_exchange.database_backup.RuntimeGuard",wraps=RuntimeGuard) as guard:
            with patch.object(EventStore,"recover_interrupted",recover):
                with self.assertRaisesRegex(ValueError,"interruption reconciliation"):
                    run_recovery_self_test()
            self.assertEqual(guard.call_count,2)
        self.assertEqual(counts,[0,2])

    def test_recovery_self_test_detects_repeat_recovery(self):
        from nexus_exchange.database_backup import run_recovery_self_test
        from nexus_exchange.event_store import EventStore
        original=EventStore.recover_interrupted
        counts=[]
        def recover(store,*,now):
            count=original(store,now=now)
            counts.append(count)
            return count if len(counts)!=3 else 1
        with patch.object(EventStore,"recover_interrupted",recover):
            with self.assertRaisesRegex(ValueError,"repeat launch"):
                run_recovery_self_test()
        self.assertEqual(counts,[0,2,0])


if __name__=="__main__":
    unittest.main()
