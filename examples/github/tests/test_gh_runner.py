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
        print('{"nameWithOwner":"example-owner/x","url":"https://github.com/example-owner/x","visibility":"PUBLIC"}')
    else:
        print("GraphQL: Could not resolve to a Repository", file=sys.stderr); sys.exit(1)
elif args[:2] == ["repo", "create"]:
    open(state, "w").write("1"); print("https://github.com/"+args[2])
"""

class T(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        fake = pathlib.Path(self.dir)/"gh"; fake.write_text(FAKE); fake.chmod(0o755)
        os.environ["GH_RUNNER_GH"] = str(fake); os.environ["GH_RUNNER_OWNER"] = "example-owner"
        os.environ["FAKE_GH_STATE"] = str(pathlib.Path(self.dir)/"state")
        os.environ["FAKE_GH_LOG"] = str(pathlib.Path(self.dir)/"log")
        spec = importlib.util.spec_from_file_location("ghr", ROOT/"gh-runner.py")
        self.m = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.m)
    def log(self):
        p = pathlib.Path(os.environ["FAKE_GH_LOG"])
        return p.read_text() if p.exists() else ""
    def test_create_ok_empty_public(self):
        ok, code, out = self.m.repo_create({"name":"example-repo","visibility":"public","confirm":"repo-create example-repo"})
        self.assertTrue(ok, out); self.assertIn("repo create example-owner/example-repo --public", self.log())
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
        ok, code, out = self.m.repo_view({"name":"example-repo"})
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
    print("https://github.com/example-owner/example-repo.git")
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
        self.local = self.repos / "example-repo"
        self.local.mkdir(parents=True)
        (self.local / "README.md").write_text("hi")
        fake = pathlib.Path(self.dir) / "git"; fake.write_text(FAKE_GIT); fake.chmod(0o755)
        self.m.GIT = str(fake); self.m.REPOS_ROOT = self.repos
        os.environ["FAKE_GIT_LOG"] = str(pathlib.Path(self.dir) / "gitlog")
        os.environ["FAKE_GIT_STAGED"] = str(pathlib.Path(self.dir) / "staged")
    def args(self, **kw):
        base = {"name": "example-repo", "local_path": str(self.local),
                "remote_url": "https://github.com/example-owner/example-repo.git",
                "files": ["README.md"], "subject": "docs: publish",
                "trailer": "Assisted-by: Muse (Muse Spark 1.3)",
                "confirm": "repo-establish example-repo"}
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
                   {"local_path": "/tmp/example-repo"},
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

import subprocess as _sp
def _git(cwd, *a):
    r = _sp.run(["git", *a], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, (a, r.stdout, r.stderr)
    return r.stdout.strip()

class Refresh(unittest.TestCase):
    def setUp(self):
        T.setUp(self)
        pathlib.Path(os.environ["FAKE_GH_STATE"]).write_text("1")
        self.repos = pathlib.Path(self.dir) / "repos"
        self.local = self.repos / "mailbox-runners"
        self.local.mkdir(parents=True)
        self.bare = pathlib.Path(self.dir) / "bare.git"
        _sp.run(["git", "init", "--bare", "-b", "main", str(self.bare)],
                check=True, capture_output=True)
        _git(self.local, "init", "-b", "main")
        _git(self.local, "config", "user.name", "Fixture")
        _git(self.local, "config", "user.email", "fixture@example.invalid")
        (self.local / "README.md").write_text("readme v1\n")
        (self.local / "CODE_OF_CONDUCT.md").write_text("conduct\n")
        _git(self.local, "add", "-A"); _git(self.local, "commit", "-m", "initial")
        (self.local / "README.md").write_text("readme v2\n")
        _git(self.local, "add", "-A"); _git(self.local, "commit", "-m", "publish")
        _git(self.local, "remote", "add", "origin", str(self.bare))
        _git(self.local, "push", "-u", "origin", "main")
        # uncommitted doc update that must survive
        (self.local / "README.md").write_text("readme v3 uncommitted\n")
        (self.local / "NEW.md").write_text("new file\n")
        self.m.REPOS_ROOT = self.repos
        # pinned remote is the GitHub URL; fixture swaps validation by
        # pointing origin at bare and OWNER check via remote_url arg:
        # verb requires remote_url == github URL and origin equal, so
        # fixture rewrites origin check target through a url rewrite.
        cfg = pathlib.Path(self.dir) / "gitconfig"
        cfg.write_text('[url "file://%s"]\n\tinsteadOf = '
                       'https://github.com/example-owner/mailbox-runners.git\n'
                       % self.bare)
        os.environ["GIT_CONFIG_GLOBAL"] = str(cfg)
        _git(self.local, "remote", "set-url", "origin",
             "https://github.com/example-owner/mailbox-runners.git")
    def args(self, **kw):
        base = {"name": "mailbox-runners", "local_path": str(self.local),
                "remote_url": "https://github.com/example-owner/mailbox-runners.git",
                "remove_files": ["CODE_OF_CONDUCT.md"],
                "subject": "feat: publish Mailbox Runners 0.1.0",
                "body": "body text",
                "trailer": "Assisted-by: Muse (Muse Spark 1.3)",
                "confirm": "repo-refresh-history mailbox-runners"}
        base.update(kw); return base
    def test_status_read_only(self):
        ok, code, out = self.m.repo_status(
            {"name": "mailbox-runners", "local_path": str(self.local),
             "remote_url": "https://github.com/example-owner/mailbox-runners.git",
             "check_files": ["CODE_OF_CONDUCT.md"]})
        self.assertTrue(ok, out)
        self.assertIn("branch=main", out)
        self.assertIn("check CODE_OF_CONDUCT.md: tracked=True", out)
        self.assertIn("README.md", out)
    def test_refresh_ok_single_root_preserves_tree(self):
        ok, code, out = self.m.repo_refresh_history(self.args())
        self.assertTrue(ok, out)
        self.assertFalse((self.local / "CODE_OF_CONDUCT.md").exists())
        self.assertEqual((self.local / "README.md").read_text(),
                         "readme v3 uncommitted\n")
        log = _git(self.local, "log", "--oneline")
        self.assertEqual(len(log.splitlines()), 1, log)
        tree = _git(self.local, "ls-tree", "-r", "--name-only", "HEAD")
        self.assertNotIn("CODE_OF_CONDUCT.md", tree)
        self.assertIn("NEW.md", tree)
        remote_log = _git(self.bare, "log", "--oneline", "main")
        self.assertEqual(len(remote_log.splitlines()), 1, remote_log)
        self.assertEqual(_git(self.local, "status", "--porcelain"), "")
    def test_confirm_mismatch_refused(self):
        ok, *_ = self.m.repo_refresh_history(self.args(confirm="yes"))
        self.assertFalse(ok)
        self.assertTrue((self.local / "CODE_OF_CONDUCT.md").exists())
    def test_staged_index_refused(self):
        _git(self.local, "add", "README.md")
        ok, code, out = self.m.repo_refresh_history(self.args())
        self.assertFalse(ok); self.assertIn("pre-staged", out)
    def test_detached_refused(self):
        _git(self.local, "checkout", "--detach", "HEAD")
        ok, code, out = self.m.repo_refresh_history(self.args())
        self.assertFalse(ok); self.assertIn("branch is", out)
    def test_wrong_remote_refused(self):
        ok, *_ = self.m.repo_refresh_history(
            self.args(remote_url="https://github.com/evil/x.git"))
        self.assertFalse(ok)
    def test_unpushed_commit_refused(self):
        _git(self.local, "add", "NEW.md")
        _git(self.local, "commit", "-m", "unpushed")
        ok, code, out = self.m.repo_refresh_history(self.args())
        self.assertFalse(ok); self.assertIn("unpushed or diverged", out)

class Commit(unittest.TestCase):
    def setUp(self):
        Refresh.setUp(self)
        _git(self.local, "checkout", "--", "README.md")
        (self.local / "NEW.md").unlink()
        (self.local / ".gitignore").write_text(".DS_Store\n")
    def cargs(self, **kw):
        base = {"name": "mailbox-runners", "local_path": str(self.local),
                "remote_url": "https://github.com/example-owner/mailbox-runners.git",
                "files": [".gitignore"], "subject": "chore: add gitignore",
                "trailer": "Assisted-by: Muse (Muse Spark 1.3)",
                "confirm": "repo-commit mailbox-runners"}
        base.update(kw); return base
    def test_commit_ok_pushes(self):
        ok, code, out = self.m.repo_commit(self.cargs())
        self.assertTrue(ok, out)
        self.assertIn("tree_count=3", out)
        self.assertEqual(_git(self.local, "status", "--porcelain"), "")
        self.assertEqual(_git(self.bare, "log", "--oneline", "main").splitlines()[0].split(" ",1)[1],
                         "chore: add gitignore")
    def test_confirm_mismatch_refused(self):
        ok, *_ = self.m.repo_commit(self.cargs(confirm="yes"))
        self.assertFalse(ok)
    def test_extra_change_refused(self):
        (self.local / "README.md").write_text("dirty\n")
        ok, code, out = self.m.repo_commit(self.cargs())
        self.assertFalse(ok); self.assertIn("beyond approved", out)
    def test_modified_tracked_dotfile_ok(self):
        _git(self.local, "add", ".gitignore")
        _git(self.local, "commit", "-m", "add gitignore")
        _git(self.local, "push", "origin", "main")
        (self.local / ".gitignore").write_text(".DS_Store\n*.log\n")
        ok, code, out = self.m.repo_commit(self.cargs())
        self.assertTrue(ok, out)
        self.assertEqual(_git(self.local, "status", "--porcelain"), "")
    def test_secret_file_refused(self):
        ok, *_ = self.m.repo_commit(self.cargs(files=[".env"]))
        self.assertFalse(ok)

import subprocess as _sp2
def _git2(cwd, *a):
    r=_sp2.run(["git",*a],cwd=cwd,capture_output=True,text=True)
    assert r.returncode==0,(a,r.stdout,r.stderr)
    return r.stdout.strip()

class Scrub(unittest.TestCase):
    def setUp(self):
        T.setUp(self)
        pathlib.Path(os.environ["FAKE_GH_STATE"]).write_text("1")
        self.repos=pathlib.Path(self.dir)/"repos"; self.local=self.repos/"example-repo"
        self.local.mkdir(parents=True)
        self.bare=pathlib.Path(self.dir)/"bare.git"
        _sp2.run(["git","init","--bare","-b","main",str(self.bare)],check=True,capture_output=True)
        _git2(self.local,"init","-b","main")
        _git2(self.local,"config","user.name","Fixture")
        _git2(self.local,"config","user.email","fixture@example.invalid")
        (self.local/"README.md").write_text("readme v1\n")
        _git2(self.local,"add","-A"); _git2(self.local,"commit","-m","initial")
        (self.local/"README.md").write_text("readme v2\n")
        _git2(self.local,"add","-A"); _git2(self.local,"commit","-m","second")
        self.parent=_git2(self.local,"rev-parse","HEAD")
        (self.local/"README.md").write_text("enter access code `TESTCODE1` now\n")
        _git2(self.local,"add","-A")
        _git2(self.local,"commit","-m","third subject","-m","body line")
        self.head=_git2(self.local,"rev-parse","HEAD")
        _git2(self.local,"remote","add","origin",str(self.bare))
        _git2(self.local,"push","-u","origin","main")
        cfg=pathlib.Path(self.dir)/"gitconfig"
        cfg.write_text('[url "file://%s"]\n\tinsteadOf = https://github.com/example-owner/example-repo.git\n'%self.bare)
        os.environ["GIT_CONFIG_GLOBAL"]=str(cfg)
        _git2(self.local,"remote","set-url","origin","https://github.com/example-owner/example-repo.git")
        (self.local/"README.md").write_text("ask the person for an access code\n")
        self.m.REPOS_ROOT=self.repos
    def args(self,**kw):
        base={"name":"example-repo","local_path":str(self.local),
              "remote_url":"https://github.com/example-owner/example-repo.git",
              "file":"README.md","expected_head":self.head,
              "confirm":"repo-scrub-history example-repo"}
        base.update(kw); return base
    def test_scrub_ok_preserves_history(self):
        ok,code,out=self.m.repo_scrub_history(self.args())
        self.assertTrue(ok,out)
        self.assertNotIn("TESTCODE1",out)
        log=_git2(self.local,"log","--format=%s")
        self.assertEqual(log.splitlines(),["third subject","second","initial"])
        self.assertEqual(_git2(self.local,"rev-parse","HEAD^"),self.parent)
        self.assertEqual(_git2(self.local,"log","-1","--format=%B").strip(),"third subject\n\nbody line")
        self.assertEqual(_git2(self.local,"status","--porcelain"),"")
        remote=_git2(self.bare,"rev-parse","main")
        self.assertEqual(remote,_git2(self.local,"rev-parse","HEAD"))
        self.assertNotEqual(remote,self.head)
        for c in _git2(self.bare,"rev-list","main").splitlines():
            self.assertNotIn("TESTCODE1",_git2(self.bare,"show",f"{c}:README.md"))
    def test_confirm_mismatch_refused(self):
        ok,*_=self.m.repo_scrub_history(self.args(confirm="yes"))
        self.assertFalse(ok)
        self.assertEqual(_git2(self.local,"rev-parse","HEAD"),self.head)
    def test_replacement_still_has_code_refused(self):
        (self.local/"README.md").write_text("access code `TESTCODE1` again\n")
        ok,code,out=self.m.repo_scrub_history(self.args())
        self.assertFalse(ok); self.assertIn("replacement still",out)
    def test_extra_change_refused(self):
        (self.local/"NEW.md").write_text("x\n")
        ok,code,out=self.m.repo_scrub_history(self.args())
        self.assertFalse(ok); self.assertIn("changed files",out)
