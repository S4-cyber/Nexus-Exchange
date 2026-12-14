import hashlib, json, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock
from nexus_exchange.operator_preflight import inspect_operator

def pin(raw): return hashlib.sha256(raw).hexdigest()
def enc(data): return json.dumps(data).encode()

class GateTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name); self.model=b'model'; self.runtime=b'runtime'
        self.scope=dict(runtime_sha256=pin(self.runtime),model_manifest_sha256=pin(self.model),revision='a'*40,platform='windows-x64')
        self.build='10.0.26100.1234'; self.name='kernel32.dll'
        observer=patch('nexus_exchange.windows_build._observe',return_value=self.build); observer.start(); self.addCleanup(observer.stop)
        self.dll=b'synthetic dependency bytes'; (self.root/self.name).write_bytes(self.dll)
        self.record=enc(dict(schema=1,**self.scope,name=self.name,windows_build=self.build,resolved_name=self.name,resolved_sha256=pin(self.dll)))
        self.policy=enc(dict(schema=1,**self.scope,imports=[dict(binary='llama-cli.exe',dlls=[self.name])],external=[dict(name=self.name,evidence_sha256=pin(self.record))]))
        self.req=enc(dict(manifest_sha256=pin(self.model),runtime_sha256=pin(self.runtime),compute='cpu',cpu_threads=2,ram_mib=4096,disk_mib=1024,vram_mib=0))
        for name,result in [('inspect_pack',SimpleNamespace(manifest_sha256=pin(self.model),capability='reasoning',backend='llama_cpp',file_count=1)),('inspect_runtime',SimpleNamespace(**self.scope,static_imports=(('llama-cli.exe',(self.name,)),),unbundled_imports=(self.name,))),('review_dependencies',SimpleNamespace(policy_sha256=pin(self.policy),runtime_sha256=pin(self.runtime),model_manifest_sha256=pin(self.model),external_count=1)),('assess_capacity',SimpleNamespace(manifest_sha256=pin(self.model),runtime_sha256=pin(self.runtime),state='FIT_ESTIMATE'))]:
            p=patch('nexus_exchange.operator_preflight.'+name,return_value=result); setattr(self,name,p.start()); self.addCleanup(p.stop)
        self.report=Mock(return_value=b'host')
    def run_gate(self,**changes):
        args=dict(model_directory=self.root,runtime_directory=self.root,model_manifest=self.model,model_pin=pin(self.model),runtime_manifest=self.runtime,runtime_pin=pin(self.runtime),dependency_policy=self.policy,dependency_pin=pin(self.policy),requirements_raw=self.req,requirements_pin=pin(self.req),host_report=self.report,model_budget=4096,runtime_budget=4096,dependency_directory=self.root,dependency_budget=4096,timeout_seconds=30,approved=True,halt_check=lambda:False,windows_build=self.build,evidence_records={self.name:self.record})
        args.update(changes); return inspect_operator(**args)
    def test_match(self):
        r=self.run_gate(); self.assertEqual(r.dependency_evidence.record_count,1); self.assertFalse(r.launch_ready); self.assertFalse(r.dependency_evidence.evidence_authenticated); self.report.assert_called_once()
    def test_missing(self):
        with self.assertRaises(ValueError): self.run_gate(evidence_records={})
        self.report.assert_not_called()
    def test_changed(self):
        with self.assertRaises(ValueError): self.run_gate(evidence_records={self.name:self.record+b' '})
        self.report.assert_not_called()
    def test_build(self):
        with self.assertRaises(ValueError): self.run_gate(windows_build='10.0.26000.1')
        self.report.assert_not_called()
    def test_count(self):
        self.review_dependencies.return_value.external_count=0
        with self.assertRaises(ValueError): self.run_gate()
        self.report.assert_not_called()

    def test_wrong_binary(self):
        (self.root/self.name).write_bytes(b'altered bytes')
        with self.assertRaises(ValueError): self.run_gate()
        self.report.assert_not_called()
    def test_missing_binary(self):
        (self.root/self.name).unlink()
        with self.assertRaises(FileNotFoundError): self.run_gate()
        self.report.assert_not_called()
    def test_dependency_byte_budget(self):
        with self.assertRaises(ValueError): self.run_gate(dependency_budget=1)
        self.report.assert_not_called()
    def test_invalid_budget_and_relative_root(self):
        for changes in (dict(dependency_budget=True),dict(dependency_directory=Path('relative'))):
            with self.subTest(changes=changes), self.assertRaises(ValueError): self.run_gate(**changes)
        self.inspect_pack.assert_not_called()
        self.report.assert_not_called()
    def test_mismatched_import_names(self):
        self.inspect_runtime.return_value.unbundled_imports=('other.dll',)
        with self.assertRaises(ValueError): self.run_gate()
        self.report.assert_not_called()
