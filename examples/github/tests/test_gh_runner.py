import importlib.util, os, pathlib, stat, sys, tempfile, types, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
# stub runner_core before import
core = types.ModuleType("runner_core"); core.REPO_ROOT = ROOT
sys.modules["runner_core"] = core
sys.path.insert(0, str(ROOT))

FAKE = """#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
state = os.environ["FAKE_GH_STATE"]
with open(os.environ["FAKE_GH_LOG"], "a") as f: f.write(" ".join(args)+"\\n")
if args[:2] == ["repo", "view"]:
    if os.path.exists(state):
        print('{"nameWithOwner":"partikularwaters/x","url":"https://github.com/partikularwaters/x","visibility":"PUBLIC"}')
    else:
        print("GraphQL: Could not resolve to a Repository", file=sys.stderr); sys.exit(1)
elif args[:2] == ["repo", "create"]:
    open(state, "w").write("1"); print("https://github.com/"+args[2])
"""

class T(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        fake = pathlib.Path(self.dir)/"gh"; fake.write_text(FAKE); fake.chmod(0o755)
        os.environ["GH_RUNNER_GH"] = str(fake)
        os.environ["FAKE_GH_STATE"] = str(pathlib.Path(self.dir)/"state")
        os.environ["FAKE_GH_LOG"] = str(pathlib.Path(self.dir)/"log")
        spec = importlib.util.spec_from_file_location("ghr", ROOT/"gh-runner.py")
        self.m = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.m)
    def log(self):
        p = pathlib.Path(os.environ["FAKE_GH_LOG"])
        return p.read_text() if p.exists() else ""
    def test_create_ok_empty_public(self):
        ok, code, out = self.m.repo_create({"name":"agent-chartroom","visibility":"public","confirm":"repo-create agent-chartroom"})
        self.assertTrue(ok, out); self.assertIn("repo create partikularwaters/agent-chartroom --public", self.log())
        self.assertNotIn("--clone", self.log()); self.assertNotIn("--add-readme", self.log())
    def test_refuses_existing(self):
        pathlib.Path(os.environ["FAKE_GH_STATE"]).write_text("1")
        ok, code, out = self.m.repo_create({"name":"x","visibility":"private","confirm":"repo-create x"})
        self.assertFalse(ok); self.assertNotIn("repo create", self.log())
    def test_confirm_mismatch_no_gh(self):
        ok, *_ = self.m.repo_create({"name":"x","visibility":"public","confirm":"yes"})
        self.assertFalse(ok); self.assertEqual(self.log(), "")
    def test_bad_name_and_visibility(self):
        for args in [{"name":"../x","visibility":"public","confirm":"repo-create ../x"},
                     {"name":"x","visibility":"internal","confirm":"repo-create x"},
                     {"name":"x","visibility":"public","confirm":"repo-create x","owner":"evil"}]:
            ok, *_ = self.m.repo_create(args); self.assertFalse(ok, args)
        self.assertEqual(self.log(), "")
    def test_description_argv(self):
        ok, code, out = self.m.repo_create({"name":"x","visibility":"private","description":"hi there","confirm":"repo-create x"})
        self.assertTrue(ok, out); self.assertIn("--description hi there", self.log())
    def test_repo_view_missing(self):
        ok, code, out = self.m.repo_view({"name":"agent-chartroom"})
        self.assertFalse(ok); self.assertIn("exit=1", out)

if __name__ == "__main__": unittest.main()

FAKE_GIT = """#!/usr/bin/env python3
import os, pathlib, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GIT_LOG"], "a") as f: f.write(" ".join(args)+"\\n")
staged = pathlib.Path(os.environ["FAKE_GIT_STAGED"])
if args[:1] == ["init"]:
    pathlib.Path(".git").mkdir(exist_ok=True); print("init")
elif args[:2] == ["remote", "get-url"]:
    print("https://github.com/partikularwaters/agent-chartroom.git")
elif args[:1] == ["add"]:
    files = [a for a in args[1:] if a not in ("-A", "--")]
    staged.write_text("\\n".join(files) if files else "README.md")
elif args[:2] == ["diff", "--cached"]:
    print(staged.read_text() if staged.exists() else "")
elif args[:2] == ["rev-parse", "--verify"]:
    sys.exit(1)
elif args[:1] == ["rev-parse"]:
    print("abc123")
elif args[:1] == ["status"]:
    pass
elif args[:1] in (["commit"], ["push"], ["remote"]):
    print("ok")
"""

