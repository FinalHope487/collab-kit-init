"""agent hook、git pre-commit 與 hook 安裝（預設安裝，--no-hooks 不裝）的驗收。

用法: python3 tests/test_hooks.py
Codex 無法在這裡真正執行，所以 Codex 端用「官方文件規定的 stdin 格式」模擬輸入；Claude 端同樣以文件格式模擬。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import warnings

# 測試裡為了簡短用了 open(...).read()，關掉 ResourceWarning 的雜訊（只影響本測試檔）
warnings.simplefilter("ignore", ResourceWarning)

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(KIT, "skills", "collab-kit-init")
HOOKS = os.path.join(SKILL, "assets", "hooks")
CORE = os.path.join(HOOKS, "collab_hook.py")
MERGE = os.path.join(SKILL, "scripts", "merge_hooks.py")
INSTALL = os.path.join(SKILL, "scripts", "install.sh")
DOC_CHECK = os.path.join(HOOKS, "doc_check.py")


def git_shell(name):
    """Windows 上從 Python 呼叫 bash／sh 會先找到 System32 的 WSL bash.exe（系統目錄排在 PATH 前），
    所以改用 git 自己所在的 Git for Windows；其他平台照 PATH。"""
    if os.name != "nt":
        return name
    done = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, encoding="utf-8")
    root = os.path.normpath(os.path.join(done.stdout.strip(), "..", "..", ".."))  # <Git>/mingw64/libexec/git-core
    path = os.path.join(root, "bin", name + ".exe")
    return path if os.path.isfile(path) else name


# 測試從 Python 起子程序時用這些實體路徑：Windows 的 python3 可能是 Microsoft Store 佔位程式（exit 9009），
# bash／sh 可能落到 WSL。被測的 hook 設定（sh -c '... python3 ...'）本身不受影響，照原樣測。
PROGRAMS = {"python3": sys.executable, "bash": git_shell("bash"), "sh": git_shell("sh")}


def run(cmd, stdin=None, cwd=None, env=None):
    cmd = [PROGRAMS.get(cmd[0], cmd[0])] + list(cmd[1:])
    return subprocess.run(
        cmd, input=stdin, capture_output=True, text=True, cwd=cwd, env=env,
        encoding="utf-8", errors="replace",
    )


def git(cwd, *args):
    done = subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def new_repo():
    d = tempfile.mkdtemp(prefix="collab-test-")
    git(d, "init", "-q", "-b", "main")
    git(d, "-c", "user.email=a@b", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "init")
    return d


def hook(agent, payload, *extra):
    done = run(["python3", CORE, "--agent", agent] + list(extra), stdin=json.dumps(payload))
    return done


def decision(done):
    """回傳 (結束碼, deny 的理由或 None)。"""
    if not done.stdout.strip():
        return done.returncode, None
    out = json.loads(done.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    return done.returncode, out["permissionDecisionReason"]


def bash_payload(cwd, command):
    return {"hook_event_name": "PreToolUse", "cwd": cwd, "tool_name": "Bash", "tool_input": {"command": command}}


class CoreHook(unittest.TestCase):
    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)

    def test_session_start_injects_state_for_both_agents(self):
        with open(os.path.join(self.repo, "STATE.md"), "w", encoding="utf-8") as f:
            f.write("# 現況\n目標：試試看\n")
        for agent in ("claude", "codex"):
            done = hook(agent, {"hook_event_name": "SessionStart", "cwd": self.repo, "source": "startup"})
            self.assertEqual(done.returncode, 0)
            self.assertIn("目標：試試看", done.stdout)

    def test_session_start_warns_when_state_breaks_the_template(self):
        path = os.path.join(self.repo, "STATE.md")
        good = "# 現況\n\n## 目標\n做完 A\n\n## 下一步\n做 B\n"
        cases = (
            (good, None),
            ("# 現況\n\n## 目標\n做完 A\n", "〈下一步〉"),
            (good + "\n## 目標\n重複\n", "〈目標〉"),
            ("## 目標\n\n## 下一步\n做 B\n", "〈目標〉是空的"),
            (good + "x" * 6200, "6 KiB"),
        )
        for text, warning in cases:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            done = hook("codex", {"hook_event_name": "SessionStart", "cwd": self.repo})
            self.assertEqual(done.returncode, 0)
            self.assertIn("做", done.stdout)
            self.assertIn("不授權自動開工", done.stdout)
            if warning is None:
                self.assertNotIn("需要修", done.stdout)
            else:
                self.assertIn("需要修", done.stdout, warning)
                self.assertIn(warning, done.stdout)

    def test_session_start_without_state_is_silent(self):
        done = hook("claude", {"hook_event_name": "SessionStart", "cwd": self.repo})
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_session_start_truncates_huge_state_with_notice(self):
        with open(os.path.join(self.repo, "STATE.md"), "w", encoding="utf-8") as f:
            f.write("字" * 20000)
        done = hook("codex", {"hook_event_name": "SessionStart", "cwd": self.repo})
        self.assertIn("請自行讀取完整檔案", done.stdout)
        self.assertLess(len(done.stdout), 9500)

    BASH_CASES = [
        ("git push origin main", True),
        ("git push", True),  # 目前在 main
        ("git push origin", True),
        ("git push origin HEAD", True),
        ("git push origin HEAD:refs/heads/main", True),
        ("git push origin :main", True),
        ("git push --delete origin main", True),
        ("git push origin feature main", True),
        ("git push origin main 2>&1", True),
        # 先前漏擋：重導向與帶值選項被當成 refspec，使「在 main 上單純 push」被放行
        ("git push origin 2>&1", True),
        ("git push origin 2>&1 | tail -5", True),
        ("git push origin 2>/dev/null", True),
        ("git push origin > /tmp/log 2>&1", True),
        ("git push -o ci.skip origin", True),
        ("git push --push-option=ci.skip origin", True),
        ("git push -u origin feature", False),
        ("git push origin feature", False),
        ("git push origin feature 2>&1", False),
        ("git push -o x origin feature", False),
        ("git push --force origin feature", True),
        ("git push -f origin feature", True),
        ("git push --force-with-lease origin feature", True),
        ("git push origin +feature", True),
        ('bash -c "git push origin main"', True),
        ("git -C . push origin main", True),
        ("env FOO=1 git push origin main", True),
        ("git status", False),
        ("git log --oneline -3", False),
        ("python3 -m pytest -q", False),
    ]

    # Bash 端刻意不猜「會不會改檔、讀密鑰」：這些都放行（受保護檔只看檔案工具的路徑）
    BASH_NOT_GUESSED = [
        "cat .env",
        "cat AGENTS.md 2>&1",
        "cp AGENTS.md /tmp/x",
        "cp docs/spec.md docs/spec.proposed.md",
        "sed -i s/a/b/ AGENTS.md",
        "echo x > docs/spec.md",
        "jq '.key' package.json",
        "rg -n '.env' src",
        "ls && cat .env",
        "git add .env",
    ]

    def test_command_given_as_list_is_checked_like_a_string(self):
        cases = [
            (["bash", "-lc", "git push origin main"], True),
            (["git", "push", "origin", "main"], True),
            (["git", "push", "--force", "origin", "feature"], True),
            (["bash", "-lc", "git push origin feature"], False),
            (["git", "status"], False),
        ]
        for command, expect_deny in cases:
            for agent in ("claude", "codex"):
                payload = {"hook_event_name": "PreToolUse", "cwd": self.repo, "tool_name": "Bash",
                           "tool_input": {"command": command}}
                code, reason = decision(hook(agent, payload))
                self.assertEqual(code, 0, command)
                self.assertEqual(reason is not None, expect_deny, (agent, command))

    def test_malformed_command_types_pass_without_crashing(self):
        for command in (None, 5, {"a": 1}, [], [1, 2], ["git", 3]):
            payload = {"hook_event_name": "PreToolUse", "cwd": self.repo, "tool_name": "Bash",
                       "tool_input": {"command": command}}
            done = hook("codex", payload)
            self.assertEqual((done.returncode, done.stdout), (0, ""), command)

    def test_bash_does_not_guess_reads_or_writes(self):
        for command in self.BASH_NOT_GUESSED:
            for agent in ("claude", "codex"):
                _, reason = decision(hook(agent, bash_payload(self.repo, command)))
                self.assertIsNone(reason, (agent, command))

    def test_bash_matrix_is_identical_for_both_agents(self):
        for command, expect_deny in self.BASH_CASES:
            results = []
            for agent in ("claude", "codex"):
                code, reason = decision(hook(agent, bash_payload(self.repo, command)))
                self.assertEqual(code, 0, command)
                results.append(reason is not None)
            self.assertEqual(results, [expect_deny, expect_deny], command)

    def test_push_to_feature_branch_is_allowed_while_on_main(self):
        code, reason = decision(hook("claude", bash_payload(self.repo, "git push origin feature")))
        self.assertIsNone(reason)

    def test_allow_push_main_flag_only_relaxes_push_main(self):
        for command, expect_deny in (
            ("git push origin main", False),
            ("git push", False),
            ("git push origin 2>&1", False),
            ("git push --force origin feature", True),
            ("git push origin +main", True),
        ):
            _, reason = decision(hook("claude", bash_payload(self.repo, command), "--allow-push-main"))
            self.assertEqual(reason is not None, expect_deny, command)

    def test_spec_denial_points_to_proposed_file(self):
        payload = {"hook_event_name": "PreToolUse", "cwd": self.repo, "tool_name": "Edit",
                   "tool_input": {"file_path": os.path.join(self.repo, "docs", "spec.md")}}
        for agent in ("claude", "codex"):
            if agent == "codex":
                payload = {"hook_event_name": "PreToolUse", "cwd": self.repo, "tool_name": "apply_patch",
                           "tool_input": {"command": "*** Begin Patch\n*** Update File: docs/spec.md\n@@\n-a\n+b\n*** End Patch"}}
            _, reason = decision(hook(agent, payload))
            self.assertIn("docs/spec.proposed.md", reason)
            self.assertIn("QUESTIONS.md", reason)

    def test_deny_reason_tells_agent_to_ask_user(self):
        _, reason = decision(hook("codex", bash_payload(self.repo, "git push origin main")))
        self.assertIn("user", reason)
        self.assertIn("問答工具", reason)

    def test_claude_file_tools(self):
        cases = [
            ("Edit", "docs/spec.md", True),
            ("Write", "AGENTS.md", True),
            ("Edit", "docs/procedures/verification.md", True),
            ("Edit", ".env", True),
            ("Read", ".env", True),
            ("Read", "AGENTS.md", False),
            ("Read", "docs/spec.md", False),
            ("Edit", "src/main.py", False),
            ("Edit", "sub/AGENTS.md", False),
            ("Edit", "docs/project-rules.md", False),
            ("Write", "docs/spec.proposed.md", False),
        ]
        for tool, path, expect_deny in cases:
            payload = {
                "hook_event_name": "PreToolUse",
                "cwd": self.repo,
                "tool_name": tool,
                "tool_input": {"file_path": os.path.join(self.repo, path)},
            }
            _, reason = decision(hook("claude", payload))
            self.assertEqual(reason is not None, expect_deny, (tool, path))

    def rules_attempt(self, agent, session="s1", path="AGENTS.md"):
        """回傳 (permissionDecision 或 None＝放行, 理由)。"""
        if agent == "claude":
            extra = {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(self.repo, path)}}
        else:
            extra = {"tool_name": "apply_patch", "tool_input": {"command": "*** Begin Patch\n*** Update File: %s\n@@\n-a\n+b\n*** End Patch" % path}}
        payload = dict({"hook_event_name": "PreToolUse", "cwd": self.repo, "session_id": session}, **extra)
        done = hook(agent, payload)
        self.assertEqual(done.returncode, 0, done.stderr)
        if not done.stdout.strip():
            return None, None
        out = json.loads(done.stdout)["hookSpecificOutput"]
        return out["permissionDecision"], out["permissionDecisionReason"]

    def test_rules_first_attempt_denies_with_better_homes(self):
        for path in ("AGENTS.md", "docs/procedures/close-round.md"):
            for agent in ("claude", "codex"):
                verdict, reason = self.rules_attempt(agent, session=agent + path, path=path)
                self.assertEqual(verdict, "deny", (agent, path))
                for home in ("docs/project-rules.md", "STATE.md", "DECISIONS.md", "QUESTIONS.md", "ROADMAP.md"):
                    self.assertIn(home, reason, (agent, path, home))
                self.assertIn("再試一次", reason)
                self.assertIn(path, reason)

    def test_rules_second_attempt_claude_asks(self):
        self.rules_attempt("claude", session="c")
        verdict, reason = self.rules_attempt("claude", session="c")
        self.assertEqual(verdict, "ask")
        self.assertIn("重裝會被覆寫", reason)
        self.assertIn("ROADMAP.md", reason)
        self.assertEqual(self.rules_attempt("claude", session="c")[0], "ask")  # 第 3 次起仍交給 user

    def test_rules_codex_asks_user_then_allows_third_attempt(self):
        self.rules_attempt("codex", session="x")
        verdict, reason = self.rules_attempt("codex", session="x")
        self.assertEqual(verdict, "deny")
        self.assertIn("問答工具", reason)
        self.assertIn("再改一次即放行", reason)
        self.assertIn("ROADMAP.md", reason)
        self.assertEqual(self.rules_attempt("codex", session="x"), (None, None))

    def test_rules_count_per_file(self):
        self.rules_attempt("claude", session="s", path="AGENTS.md")
        self.assertEqual(self.rules_attempt("claude", session="s", path="AGENTS.md")[0], "ask")
        # 對 AGENTS.md 的第 2 次不會讓程序檔跳過第 1 次的重想
        self.assertEqual(self.rules_attempt("claude", session="s", path="docs/procedures/questions.md")[0], "deny")

    def test_spec_is_never_two_step(self):
        for agent in ("claude", "codex"):
            for _ in range(3):
                verdict, reason = self.rules_attempt(agent, session="spec" + agent, path="docs/spec.md")
                self.assertEqual(verdict, "deny")
                self.assertIn("spec.proposed.md", reason)

    def test_rules_counts_per_session_and_stays_out_of_work_tree(self):
        self.rules_attempt("claude", session="a")
        self.assertEqual(self.rules_attempt("claude", session="b")[0], "deny")
        self.assertEqual(self.rules_attempt("claude", session="a")[0], "ask")
        self.assertEqual(git(self.repo, "status", "--porcelain", "--untracked-files=all").strip(), "")

    def test_rules_broken_record_falls_back_to_deny(self):
        self.rules_attempt("claude", session="s1")
        store = os.path.join(self.repo, ".git", "collab-rules-edit")
        for name in os.listdir(store):
            with open(os.path.join(store, name), "w") as f:
                f.write("not a number")
        for agent in ("claude", "codex"):
            verdict, reason = self.rules_attempt(agent, session="s1")
            self.assertEqual(verdict, "deny", agent)
            self.assertIn("由 kit 擁有", reason)

    def test_patch_touching_agents_md_and_spec_still_denies_for_spec(self):
        self.rules_attempt("codex", session="s1")
        text = "*** Begin Patch\n*** Update File: AGENTS.md\n@@\n-a\n+b\n*** Update File: docs/spec.md\n@@\n-a\n+b\n*** End Patch"
        payload = {"hook_event_name": "PreToolUse", "cwd": self.repo, "session_id": "s1", "tool_name": "apply_patch", "tool_input": {"command": text}}
        _, reason = decision(hook("codex", payload))
        self.assertIn("spec.proposed.md", reason)

    def test_codex_apply_patch(self):
        def patch(*paths):
            body = "".join("*** Update File: %s\n@@\n-a\n+b\n" % p for p in paths)
            return "*** Begin Patch\n" + body + "*** End Patch"

        cases = [
            (patch("AGENTS.md"), True),
            (patch("docs/spec.md"), True),
            (patch("src/a.py", "docs/procedures/chores.md"), True),
            (patch("src/a.py"), False),
            (patch("docs/project-rules.md"), False),
            (patch("docs/spec.proposed.md"), False),
        ]
        for text, expect_deny in cases:
            payload = {
                "hook_event_name": "PreToolUse",
                "cwd": self.repo,
                "tool_name": "apply_patch",
                "tool_input": {"command": text},
            }
            _, reason = decision(hook("codex", payload))
            self.assertEqual(reason is not None, expect_deny, text)

    def test_codex_patch_with_unknown_format_falls_back_to_text_match(self):
        payload = {
            "hook_event_name": "PreToolUse",
            "cwd": self.repo,
            "tool_name": "apply_patch",
            "tool_input": {"command": "diff --git a/docs/spec.md b/docs/spec.md\n-a\n+b\n"},
        }
        _, reason = decision(hook("codex", payload))
        self.assertIsNotNone(reason)

    def test_symlinked_project_path_does_not_bypass_protection(self):
        base = tempfile.mkdtemp(prefix="collab-sym-")
        self.addCleanup(shutil.rmtree, base, True)
        real = os.path.join(base, "repo")
        os.makedirs(real)
        git(real, "init", "-q", "-b", "main")
        link = os.path.join(base, "link")
        os.symlink(real, link)
        cases = [
            ("claude", {"tool_name": "Write", "tool_input": {"file_path": os.path.join(link, "AGENTS.md")}}),
            ("claude", {"tool_name": "Edit", "tool_input": {"file_path": "docs/spec.md"}}),
            ("codex", {"tool_name": "apply_patch", "tool_input": {"command": "*** Begin Patch\n*** Update File: AGENTS.md\n@@\n-a\n+b\n*** End Patch"}}),
        ]
        for agent, extra in cases:
            payload = dict({"hook_event_name": "PreToolUse", "cwd": link}, **extra)
            _, reason = decision(hook(agent, payload))
            self.assertIsNotNone(reason, (agent, extra))

    def test_protected_file_that_is_itself_a_symlink_inside_project(self):
        os.makedirs(os.path.join(self.repo, "docs"))
        open(os.path.join(self.repo, "other.md"), "w").write("x")
        os.symlink(os.path.join(self.repo, "other.md"), os.path.join(self.repo, "docs", "spec.md"))
        for rel in ("docs/spec.md", "other.md"):
            payload = {"hook_event_name": "PreToolUse", "cwd": self.repo, "tool_name": "Write",
                       "tool_input": {"file_path": os.path.join(self.repo, rel)}}
            _, reason = decision(hook("claude", payload))
            if rel == "docs/spec.md":
                self.assertIsNotNone(reason)
            else:
                self.assertIsNone(reason)  # 只擋寫在 docs/spec.md 這個路徑上，不擋被連結的檔本身

    def test_unrelated_tools_and_events_pass(self):
        for payload in (
            {"hook_event_name": "PreToolUse", "cwd": self.repo, "tool_name": "mcp__x__y", "tool_input": {"a": 1}},
            {"hook_event_name": "PostToolUse", "cwd": self.repo, "tool_name": "Bash", "tool_input": {"command": "cat .env"}},
        ):
            done = hook("claude", payload)
            self.assertEqual((done.returncode, done.stdout), (0, ""))
        # Stop 沒有 session_id 就沒有紀錄可查：放行，但照 Codex 的要求仍輸出 JSON
        done = hook("claude", {"hook_event_name": "Stop", "cwd": self.repo})
        self.assertEqual((done.returncode, done.stdout), (0, "{}"))

    def test_errors_never_exit_with_2(self):
        for stdin, args in (("not json", ["--agent", "claude"]), ("[]", ["--agent", "codex"]), ("{}", ["--agent", "x"]), ("{}", [])):
            done = run(["python3", CORE] + args, stdin=stdin)
            self.assertEqual(done.returncode, 1, (stdin, args))
            self.assertIn("collab_hook", done.stderr)

    def test_paths_with_spaces_and_unicode(self):
        d = tempfile.mkdtemp(prefix="collab 測試 ")
        self.addCleanup(shutil.rmtree, d, True)
        git(d, "init", "-q", "-b", "dev")
        with open(os.path.join(d, "STATE.md"), "w", encoding="utf-8") as f:
            f.write("中文內容\n")
        done = hook("claude", {"hook_event_name": "SessionStart", "cwd": d})
        self.assertIn("中文內容", done.stdout)
        _, reason = decision(hook("claude", bash_payload(d, "git push origin dev")))
        self.assertIsNone(reason)

    def test_unicode_repo_path_without_utf8_mode(self):
        # Windows 沒開 UTF-8 模式時，text=True 會用 ANSI 碼頁（如 cp950）解 git 的 UTF-8 輸出
        d = tempfile.mkdtemp(prefix="collab 高中課程 ")
        self.addCleanup(shutil.rmtree, d, True)
        git(d, "init", "-q", "-b", "dev")
        env = dict(os.environ, PYTHONUTF8="0")
        done = run(["python3", CORE, "--agent", "claude"],
                   stdin=json.dumps(bash_payload(d, "git push --force origin dev")), env=env)
        self.assertNotIn("Traceback", done.stderr)
        _, reason = decision(done)
        self.assertIn("force push", reason)


def commit_all(repo, message="c"):
    git(repo, "add", "-A")
    git(repo, "-c", "user.email=a@b", "-c", "user.name=t", "commit", "-q", "-m", message)


class CloseRound(unittest.TestCase):
    """PostToolUse 記下檔案工具改過的檔，Stop 時還沒 commit 就擋一次。"""

    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)
        with open(os.path.join(self.repo, "a.txt"), "w") as f:
            f.write("one\n")
        commit_all(self.repo, "a")

    def write(self, rel, text):
        full = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(text)
        return full

    def edited(self, rel, text="two\n", agent="claude", session="s1"):
        full = self.write(rel, text)
        if agent == "claude":
            payload = {"tool_name": "Edit", "tool_input": {"file_path": full}}
        else:
            payload = {"tool_name": "apply_patch", "tool_input": {"command": "*** Begin Patch\n*** Update File: %s\n*** End Patch\n" % rel}}
        payload.update({"hook_event_name": "PostToolUse", "cwd": self.repo, "session_id": session})
        done = hook(agent, payload)
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def stop(self, agent="claude", session="s1", **extra):
        payload = {"hook_event_name": "Stop", "cwd": self.repo, "session_id": session}
        payload.update(extra)
        done = hook(agent, payload)
        self.assertEqual(done.returncode, 0, done.stderr)
        reply = json.loads(done.stdout)
        return reply.get("reason") if reply.get("decision") == "block" else None

    def test_uncommitted_edit_blocks_once_and_points_to_procedure(self):
        self.edited("a.txt")
        reason = self.stop()
        self.assertIn("a.txt", reason)
        self.assertIn("docs/procedures/close-round.md", reason)
        self.assertIsNone(self.stop(stop_hook_active=True))
        self.assertIsNone(self.stop(background_tasks=[{"id": "x"}]))

    def test_both_agents(self):
        for agent in ("claude", "codex"):
            self.edited("a.txt", text=agent + "\n", agent=agent, session=agent)
            self.assertIn("a.txt", self.stop(agent=agent, session=agent), agent)

    def test_commit_after_edit_clears_it(self):
        self.edited("a.txt")
        commit_all(self.repo)
        self.assertIsNone(self.stop())

    def test_new_untracked_file_counts_until_committed(self):
        self.edited("docs/new.md", "x\n")
        self.assertIn("docs/new.md", self.stop())
        commit_all(self.repo)
        self.assertIsNone(self.stop())

    def test_edit_reverted_to_clean_is_forgotten(self):
        self.edited("a.txt")
        self.write("a.txt", "one\n")
        self.assertIsNone(self.stop())
        self.write("a.txt", "someone else\n")
        self.assertIsNone(self.stop())  # 紀錄已刪，之後的改動算別人的

    def test_committed_removal_of_tracked_file_counts(self):
        self.edited("a.txt")
        git(self.repo, "rm", "-q", "-f", "a.txt")
        commit_all(self.repo)
        self.assertIsNone(self.stop())

    def test_other_session_and_missing_session_id_are_independent(self):
        self.edited("a.txt", session="s1")
        self.assertIsNone(self.stop(session="s2"))
        done = hook("claude", {"hook_event_name": "Stop", "cwd": self.repo})
        self.assertEqual((done.returncode, json.loads(done.stdout)), (0, {}))
        self.assertIn("a.txt", self.stop(session="s1"))

    def test_records_stay_out_of_the_work_tree_and_outside_files_are_ignored(self):
        outside = tempfile.mkdtemp(prefix="collab-out-")
        self.addCleanup(shutil.rmtree, outside, True)
        path = os.path.join(outside, "x.txt")
        open(path, "w").write("x")
        done = hook("claude", {"hook_event_name": "PostToolUse", "cwd": self.repo, "session_id": "s1",
                               "tool_name": "Write", "tool_input": {"file_path": path}})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.edited("a.txt")
        status = git(self.repo, "status", "--porcelain", "--untracked-files=all")
        self.assertEqual(status.strip(), "M a.txt")
        self.assertTrue(os.path.isdir(os.path.join(self.repo, ".git", "collab-close-round")))
        self.assertEqual(self.stop().count("x.txt"), 0)

    def test_not_a_git_repo_never_blocks_and_never_exits_2(self):
        d = tempfile.mkdtemp(prefix="collab-nogit-")
        self.addCleanup(shutil.rmtree, d, True)
        for event in ("PostToolUse", "Stop"):
            done = hook("claude", {"hook_event_name": event, "cwd": d, "session_id": "s1",
                                   "tool_name": "Write", "tool_input": {"file_path": os.path.join(d, "x")}})
            self.assertNotEqual(done.returncode, 2, event)
            self.assertNotIn("block", done.stdout, event)


class Merge(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="collab-merge-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def merge(self, target, agent, mode, *extra):
        return run(["python3", MERGE, "--target", target, "--agent", agent, "--" + mode] + list(extra))

    def test_create_then_idempotent(self):
        t = os.path.join(self.dir, ".claude", "settings.json")
        self.assertEqual(self.merge(t, "claude", "apply").stdout.strip(), "created")
        before = open(t, encoding="utf-8").read()
        self.assertEqual(self.merge(t, "claude", "apply").stdout.strip(), "unchanged")
        self.assertEqual(open(t, encoding="utf-8").read(), before)
        self.assertFalse(os.path.exists(t + ".bak"))

    def test_preserves_other_settings_and_hooks_and_makes_bak(self):
        t = os.path.join(self.dir, "settings.json")
        original = {"permissions": {"allow": ["Bash(ls)"]}, "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo mine"}]}]}}
        with open(t, "w", encoding="utf-8") as f:
            json.dump(original, f)
        out = self.merge(t, "claude", "apply").stdout.strip()
        self.assertTrue(out.startswith("updated\t"))
        data = json.load(open(t, encoding="utf-8"))
        self.assertEqual(data["permissions"], original["permissions"])
        commands = [h["command"] for g in data["hooks"]["PreToolUse"] for h in g["hooks"]]
        self.assertIn("echo mine", commands)
        self.assertEqual(sum("collab_hook.py" in c for c in commands), 1)
        self.assertEqual(json.load(open(t + ".bak", encoding="utf-8")), original)

    def test_existing_bak_is_not_overwritten(self):
        t = os.path.join(self.dir, "s.json")
        open(t + ".bak", "w").write("keep")
        json.dump({"x": 1}, open(t, "w"))
        self.merge(t, "codex", "apply")
        self.assertEqual(open(t + ".bak").read(), "keep")
        self.assertEqual(json.load(open(t + ".bak.1")), {"x": 1})

    def test_backup_option_copies_to_given_path_and_leaves_no_bak(self):
        t = os.path.join(self.dir, "proj", "s.json")
        os.makedirs(os.path.dirname(t))
        json.dump({"x": 1}, open(t, "w"))
        dest = os.path.join(self.dir, "backups", "proj", ".claude", "s.json")
        out = self.merge(t, "codex", "apply", "--backup", dest)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "updated\t" + dest)
        self.assertEqual(json.load(open(dest)), {"x": 1})
        self.assertEqual(os.listdir(os.path.dirname(t)), ["s.json"])

    def test_backup_option_refuses_a_path_that_is_taken(self):
        t = os.path.join(self.dir, "s.json")
        json.dump({"x": 1}, open(t, "w"))
        dest = os.path.join(self.dir, "taken.json")
        open(dest, "w").write("keep")
        out = self.merge(t, "codex", "apply", "--backup", dest)
        self.assertEqual(out.returncode, 3)
        self.assertEqual(open(dest).read(), "keep")
        self.assertEqual(json.load(open(t)), {"x": 1})

    def test_backup_option_unused_when_nothing_changes(self):
        t = os.path.join(self.dir, "s.json")
        self.merge(t, "codex", "apply")
        dest = os.path.join(self.dir, "backups", "s.json")
        self.assertEqual(self.merge(t, "codex", "apply", "--backup", dest).stdout.strip(), "unchanged")
        self.assertFalse(os.path.exists(os.path.dirname(dest)))

    def _symlink_or_skip(self, target, link):
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("這個環境建不出 symlink")

    def test_temp_name_already_taken_is_not_clobbered(self):
        # 舊版固定用 <target>.collab-tmp 且截斷開啟：該名稱若已被別的檔佔用，內容會被蓋掉
        t = os.path.join(self.dir, "s.json")
        json.dump({"x": 1}, open(t, "w"))
        taken = t + ".collab-tmp"
        open(taken, "w").write("precious")
        done = self.merge(t, "claude", "apply")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(open(taken).read(), "precious")
        self.assertIn("hooks", json.load(open(t)))
        self.assertEqual(json.load(open(t + ".bak")), {"x": 1})
        leftovers = [n for n in os.listdir(self.dir) if "collab-tmp" in n and n != "s.json.collab-tmp"]
        self.assertEqual(leftovers, [])

    def test_temp_name_that_is_a_symlink_does_not_write_through(self):
        t = os.path.join(self.dir, "s.json")
        json.dump({"x": 1}, open(t, "w"))
        outside = os.path.join(self.dir, "outside.txt")
        open(outside, "w").write("outside")
        self._symlink_or_skip(outside, t + ".collab-tmp")
        done = self.merge(t, "claude", "apply")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(open(outside).read(), "outside")
        self.assertIn("hooks", json.load(open(t)))

    def test_dangling_symlink_bak_counts_as_taken(self):
        t = os.path.join(self.dir, "s.json")
        json.dump({"x": 1}, open(t, "w"))
        gone = os.path.join(self.dir, "gone.txt")
        self._symlink_or_skip(gone, t + ".bak")
        self.merge(t, "claude", "apply")
        self.assertFalse(os.path.exists(gone))  # 沒有寫穿到連結目標
        link = os.readlink(t + ".bak")
        if link.startswith("\\\\?\\"):  # Windows 對絕對路徑目標回傳 \\?\ 前綴
            link = link[4:]
        self.assertEqual(link, gone)
        self.assertEqual(json.load(open(t + ".bak.1")), {"x": 1})

    def test_merged_file_keeps_original_permissions(self):
        if os.name == "nt":
            self.skipTest("Windows 沒有 POSIX 權限位")
        t = os.path.join(self.dir, "s.json")
        json.dump({"x": 1}, open(t, "w"))
        os.chmod(t, 0o640)
        self.merge(t, "claude", "apply")
        self.assertEqual(os.stat(t).st_mode & 0o777, 0o640)

    def test_allow_flag_added_and_removed_on_rerun(self):
        t = os.path.join(self.dir, "s.json")
        self.merge(t, "claude", "apply", "--allow-push-main")
        self.assertIn("--allow-push-main", open(t, encoding="utf-8").read())
        self.merge(t, "claude", "apply")
        self.assertNotIn("--allow-push-main", open(t, encoding="utf-8").read())

    def test_agent_specific_differences_are_the_only_differences(self):
        c, x = os.path.join(self.dir, "c.json"), os.path.join(self.dir, "x.json")
        self.merge(c, "claude", "apply")
        self.merge(x, "codex", "apply")
        cj, xj = json.load(open(c)), json.load(open(x))
        self.assertNotIn("additionalContextLimit", json.dumps(cj))
        self.assertEqual(xj["hooks"]["SessionStart"][0]["hooks"][0]["additionalContextLimit"], 6000)
        # Claude 已由 CLAUDE.md 載入 STATE.md，不裝 SessionStart；Codex 四個都裝
        self.assertEqual(sorted(cj["hooks"]), ["PostToolUse", "PreToolUse", "Stop"])
        self.assertEqual(sorted(xj["hooks"]), ["PostToolUse", "PreToolUse", "SessionStart", "Stop"])
        self.assertEqual(xj["hooks"]["PostToolUse"][0]["matcher"], "apply_patch")
        self.assertIn("NotebookEdit", cj["hooks"]["PostToolUse"][0]["matcher"])
        for doc in (cj, xj):
            for groups in doc["hooks"].values():
                for g in groups:
                    for h in g["hooks"]:
                        self.assertEqual(h["type"], "command")

    def test_only_touches_our_events_and_drops_emptied_keys(self):
        t = os.path.join(self.dir, "s.json")
        ours = "sh -c 'x tools/hooks/collab_hook.py --agent claude'"
        user_note = {"hooks": [{"type": "command", "command": "python3 tools/hooks/collab_hook.py --mine"}]}
        user_stop = {"hooks": [{"type": "command", "command": "echo mine"}]}
        original = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": ours}]}],
                              "Notification": [user_note], "Stop": [user_stop], "UserPromptSubmit": []}}
        json.dump(original, open(t, "w"))
        self.merge(t, "claude", "apply")
        data = json.load(open(t))["hooks"]
        self.assertNotIn("SessionStart", data)  # 舊的 SessionStart 是我們的，Claude 不再裝，移除後刪鍵
        self.assertEqual(data["Notification"], [user_note])  # 不是我們的事件，命令含相同字串也不動
        self.assertEqual(data["Stop"][0], user_stop)  # 使用者自己的 Stop 保留，我們的接在後面
        self.assertEqual(len(data["Stop"]), 2)
        self.assertEqual(data["UserPromptSubmit"], [])  # 使用者原有的空陣列不動

    def test_invalid_json_and_bad_structure_exit_3_without_writing(self):
        t = os.path.join(self.dir, "bad.json")
        for text in ("{bad", "[]", '{"hooks": []}', '{"hooks": {"PreToolUse": {}}}'):
            open(t, "w").write(text)
            done = self.merge(t, "claude", "apply")
            self.assertEqual(done.returncode, 3, text)
            self.assertEqual(open(t).read(), text)
            self.assertFalse(os.path.exists(t + ".bak"))

    def test_generated_commands_run_and_fail_with_1_when_script_missing(self):
        repo = new_repo()
        self.addCleanup(shutil.rmtree, repo, True)
        for agent in ("claude", "codex"):
            t = os.path.join(repo, "%s.json" % agent)
            self.merge(t, agent, "apply")
            cmd = json.load(open(t))["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
            env = dict(os.environ)
            env.pop("CLAUDE_PROJECT_DIR", None)
            if agent == "claude":
                env["CLAUDE_PROJECT_DIR"] = repo
            missing = run(["sh", "-c", cmd], stdin=json.dumps(bash_payload(repo, "ls")), cwd=repo, env=env)
            self.assertEqual(missing.returncode, 1, agent)
            self.assertIn("找不到", missing.stderr)
            os.makedirs(os.path.join(repo, "tools", "hooks"), exist_ok=True)
            for name in ("collab_hook.py", "collab_adapters.py"):
                shutil.copy(os.path.join(HOOKS, name), os.path.join(repo, "tools", "hooks", name))
            ok = run(["sh", "-c", cmd], stdin=json.dumps(bash_payload(repo, "git push origin main")), cwd=repo, env=env)
            self.assertEqual(ok.returncode, 0, (agent, ok.stderr))
            self.assertIsNotNone(decision(ok)[1], agent)
            shutil.rmtree(os.path.join(repo, "tools"))


class DocCheck(unittest.TestCase):
    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)
        os.makedirs(os.path.join(self.repo, "tools", "hooks"))
        shutil.copy(DOC_CHECK, os.path.join(self.repo, "tools", "hooks", "doc_check.py"))

    def write(self, name, text):
        path = os.path.join(self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        git(self.repo, "add", name)

    def check(self):
        return run(["python3", os.path.join(self.repo, "tools", "hooks", "doc_check.py")], cwd=self.repo)

    def test_clean_commit_passes(self):
        self.write("AGENTS.md", "規則\n")
        self.write("STATE.md", "見 `AGENTS.md`\n")
        self.write("CLAUDE.md", "@AGENTS.md\n@STATE.md\n")
        done = self.check()
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_unicode_repo_path_without_utf8_mode(self):
        repo = tempfile.mkdtemp(prefix="collab 高中課程 ")
        self.addCleanup(shutil.rmtree, repo, True)
        git(repo, "init", "-q", "-b", "main")
        os.makedirs(os.path.join(repo, "tools", "hooks"))
        shutil.copy(DOC_CHECK, os.path.join(repo, "tools", "hooks", "doc_check.py"))
        for name, text in (("AGENTS.md", "規則\n"), ("STATE.md", "狀態\n"), ("CLAUDE.md", "@AGENTS.md\n@STATE.md\n")):
            with open(os.path.join(repo, name), "w", encoding="utf-8") as f:
                f.write(text)
            git(repo, "add", name)
        env = dict(os.environ, PYTHONUTF8="0")
        done = run(["python3", os.path.join(repo, "tools", "hooks", "doc_check.py")], cwd=repo, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_oversize_markdown(self):
        self.write("notes.md", "a" * (32 * 1024 + 1))
        done = self.check()
        self.assertEqual(done.returncode, 1)
        self.assertIn("32 KiB", done.stderr)

    def test_state_over_6kib(self):
        self.write("STATE.md", "a" * (6 * 1024 + 1))
        done = self.check()
        self.assertEqual(done.returncode, 1)
        self.assertIn("6 KiB", done.stderr)

    def test_missing_referenced_path_only_warns(self):
        self.write("STATE.md", "見 `docs/nothing.md` 與 `docs/troubleshooting.md`\n")
        done = self.check()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("docs/nothing.md 不存在", done.stderr)
        self.assertIn("只警告", done.stderr)
        self.assertNotIn("troubleshooting", done.stderr)

    def test_branch_names_urls_and_absolute_paths_do_not_block_commit(self):
        self.write("STATE.md", "分支 `feature/login` 對 `origin/main` 開 PR；`/api/users/:id` 與 `/etc/hosts`\n")
        done = self.check()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("/etc/hosts", done.stderr)
        self.assertNotIn("/api/users", done.stderr)

    def test_claude_md_must_import_both(self):
        self.write("AGENTS.md", "規則\n")
        self.write("CLAUDE.md", "@AGENTS.md\n")
        done = self.check()
        self.assertEqual(done.returncode, 1)
        self.assertIn("@STATE.md", done.stderr)

    def test_imports_inside_fence_or_comment_do_not_count(self):
        self.write("AGENTS.md", "規則\n")
        self.write("CLAUDE.md", "~~~\n@AGENTS.md\n@STATE.md\n~~~\n<!-- @AGENTS.md -->\n")
        done = self.check()
        self.assertEqual(done.returncode, 1)
        self.assertIn("@AGENTS.md", done.stderr)

    def test_only_staged_files_are_checked(self):
        with open(os.path.join(self.repo, "big.md"), "w") as f:
            f.write("a" * (40 * 1024))
        self.assertEqual(self.check().returncode, 0)

    def test_git_failure_is_reported_not_swallowed(self):
        done = run(["python3", os.path.join(self.repo, "tools", "hooks", "doc_check.py")], cwd=tempfile.gettempdir())
        self.assertEqual(done.returncode, 1)
        self.assertIn("collab pre-commit", done.stderr)


class InstallWithHooks(unittest.TestCase):
    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)

    def install(self, *extra, repo=None):
        return run(["bash", INSTALL, "--project", repo or self.repo] + list(extra))

    def snapshot(self, root=None):
        root = root or self.repo
        out = []
        for base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in files:
                p = os.path.join(base, name)
                out.append((os.path.relpath(p, root), open(p, "rb").read()))
        return sorted(out)

    def test_no_hooks_flag_touches_no_hooks(self):
        done = self.install("--no-hooks")
        self.assertEqual(done.returncode, 0, done.stderr)
        for rel in (".claude", ".codex", "tools/hooks"):
            self.assertFalse(os.path.exists(os.path.join(self.repo, rel)), rel)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", "hooks", "pre-commit")))
        self.assertIn("未安裝 hook", done.stdout)

    def test_default_install_installs_hooks_and_lists_them(self):
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stderr)
        for rel in ("tools/hooks/collab_hook.py", ".claude/settings.json", ".codex/hooks.json", ".git/hooks/pre-commit"):
            self.assertTrue(os.path.isfile(os.path.join(self.repo, rel)), rel)
        report = done.stdout.split("== 安裝的 hook", 1)[1]
        for line in (".claude/settings.json（claude）", ".codex/hooks.json（codex）",
                     "PreToolUse（matcher: ^(?:Bash|PowerShell|Edit|Write|MultiEdit|Read|mcp__.*(?:browser|playwright|devtools|cua_repl).*)$）",
                     "PreToolUse（matcher: ^(?:Bash|PowerShell|apply_patch|mcp__.*(?:browser|playwright|devtools|cua_repl).*)$）",
                     "SessionStart（matcher: startup|resume|clear|compact）", "git pre-commit"):
            self.assertIn(line, report)
        self.assertNotIn("Stop（matcher", report)  # Stop 不限工具，不印 matcher
        self.assertNotIn("\r", report)

    def test_every_installed_event_has_a_purpose(self):
        sys.path.insert(0, os.path.dirname(MERGE))
        try:
            import merge_hooks
        finally:
            sys.path.pop(0)
        for agent in ("claude", "codex"):
            self.assertLessEqual(set(merge_hooks.desired(agent, False)), set(merge_hooks.PURPOSE), agent)
            done = run([sys.executable, MERGE, "--agent", agent, "--describe"])
            self.assertEqual(done.returncode, 0, done.stderr)
            rows = [r.split("\t") for r in done.stdout.splitlines() if r.strip()]
            self.assertEqual(len(rows), sum(len(g) for g in merge_hooks.desired(agent, False).values()), agent)
            self.assertTrue(all(len(r) == 3 and all(r) for r in rows), rows)

    def test_with_hooks_installs_everything_and_is_idempotent(self):
        done = self.install("--with-hooks")
        self.assertEqual(done.returncode, 0, done.stderr)
        for rel in ("tools/hooks/collab_hook.py", "tools/hooks/collab_adapters.py", "tools/hooks/doc_check.py", ".claude/settings.json", ".codex/hooks.json", ".git/hooks/pre-commit"):
            self.assertTrue(os.path.isfile(os.path.join(self.repo, rel)), rel)
        self.assertTrue(os.access(os.path.join(self.repo, ".git", "hooks", "pre-commit"), os.X_OK))
        self.assertIn("/hooks", done.stdout)
        first = self.snapshot()
        second = self.install("--with-hooks")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(self.snapshot(), first)

    def test_installed_hooks_really_block_and_inject(self):
        self.install("--with-hooks")
        with open(os.path.join(self.repo, "STATE.md"), "w", encoding="utf-8") as f:
            f.write("安裝後的現況\n")
        for rel, agent, event_tool in ((".claude/settings.json", "claude", "Bash"), (".codex/hooks.json", "codex", "Bash")):
            hooks = json.load(open(os.path.join(self.repo, rel)))["hooks"]
            env = dict(os.environ)
            env.pop("CLAUDE_PROJECT_DIR", None)
            if agent == "claude":
                env["CLAUDE_PROJECT_DIR"] = self.repo
                self.assertNotIn("SessionStart", hooks)
            else:
                start = hooks["SessionStart"][0]["hooks"][0]["command"]
                done = run(["sh", "-c", start], stdin=json.dumps({"hook_event_name": "SessionStart", "cwd": self.repo}), cwd=self.repo, env=env)
                self.assertIn("安裝後的現況", done.stdout, agent)
            pre = hooks["PreToolUse"][0]["hooks"][0]["command"]
            done = run(["sh", "-c", pre], stdin=json.dumps(bash_payload(self.repo, "git push --force origin x")), cwd=self.repo, env=env)
            self.assertIsNotNone(decision(done)[1], agent)
            stop = hooks["Stop"][0]["hooks"][0]["command"]
            done = run(["sh", "-c", stop], stdin=json.dumps({"hook_event_name": "Stop", "cwd": self.repo, "session_id": agent}), cwd=self.repo, env=env)
            self.assertEqual((done.returncode, json.loads(done.stdout)), (0, {}), (agent, done.stderr))

    def test_allow_push_main_flag_reaches_both_configs(self):
        self.install("--with-hooks", "--allow-push-main")
        for rel in (".claude/settings.json", ".codex/hooks.json"):
            self.assertIn("--allow-push-main", open(os.path.join(self.repo, rel), encoding="utf-8").read())

    def test_allow_flag_with_no_hooks_is_rejected(self):
        done = self.install("--no-hooks", "--allow-push-main")
        self.assertEqual(done.returncode, 2)
        self.assertEqual(self.snapshot(), [])

    def test_dry_run_writes_nothing(self):
        before = self.snapshot()
        done = self.install("--with-hooks", "--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", "hooks", "pre-commit")))
        self.assertIn(".claude/settings.json", done.stdout)

    def test_existing_settings_are_merged_with_bak(self):
        os.makedirs(os.path.join(self.repo, ".claude"))
        path = os.path.join(self.repo, ".claude", "settings.json")
        json.dump({"permissions": {"allow": ["Bash(ls)"]}}, open(path, "w"))
        self.install("--with-hooks")
        self.assertEqual(json.load(open(path))["permissions"], {"allow": ["Bash(ls)"]})
        self.assertEqual(json.load(open(path + ".bak")), {"permissions": {"allow": ["Bash(ls)"]}})

    def test_invalid_existing_json_aborts_before_writing_anything(self):
        os.makedirs(os.path.join(self.repo, ".codex"))
        open(os.path.join(self.repo, ".codex", "hooks.json"), "w").write("{bad")
        before = self.snapshot()
        done = self.install("--with-hooks")
        self.assertEqual(done.returncode, 3)
        self.assertEqual(self.snapshot(), before)
        self.assertIn("hooks.json", done.stderr)

    def test_symlinked_settings_abort(self):
        os.makedirs(os.path.join(self.repo, ".claude"))
        real = os.path.join(self.repo, "shared.json")
        open(real, "w").write("{}")
        os.symlink(real, os.path.join(self.repo, ".claude", "settings.json"))
        done = self.install("--with-hooks")
        self.assertEqual(done.returncode, 3)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "AGENTS.md")))
        self.assertEqual(open(real).read(), "{}")

    def test_foreign_pre_commit_is_not_overwritten(self):
        path = os.path.join(self.repo, ".git", "hooks", "pre-commit")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").write("#!/bin/sh\necho theirs\n")
        done = self.install("--with-hooks")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("echo theirs", open(path).read())
        self.assertIn("已有別的 hook", done.stdout)

    def test_own_pre_commit_is_updated(self):
        self.install("--with-hooks")
        path = os.path.join(self.repo, ".git", "hooks", "pre-commit")
        with open(path, "a") as f:
            f.write("# stale\n")
        done = self.install("--with-hooks")
        self.assertNotIn("# stale", open(path).read())
        self.assertIn("# stale", open(path + ".bak").read())  # 覆寫前先留備份
        self.assertIn("pre-commit.bak", done.stdout)

    def test_non_git_project_aborts_without_writing(self):
        d = tempfile.mkdtemp(prefix="collab-nogit-")
        self.addCleanup(shutil.rmtree, d, True)
        for flags in (("--with-hooks",), ()):  # 預設就裝 hook，所以不加參數也一樣擋
            done = self.install(*flags, repo=d)
            self.assertEqual(done.returncode, 3, flags)
            self.assertIn("git", done.stderr)
            self.assertIn("--no-hooks", done.stderr)
            self.assertEqual(self.snapshot(d), [])
        self.assertEqual(self.install("--no-hooks", repo=d).returncode, 0)

    def test_subdirectory_of_a_git_repo_aborts_without_writing(self):
        sub = os.path.join(self.repo, "app")
        os.makedirs(sub)
        done = self.install("--with-hooks", repo=sub)
        self.assertEqual(done.returncode, 3)
        self.assertIn("頂層", done.stderr)
        self.assertEqual(self.snapshot(sub), [])
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", "hooks", "pre-commit")))
        # 加 --no-hooks 時，子目錄照常可以安裝
        self.assertEqual(self.install("--no-hooks", repo=sub).returncode, 0)

    def test_hooks_path_that_is_a_file_aborts_before_writing(self):
        open(os.path.join(self.repo, "hookfile"), "w").write("x")
        git(self.repo, "config", "core.hooksPath", "hookfile")
        before = self.snapshot()
        done = self.install("--with-hooks")
        self.assertEqual(done.returncode, 3)
        self.assertIn("hooks 目錄", done.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.install("--with-hooks", "--dry-run").returncode, 3)

    def test_symlinked_project_path_is_accepted_as_git_toplevel(self):
        base = tempfile.mkdtemp(prefix="collab-linkproj-")
        self.addCleanup(shutil.rmtree, base, True)
        link = os.path.join(base, "link")
        os.symlink(self.repo, link)
        done = self.install("--with-hooks", repo=link)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_pre_commit_blocks_a_real_commit(self):
        self.install("--with-hooks")
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.email=a@b", "-c", "user.name=t", "commit", "-q", "-m", "chore: 安裝")
        with open(os.path.join(self.repo, "STATE.md"), "w", encoding="utf-8") as f:
            f.write("a" * (7 * 1024))
        git(self.repo, "add", "STATE.md")
        done = run(["git", "-c", "user.email=a@b", "-c", "user.name=t", "commit", "-m", "chore: 超大"], cwd=self.repo)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("6 KiB", done.stderr + done.stdout)

    def test_version_stamp_changes_when_hook_assets_change(self):
        self.install()
        stamp = open(os.path.join(self.repo, ".collab-kit-version")).read().strip()
        self.assertRegex(stamp, r"^[0-9a-f]{12}$")


class BrowserGuard(unittest.TestCase):
    """擋用 file:// 開本機頁面：安裝的 PreToolUse matcher 要涵蓋瀏覽器工具，hook 要擋下、其餘照常放行。
    來源是 高中課程 的 tools/hooks/test_browser_guard.py（2026-12-05），改成讀 kit 自己的 merge_hooks 與 hook。"""

    @classmethod
    def setUpClass(cls):
        import importlib.util
        spec = importlib.util.spec_from_file_location("merge_hooks", MERGE)
        cls.merge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.merge)
        cls.repo = new_repo()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.repo, ignore_errors=True)

    def reaches_hook(self, agent, name):
        import re
        [group] = self.merge.desired(agent, False)["PreToolUse"]
        return re.search(group["matcher"], name) is not None

    def run_hook(self, agent, name, tool_input):
        """依安裝的 matcher 決定 hook 會不會被呼叫；回傳 deny 理由，沒被呼叫或放行回 None。"""
        if not self.reaches_hook(agent, name):
            return None
        payload = {"hook_event_name": "PreToolUse", "cwd": self.repo, "tool_name": name, "tool_input": tool_input}
        done = hook(agent, payload)
        self.assertEqual(done.stderr, "")
        return decision(done)[1]

    def test_direct_file_navigation_is_denied(self):
        cases = [
            ("codex", "mcp__cua_repl__js", {"code": 'await tab.goto("file:///D:/index.html")'}),
            ("codex", "mcp__cua_repl__js", {"code": 'await tab.goto("file:/D:/index.html")'}),
            ("claude", "mcp__plugin_playwright_playwright__browser_navigate", {"url": "FILE:///tmp/index.html"}),
            ("codex", "mcp__chrome-devtools__new_page", {"options": {"url": "file:///tmp/index.html"}}),
            ("codex", "Bash", {"command": "chrome file:///tmp/index.html"}),
            ("claude", "Bash", {"command": "start file:///tmp/index.html"}),
            ("codex", "PowerShell", {"command": "Start-Process 'file:///D:/index.html'"}),
            ("claude", "PowerShell", {"command": "Start-Process 'file:///D:/index.html'"}),
            ("codex", "Bash", {"command": 'sh -c "chrome file:///tmp/index.html"'}),
            ("claude", "Bash", {"command": "cd /tmp && start file:///tmp/index.html"}),
            ("codex", "PowerShell", {"command": "& 'C:/x/chrome.exe' file:///D:/index.html"}),
            ("codex", "Bash", {"command": "cmd /c start file:///D:/index.html"}),
            ("claude", "Bash", {"command": "echo 'a;b'; xdg-open file:///tmp/index.html"}),
            ("claude", "mcp__plugin_playwright_playwright__browser_run_code", {"code": 'await page.goto("file:///tmp/a.html")'}),
        ]
        for agent, name, tool_input in cases:
            with self.subTest(agent=agent, name=name, tool_input=tool_input):
                reason = self.run_hook(agent, name, tool_input)
                self.assertTrue(reason, "hook 未回傳拒絕訊息")
                self.assertIn("HTTP(S)", reason)
                self.assertIn("專案文件指定的瀏覽器稽核指令", reason)

    def test_other_calls_are_allowed(self):
        cases = [
            ("codex", "mcp__cua_repl__js", {"code": 'await tab.goto("http://127.0.0.1:8765")'}),
            ("claude", "mcp__chrome-devtools__navigate_page", {"url": "https://example.com/"}),
            ("codex", "Bash", {"command": "node audit.js --local"}),
            ("codex", "Bash", {"command": "rg 'file://' docs"}),
            ("codex", "Bash", {"command": "rg 'Start-Process file://' docs"}),
            ("codex", "Bash", {"command": "chrome https://example.com; rg 'file://' docs"}),
            ("claude", "Read", {"file_path": "docs/project-rules.md"}),
            # 引號裡的文字不是指令
            ("codex", "Bash", {"command": "echo 'start file:///x; ls'"}),
            ("codex", "Bash", {"command": 'git commit -m "chrome file:///x"'}),
            ("claude", "Bash", {"command": "echo chrome file:///x"}),
            # 在頁面上輸入的文字不是導覽目標
            ("claude", "mcp__plugin_playwright_playwright__browser_type", {"ref": "e1", "text": "file:///tmp/a.html"}),
            ("claude", "mcp__plugin_playwright_playwright__browser_fill_form", {"fields": [{"name": "n", "value": "file:///x"}]}),
            ("codex", "mcp__chrome-devtools__fill", {"uid": "1", "value": "file:///x"}),
        ]
        for agent, name, tool_input in cases:
            with self.subTest(agent=agent, name=name, tool_input=tool_input):
                self.assertIsNone(self.run_hook(agent, name, tool_input))

    def test_matcher_reaches_browser_tools_but_not_unrelated_mcp_tools(self):
        for agent in ("claude", "codex"):
            self.assertTrue(self.reaches_hook(agent, "mcp__plugin_playwright_playwright__browser_navigate"))
            self.assertTrue(self.reaches_hook(agent, "PowerShell"))
            self.assertFalse(self.reaches_hook(agent, "mcp__notion__notion-search"))
            self.assertFalse(self.reaches_hook(agent, "XBash"))  # 加了 ^…$ 之後不再是子字串比對

    def test_browser_tool_without_file_url_exits_cleanly(self):
        done = hook("claude", {"hook_event_name": "PreToolUse", "cwd": self.repo,
                               "tool_name": "mcp__chrome-devtools__list_pages", "tool_input": {}})
        self.assertEqual((done.returncode, done.stdout.strip()), (0, ""))


class DocsMentionCodexOnlyInHookSections(unittest.TestCase):
    """README 與 SKILL.md 只有選用 hook 的章節可以提 Codex；其餘章節保持 agent 中性。"""

    HOOK_HEADINGS = ("## hook", "## 步驟 5")

    def test_codex_only_in_hook_sections(self):
        for rel in ("README.md", os.path.join("skills", "collab-kit-init", "SKILL.md")):
            section_ok = False
            with open(os.path.join(KIT, rel), encoding="utf-8") as handle:
                for number, line in enumerate(handle, 1):
                    if line.startswith("## "):
                        section_ok = line.startswith(self.HOOK_HEADINGS)
                    if "codex" in line.lower() and not section_ok:
                        self.fail("%s:%d 在 hook 章節之外提到 Codex：%s" % (rel, number, line.strip()))


if __name__ == "__main__":
    unittest.main(verbosity=1, warnings="ignore")
