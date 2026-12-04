import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange.hardware_capacity import (
    assess_capacity, choose_capacity, collect_host_report, parse_host_report,
    parse_nvidia_csv,
)
from nexus_exchange.model_pack import PackInspection

NOW = datetime(2026, 12, 3, 20, 30, tzinfo=timezone.utc)
MANIFEST = 'a' * 64
RUNTIME = 'b' * 64
PACK = PackInspection(MANIFEST, 'reasoning', 'llama_cpp', 'c' * 40, 1, 8 * 1024**3)


def report(**changes):
    value = dict(schema=1, captured_at=NOW.isoformat(), logical_cpus=16,
                 ram_total_mib=65536, ram_free_mib=32768, disk_free_mib=200000,
                 accelerators=[dict(slot=0, backend='cuda', total_mib=24576, free_mib=22528)])
    value.update(changes)
    return json.dumps(value).encode('utf-8')


def requirements(**changes):
    value = dict(manifest_sha256=MANIFEST, runtime_sha256=RUNTIME, compute='cuda',
                 cpu_threads=8, ram_mib=16384, vram_mib=20480, disk_mib=16384)
    value.update(changes)
    return value


class CapacityTests(unittest.TestCase):
    def assess(self, raw=None, req=None, **changes):
        args = dict(now=NOW, approved=True, halt_check=lambda: False)
        args.update(changes)
        return assess_capacity(report() if raw is None else raw, PACK,
                               requirements() if req is None else req, **args)

    def test_fit_never_authorizes_execution(self):
        fit = self.assess()
        self.assertEqual((fit.state, fit.gpu_slot, fit.reasons), ('FIT_ESTIMATE', 0, ()))
        self.assertEqual(fit.manifest_sha256, MANIFEST)
        self.assertEqual(fit.runtime_sha256, RUNTIME)
        self.assertFalse(fit.execution_authority)
        self.assertFalse(fit.external_authority)
        self.assertFalse(fit.hardware_verified)

    def test_reserves_and_free_not_total(self):
        raw = report(ram_free_mib=17000, disk_free_mib=17000,
                     accelerators=[dict(slot=0, backend='cuda', total_mib=24576, free_mib=20480)])
        fit = self.assess(raw)
        self.assertEqual(fit.state, 'INSUFFICIENT')
        self.assertEqual(set(fit.reasons), {'RAM_INSUFFICIENT', 'DISK_INSUFFICIENT', 'GPU_INSUFFICIENT'})
        self.assertIsNone(fit.gpu_slot)

    def test_unknown_is_not_fit_and_cpu_does_not_require_gpu(self):
        fit = self.assess(report(accelerators=None))
        self.assertEqual((fit.state, fit.reasons), ('UNKNOWN', ('GPU_UNKNOWN',)))
        fit = self.assess(report(accelerators=None), requirements(compute='cpu', vram_mib=0))
        self.assertEqual((fit.state, fit.gpu_slot), ('FIT_ESTIMATE', None))
        fit = self.assess(report(ram_total_mib=None, ram_free_mib=None))
        self.assertEqual((fit.state, fit.reasons), ('UNKNOWN', ('RAM_UNKNOWN',)))

    def test_no_gpu_pooling_and_backend_match(self):
        cards = [dict(slot=i, backend='cuda', total_mib=12288, free_mib=12000) for i in range(2)]
        cards.append(dict(slot=2, backend='rocm', total_mib=32768, free_mib=32000))
        fit = self.assess(report(accelerators=cards))
        self.assertEqual((fit.state, fit.reasons), ('INSUFFICIENT', ('GPU_INSUFFICIENT',)))
        self.assertIsNone(fit.gpu_slot)

    def test_choose_one_gpu_deterministically(self):
        cards = [dict(slot=i, backend='cuda', total_mib=24576, free_mib=22528) for i in (2, 0, 1)]
        cards[0]['free_mib'] = 23000
        self.assertEqual(self.assess(report(accelerators=cards)).gpu_slot, 2)
        cards[0]['free_mib'] = 22528
        self.assertEqual(self.assess(report(accelerators=cards)).gpu_slot, 0)

    def test_stale_future_malformed_and_bool_reports_rejected(self):
        for raw in (report(captured_at=(NOW-timedelta(seconds=121)).isoformat()),
                    report(captured_at=(NOW+timedelta(seconds=1)).isoformat()),
                    report(logical_cpus=True), report(ram_free_mib=65537),
                    report(accelerators=[dict(slot=0, backend='cuda', total_mib=1, free_mib=2)]),
                    report(extra='not admitted'), b'{"schema":1,"schema":1}', b'x'*16385):
            with self.subTest(raw=raw[:80]), self.assertRaises(ValueError):
                self.assess(raw)

    def test_requirement_pins_and_shape(self):
        for req in (requirements(manifest_sha256='d'*64), requirements(runtime_sha256='latest'),
                    requirements(cpu_threads=True), requirements(compute='cpu'),
                    requirements(vram_mib=0), requirements(command='not admitted')):
            with self.subTest(req=req), self.assertRaises(ValueError):
                self.assess(req=req)

    def test_confirm_and_halt_precede_parse(self):
        for answer in (None, False, 1):
            with self.assertRaises(PermissionError):
                self.assess(b'bad', approved=answer)
        with self.assertRaises(PermissionError):
            self.assess(halt_check=lambda: True)
        with self.assertRaises(PermissionError):
            self.assess(halt_check=lambda: None)

    def test_preference_order_with_smaller_fallback(self):
        high = requirements(vram_mib=32768)
        cpu = requirements(compute='cpu', vram_mib=0)
        selection = choose_capacity(report(), [(PACK, high), (PACK, cpu)],
                                    now=NOW, approved=True, halt_check=lambda:False)
        self.assertEqual(selection.selected_index, 1)
        self.assertEqual(tuple(r.state for r in selection.assessments), ('INSUFFICIENT', 'FIT_ESTIMATE'))
        self.assertFalse(selection.execution_authority)
        selection = choose_capacity(report(accelerators=None), [(PACK, high)],
                                    now=NOW, approved=True, halt_check=lambda:False)
        self.assertIsNone(selection.selected_index)

    def test_nvidia_csv_is_bounded_and_does_not_invoke_driver(self):
        cards = parse_nvidia_csv(b'0, 24576, 22528\r\n1, 12288, 10240\r\n')
        self.assertEqual(cards, [dict(slot=0, backend='cuda', total_mib=24576, free_mib=22528),
                                 dict(slot=1, backend='cuda', total_mib=12288, free_mib=10240)])
        for raw in (b'0, 24576, [N/A]', b'0, 0, 0', b'0, 5, 6', b'0, 5, 4\n0, 5, 4',
                    b'0, 5, 4, GPU name', b'x'*4097):
            with self.subTest(raw=raw[:30]), self.assertRaises(ValueError):
                parse_nvidia_csv(raw)

    def test_probe_real_cpu_disk_and_unknown_gpu(self):
        with TemporaryDirectory() as directory:
            raw = collect_host_report(Path(directory), now=NOW, approved=True,
                                      halt_check=lambda:False)
            host = parse_host_report(raw, now=NOW)
            self.assertGreater(host.disk_free_mib, 0)
            self.assertTrue(host.logical_cpus is None or host.logical_cpus >= 1)
            self.assertIsNone(host.accelerators)
            self.assertNotIn(directory.encode(), raw)
            self.assertNotIn(b'hostname', raw)

    def test_probe_unknown_memory_remains_unknown_and_decline_no_io(self):
        with TemporaryDirectory() as directory:
            with patch('nexus_exchange.hardware_capacity._memory_mib', return_value=(None, None)):
                host = parse_host_report(collect_host_report(Path(directory), now=NOW,
                    approved=True, halt_check=lambda:False), now=NOW)
            self.assertIsNone(host.ram_total_mib)
            self.assertIsNone(host.ram_free_mib)
            with patch('nexus_exchange.hardware_capacity.shutil.disk_usage') as probe:
                with self.assertRaises(PermissionError):
                    collect_host_report(Path(directory), now=NOW, approved=False, halt_check=lambda:False)
                probe.assert_not_called()


@unittest.skipUnless(os.name == 'nt', 'Windows PowerShell collector required')
class WindowsCapacityCollectorTests(unittest.TestCase):
    def test_owner_helper_real_host_and_fixture_gpu(self):
        shell = shutil.which('pwsh') or shutil.which('powershell.exe')
        if shell is None:
            self.skipTest('PowerShell unavailable')
        script = Path(__file__).resolve().parents[1] / 'tools' / 'Measure-NexusHardware.ps1'
        with TemporaryDirectory() as directory:
            result = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-File',
                str(script), '-ModelDirectory', directory, '-NvidiaCsv', '0, 24576, 22528'],
                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, 'read-only hardware collector failed')
        host = parse_host_report(result.stdout.strip(), now=datetime.now(timezone.utc))
        self.assertGreater(host.logical_cpus, 0)
        self.assertGreater(host.disk_free_mib, 0)
        self.assertEqual(len(host.accelerators), 1)
        self.assertEqual(host.accelerators[0].free_mib, 22528)


if __name__ == '__main__':
    unittest.main()