class Establish(unittest.TestCase):
    def setUp(self):
        T.setUp(self)
        pathlib.Path(os.environ["FAKE_GH_STATE"]).write_text("1")
        self.repos = pathlib.Path(self.dir) / "repos"
        self.local = self.repos / "agent-chartroom"
        self.local.mkdir(parents=True)
        (self.local / "README.md").write_text("hi")
        fake = pathlib.Path(self.dir) / "git"; fake.write_text(FAKE_GIT); fake.chmod(0o755)
        self.m.GIT = str(fake); self.m.REPOS_ROOT = self.repos
        os.environ["FAKE_GIT_LOG"] = str(pathlib.Path(self.dir) / "gitlog")
        os.environ["FAKE_GIT_STAGED"] = str(pathlib.Path(self.dir) / "staged")
    def args(self, **kw):
        base = {"name": "agent-chartroom", "local_path": str(self.local),
                "remote_url": "https://github.com/partikularwaters/agent-chartroom.git",
                "files": ["README.md"], "subject": "docs: publish",
                "trailer": "Assisted-by: Muse (Muse Spark 1.3)",
                "confirm": "repo-establish agent-chartroom"}
        base.update(kw); return base
    def gitlog(self):
        p = pathlib.Path(os.environ["FAKE_GIT_LOG"])
        return p.read_text() if p.exists() else ""
    def test_establish_ok(self):
        ok, code, out = self.m.repo_establish(self.args())
        self.assertTrue(ok, out)
        for needle in ["init -b main", "remote add origin", "add -- README.md",
                       "commit -m docs: publish", "push -u origin main"]:
            self.assertIn(needle, self.gitlog())
        self.assertNotIn("--force", self.gitlog())
    def test_confirm_mismatch(self):
        ok, *_ = self.m.repo_establish(self.args(confirm="yes"))
        self.assertFalse(ok); self.assertEqual(self.gitlog(), "")
    def test_wrong_remote_and_path(self):
        for kw in [{"remote_url": "https://github.com/evil/x.git"},
                   {"local_path": "/tmp/agent-chartroom"},
                   {"branch": "dev"}]:
            ok, *_ = self.m.repo_establish(self.args(**kw)); self.assertFalse(ok, kw)
    def test_secret_and_traversal_files(self):
        for files in [[".env"], ["../x"], ["a.pem"], ["/etc/passwd"]]:
            ok, *_ = self.m.repo_establish(self.args(files=files)); self.assertFalse(ok, files)
    def test_files_xor_add_all(self):
        ok, *_ = self.m.repo_establish(self.args(add_all=True)); self.assertFalse(ok)
        a = self.args(); del a["files"]
        ok, *_ = self.m.repo_establish(a); self.assertFalse(ok)
    def test_missing_file_refused(self):
        ok, code, out = self.m.repo_establish(self.args(files=["nope.md"]))
        self.assertFalse(ok); self.assertIn("missing", out)
    def test_repo_must_exist(self):
        pathlib.Path(os.environ["FAKE_GH_STATE"]).unlink()
        ok, *_ = self.m.repo_establish(self.args()); self.assertFalse(ok)
    def test_add_all_ok_and_secret_scan(self):
        a = self.args(add_all=True); del a["files"]
        ok, code, out = self.m.repo_establish(a); self.assertTrue(ok, out)
        (self.local / ".env").write_text("x")
        ok, code, out = self.m.repo_establish(a); self.assertFalse(ok); self.assertIn("secret", out)
