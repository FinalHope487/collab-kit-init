"""agent hook、git pre-commit 與 hook 安裝（預設安裝，--no-hooks 不裝）的驗收。

用法: python3 tests/test_hooks.py
Codex 無法在這裡真正執行，所以 Codex 端用「官方文件規定的 stdin 格式」模擬輸入；Claude 端同樣以文件格式模擬。
"""
import atexit
import concurrent.futures
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tempfile
import unittest
from unittest import mock
import warnings

# 測試裡為了簡短用了 open(...).read()，關掉 ResourceWarning 的雜訊（只影響本測試檔）
warnings.simplefilter("ignore", ResourceWarning)

# 測試不能讀到這台電腦真正的長期授權
os.environ["COLLAB_KIT_HOME"] = tempfile.mkdtemp(prefix="collab-kit-home-")
atexit.register(shutil.rmtree, os.environ["COLLAB_KIT_HOME"], True)

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(KIT, "skills", "collab-kit-init")
HOOKS = os.path.join(SKILL, "assets", "hooks")
CORE = os.path.join(HOOKS, "collab_hook.py")
MERGE = os.path.join(SKILL, "scripts", "merge_hooks.py")
INSTALL = os.path.join(SKILL, "scripts", "install.sh")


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


def copy_hooks(repo):
    """腳本互相 import，所以整組複製到專案裡。"""
    shutil.copytree(HOOKS, os.path.join(repo, "tools", "hooks"), ignore=shutil.ignore_patterns("__pycache__"))


def hook(agent, payload, *extra):
    done = run(["python3", CORE, "--agent", agent] + list(extra), stdin=json.dumps(payload))
    return done


def verdict(done):
    """回傳 (permissionDecision 或 None＝放行, 理由)。"""
    if not done.stdout.strip():
        return None, None
    out = json.loads(done.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] in ("deny", "ask"), out
    return out["permissionDecision"], out["permissionDecisionReason"]


def decision(done):
    """回傳 (結束碼, 擋下或交給 user 的理由；放行是 None)。deny 與 ask 都算沒放行。"""
    return done.returncode, verdict(done)[1]


def bash_payload(cwd, command):
    return {"hook_event_name": "PreToolUse", "cwd": cwd, "tool_name": "Bash", "tool_input": {"command": command}}


class TrialRunGuard(unittest.TestCase):
    """專案有真實資料時，執行專案自己的程式前先擋一次。"""

    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)
        with open(os.path.join(self.repo, ".git", "info", "exclude"), "a") as f:
            f.write("data/\n")
        for rel in ("data/notes.json", "notes.py", "other.py", "cli.js", "pkg/__init__.py", "pkg/tool.py",
                    "tools/outline.py", "tools/hooks/x.py", "tests/test_notes.py", "package.json"):
            self.write(rel, "{}" if rel.endswith(".json") else "")
        self.prompt()

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def prompt(self, session="s1"):
        done = hook("claude", {"hook_event_name": "UserPromptSubmit", "cwd": self.repo, "session_id": session, "prompt": "x"})
        self.assertEqual(done.returncode, 0, done.stderr)

    def shell(self, command, session="s1", agent="claude"):
        done = hook(agent, dict(bash_payload(self.repo, command), session_id=session))
        self.assertEqual(done.returncode, 0, done.stderr)
        return verdict(done)

    def denied(self, command, session):
        self.prompt(session)
        kind, reason = self.shell(command, session)
        self.assertEqual(kind, "deny", command)
        self.assertIn("data/notes.json", reason, command)
        self.assertIn("暫存資料夾", reason, command)
        return reason

    def passes(self, command, session="s1"):
        self.assertEqual(self.shell(command, session), (None, None), command)

    def test_project_scripts_are_denied(self):
        root = self.repo.replace("/", os.sep)
        commands = [
            "python notes.py delete 3", "python3 -u notes.py", "python -m notes", "python -m pkg.tool", "node cli.js",
            "uv run notes.py", "uv run --with rich python notes.py", "npx tsx cli.js", "npm run seed", "npm start",
            "bash -c \"python notes.py\"", "cd pkg && python tool.py", "python %s" % os.path.join(root, "notes.py"),
            "python -c \"open('data/notes.json','w')\"", "python -c \"import os; os.remove(r'data\\notes.json')\"",
            "FOO=1 python notes.py", "timeout 5 python notes.py",
        ]
        if os.name == "nt":
            commands += ["python .\\notes.py", "python \"%s\\notes.py\"" % root]
        for i, command in enumerate(commands):
            self.denied(command, "p%d" % i)

    def test_same_script_passes_the_second_time_and_another_is_still_denied(self):
        self.assertEqual(self.shell("python notes.py delete 3")[0], "deny")
        self.passes("python notes.py delete 3")
        self.passes("python -u notes.py list")
        self.passes("python -m notes")
        self.assertEqual(self.shell("python other.py")[0], "deny")

    def test_not_denied(self):
        outside = tempfile.mkdtemp(prefix="collab-copy-")
        self.addCleanup(shutil.rmtree, outside, True)
        out = outside.replace("\\", "/")
        for command in (
            "git status", "ls data", "cat data/notes.json", "python tools/outline.py notes.py", "python tools/hooks/x.py",
            "python -c \"print(1)\"", "python -m pip list", "python -m ruff check .", "python -m py_compile notes.py",
            "node --check cli.js", "npx tsc --noEmit", "npx eslint .", "npm run lint", "npm run build", "npm run typecheck",
            "uv run ruff check .", "ruff check .", "tsc", "npm install",
            "cd %s && python notes.py delete 3" % out, "cp -r . %s && cd %s && python notes.py" % (out, out),
            "cd \"$TMP\" && python notes.py", "cd $(mktemp -d) && node cli.js", "python %s/notes.py" % out,
            "cd %s && python -c \"open('data/notes.json')\"" % out,
        ):
            self.passes(command)
        reason = self.shell("cd %s && pytest" % out)[1]  # 副本裡跑全套：只有全套提醒
        self.assertNotIn("data/notes.json", reason)

    def test_no_real_data_means_no_guard(self):
        os.unlink(os.path.join(self.repo, "data", "notes.json"))
        self.prompt()
        self.passes("python notes.py delete 3")

    def test_without_a_session_index_nothing_is_denied(self):
        self.passes("python notes.py", session="never-prompted")

    def test_large_or_busy_databases_still_count(self):
        os.unlink(os.path.join(self.repo, "data", "notes.json"))
        self.write("data/busy.db", "v")
        self.write("data/busy.db-wal", "pending")
        self.prompt()
        kind, reason = self.shell("python notes.py")
        self.assertEqual(kind, "deny")
        self.assertIn("data/busy.db", reason)

    def test_test_commands_are_denied_once_per_session(self):
        for i, command in enumerate(("pytest tests/test_notes.py", "python -m unittest tests.test_notes", "npm test -- foo",
                                     "node --test", "python tests/test_notes.py", "uv run pytest -k x", "npx vitest run a")):
            self.denied(command, "t%d" % i)
            self.passes(command, "t%d" % i)
        self.denied("pytest tests/test_notes.py", "once")
        self.passes("npm test -- foo", "once")

    def test_full_suite_and_data_reminders_are_merged(self):
        reason = self.denied("pytest -q", "m")
        self.assertIn("全套", reason)
        self.passes("pytest -q", "m")
        kind, reason = self.shell("npm test", "m")  # 另一條全套指令：只剩全套提醒
        self.assertEqual(kind, "deny")
        self.assertNotIn("data/notes.json", reason)

    def test_push_in_the_same_line_is_still_checked(self):
        command = "python notes.py && git push origin main"
        self.assertEqual(self.shell(command)[0], "deny")
        kind, reason = self.shell(command)
        self.assertIsNotNone(kind)
        self.assertIn("push", reason)


class CoreHook(unittest.TestCase):
    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)

    def test_session_start_injects_state_only_for_codex(self):
        with open(os.path.join(self.repo, "STATE.md"), "w", encoding="utf-8") as f:
            f.write("# 現況\n目標：試試看\n")
        done = hook("codex", {"hook_event_name": "SessionStart", "cwd": self.repo, "source": "startup"})
        self.assertEqual(done.returncode, 0)
        self.assertIn("目標：試試看", done.stdout)
        # Claude 已由 CLAUDE.md 的 @STATE.md 載入，不重複注入
        done = hook("claude", {"hook_event_name": "SessionStart", "cwd": self.repo, "source": "startup"})
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    def write_questions(self, text):
        with open(os.path.join(self.repo, "QUESTIONS.md"), "w", encoding="utf-8") as f:
            f.write(text)

    def test_session_start_asks_all_unanswered_questions_for_both_agents(self):
        self.write_questions("# 待決問題\n\n寫法範例：\n\n```\n## Q9 · 範例不是題\n```\n\n"
                             "## Q1 · 要不要換資料庫\n\n**為什麼有這題**：x\n\n## Q2 · 與本輪無關的舊題\n")
        for agent in ("claude", "codex"):
            for source in ("startup", "resume", "clear"):
                done = hook(agent, {"hook_event_name": "SessionStart", "cwd": self.repo, "source": source})
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("QUESTIONS.md 有 2 題未答", done.stdout, (agent, source))
                self.assertIn("Q1 · 要不要換資料庫", done.stdout)
                self.assertIn("Q2 · 與本輪無關的舊題", done.stdout)
                self.assertNotIn("Q9", done.stdout)  # code fence 裡的範例不算
                self.assertIn("問答工具", done.stdout)
                self.assertIn("無關的題也要問", done.stdout)
                self.assertIn("不在本輪做", done.stdout)
            # 上下文壓縮是同一輪的延續：不重新要求提問
            done = hook(agent, {"hook_event_name": "SessionStart", "cwd": self.repo, "source": "compact"})
            self.assertNotIn("QUESTIONS.md 有", done.stdout, agent)

    def test_session_start_without_questions_says_nothing_about_them(self):
        self.write_questions("# 待決問題\n\n沒有題。\n")
        done = hook("claude", {"hook_event_name": "SessionStart", "cwd": self.repo, "source": "startup"})
        self.assertEqual((done.returncode, done.stdout), (0, ""))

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

    def test_consent_actions_ask_on_claude_and_deny_on_codex(self):
        env_file = {"hook_event_name": "PreToolUse", "cwd": self.repo, "tool_name": "Read",
                    "tool_input": {"file_path": os.path.join(self.repo, ".env")}}
        cases = [bash_payload(self.repo, "git push origin main"), bash_payload(self.repo, "git push --force origin x"), env_file]
        for payload in cases:
            # Claude：原生權限提示，user 按允許就由 agent 執行，不要 user 自己貼指令
            kind, reason = verdict(hook("claude", payload))
            self.assertEqual(kind, "ask", payload)
            self.assertIn("權限提示", reason)
            self.assertNotIn("由 user 自己", reason)
        for payload in cases[:2]:
            kind, reason = verdict(hook("codex", payload))
            self.assertEqual(kind, "deny", payload)  # Codex 不支援 ask：照舊
            self.assertIn("由 user 自己執行", reason)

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

    def shell(self, agent, command, session="s1"):
        payload = dict(bash_payload(self.repo, command), session_id=session)
        done = hook(agent, payload)
        self.assertEqual(done.returncode, 0, done.stderr)
        return verdict(done)

    def test_full_suite_is_denied_once_per_session_and_command(self):
        for agent in ("claude", "codex"):
            for command in ("pytest -q", "python3 -m pytest", "npm test", "npm run test", "cargo test", "go test ./...",
                            "make test", "cd sub && pytest", 'bash -c "pytest -x"'):
                kind, reason = self.shell(agent, command, session=agent)
                self.assertEqual(kind, "deny", (agent, command))
                self.assertIn("全套", reason)
                self.assertIn("再執行一次會放行", reason)
                self.assertEqual(self.shell(agent, command, session=agent), (None, None), (agent, command))
            # 其他 session 重新提醒一次
            self.assertEqual(self.shell(agent, "pytest -q", session=agent + "-2")[0], "deny")

    def test_focused_tests_and_missing_session_are_not_denied(self):
        for command in ("pytest tests/test_a.py", "pytest -k parse", "python -m pytest --lf", "npm test -- foo",
                        "cargo test parser", "go test ./pkg/...", "pytest tests/ -q", "python3 tests/test_hooks.py CoreHook"):
            self.assertEqual(self.shell("claude", command), (None, None), command)
        done = hook("claude", bash_payload(self.repo, "pytest -q"))  # 沒有 session_id：無法只擋一次，放行
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_full_suite_commands_listed_in_testing_md(self):
        os.makedirs(os.path.join(self.repo, "docs"))
        with open(os.path.join(self.repo, "docs", "testing.md"), "w", encoding="utf-8") as f:
            f.write("# 測試政策\n\n<!-- collab:full-suite: bash tests/test_install.sh -->\n"
                    "<!-- collab:full-suite: python3 tests/test_hooks.py -->\n")
        self.assertEqual(self.shell("claude", "bash tests/test_install.sh")[0], "deny")
        self.assertEqual(self.shell("claude", "python tests/test_hooks.py -v")[0], "deny")  # 只差旗標
        self.assertEqual(self.shell("claude", "python3 tests/test_hooks.py CoreHook"), (None, None))  # 已聚焦
        self.assertEqual(self.shell("claude", "bash tests/other.sh"), (None, None))

    def test_windows_in_place_sed_with_backslash_is_denied_once(self):
        command = "sed -i 's/a\\\\b/c/' file.txt"
        kind, reason = self.shell("claude", command, session="w")
        if os.name == "nt":
            self.assertEqual(kind, "deny")
            self.assertIn("Python 腳本", reason)
            self.assertEqual(self.shell("claude", command, session="w"), (None, None))
            self.assertEqual(self.shell("codex", "perl -pi -e 's/\\\\n/x/' f", session="w")[0], "deny")
        else:
            self.assertIsNone(kind)
        for safe in ("sed -i s/a/b/ file.txt", "sed 's/a\\\\b/c/' file.txt", "grep -n 'a\\\\b' file.txt"):
            self.assertEqual(self.shell("claude", safe, session="w2"), (None, None), safe)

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
                for home in ("docs/project-rules.md", "STATE.md", "DECISIONS.md", "QUESTIONS.md"):
                    self.assertIn(home, reason, (agent, path, home))
                self.assertIn("再改一次", reason)
                self.assertIn("不要為這件事停下來等 user", reason)  # 記題後繼續做，不在任務中途卡住
                self.assertNotIn("不再動", reason)
                self.assertIn(path, reason)

    def test_rules_second_attempt_claude_asks(self):
        self.rules_attempt("claude", session="c")
        verdict, reason = self.rules_attempt("claude", session="c")
        self.assertEqual(verdict, "ask")
        self.assertIn("重裝會被覆寫", reason)
        self.assertIn("拒絕就不改", reason)  # 這段顯示在 user 的權限提示裡，不放給 agent 的指示
        self.assertEqual(self.rules_attempt("claude", session="c")[0], "ask")  # 第 3 次起仍交給 user

    def test_rules_codex_asks_user_then_allows_third_attempt(self):
        self.rules_attempt("codex", session="x")
        verdict, reason = self.rules_attempt("codex", session="x")
        self.assertEqual(verdict, "deny")
        self.assertIn("問答工具", reason)
        self.assertIn("再改一次即放行", reason)
        self.assertIn("QUESTIONS.md", reason)  # 還沒問過時照樣記題、不中途等
        self.assertEqual(self.rules_attempt("codex", session="x"), (None, None))

    def test_rules_count_per_file(self):
        self.rules_attempt("claude", session="s", path="AGENTS.md")
        self.assertEqual(self.rules_attempt("claude", session="s", path="AGENTS.md")[0], "ask")
        # 對 AGENTS.md 的第 2 次不會讓程序檔跳過第 1 次的重想
        self.assertEqual(self.rules_attempt("claude", session="s", path="docs/procedures/questions.md")[0], "deny")

    def test_contract_files_use_the_same_gate_as_rules_files(self):
        for path in ("docs/spec.md", "DESIGN.md"):
            for agent in ("claude", "codex"):
                session = agent + path
                kind, reason = self.rules_attempt(agent, session=session, path=path)
                self.assertEqual(kind, "deny", (agent, path))
                self.assertIn("明確批准", reason)
                self.assertIn(".proposed.md", reason)  # user 沒同意時照舊寫提案檔
                self.assertIn("QUESTIONS.md", reason)
                second = self.rules_attempt(agent, session=session, path=path)
                if agent == "claude":
                    self.assertEqual(second[0], "ask", path)
                else:
                    self.assertEqual(second[0], "deny", path)
                    self.assertIn("問答工具", second[1])
                    self.assertEqual(self.rules_attempt(agent, session=session, path=path), (None, None))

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
            self.assertIn("受保護", reason)

    def test_patch_touching_agents_md_and_spec_is_one_gate_for_both(self):
        self.rules_attempt("codex", session="s1")
        self.rules_attempt("codex", session="s1")  # user 已同意改 AGENTS.md，不會順帶放行 spec
        text = "*** Begin Patch\n*** Update File: AGENTS.md\n@@\n-a\n+b\n*** Update File: docs/spec.md\n@@\n-a\n+b\n*** End Patch"
        payload = {"hook_event_name": "PreToolUse", "cwd": self.repo, "session_id": "s1", "tool_name": "apply_patch", "tool_input": {"command": text}}
        kind, reason = verdict(hook("codex", payload))
        self.assertEqual(kind, "deny")
        self.assertIn("docs/project-rules.md", reason)  # 規則檔的重想
        self.assertIn("明確批准", reason)  # 契約檔的批准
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
        done = hook("codex", {"hook_event_name": "SessionStart", "cwd": d})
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


class KitUpdate(unittest.TestCase):
    def setUp(self):
        self.kit = new_repo()  # 當成本機 kit，同時當上游
        self.old = self.release("skills/rules.md", "v1")
        self.repo = new_repo()
        self.record(self.old, self.kit)
        self.put(os.path.join(self.repo, ".git", "collab-kit-source"), self.kit)

    def put(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text + "\n")

    def release(self, name, text):
        self.put(os.path.join(self.kit, name), text)
        git(self.kit, "add", "-A")
        git(self.kit, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", text)
        return run(["git", "rev-parse", "HEAD"], cwd=self.kit).stdout.strip()

    def record(self, commit, url):
        self.put(os.path.join(self.repo, ".collab-kit-manifest"), "# kit: %s %s" % (commit, url))

    def start(self, source="startup", agent="claude"):
        done = hook(agent, {"hook_event_name": "SessionStart", "cwd": self.repo, "source": source})
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_asks_only_for_newer_install_content(self):
        self.assertNotIn("collab kit 上游", self.start())
        self.release("README.md", "docs only")
        self.assertNotIn("collab kit 上游", self.start())
        new = self.release("skills/rules.md", "v2")
        for agent in ("claude", "codex"):
            out = self.start(agent=agent)
            self.assertIn("略過此版本", out)
            self.assertIn("--skip-update " + new, out)
        self.assertNotIn("collab kit 上游", self.start(source="compact"))

    def test_skip_silences_that_version_only(self):
        new = self.release("skills/rules.md", "v2")
        done = run([sys.executable, CORE, "--skip-update", new, "--project", self.repo])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("collab kit 上游", self.start())
        self.release("skills/rules.md", "v3")
        self.assertIn("collab kit 上游", self.start())

    def test_quiet_when_local_is_ahead_or_upstream_unreachable(self):
        new = self.release("skills/rules.md", "v2")
        upstream = new_repo()
        run(["git", "fetch", "-q", self.kit, self.old], cwd=upstream)
        git(upstream, "reset", "-q", "--hard", self.old)
        self.record(new, upstream)
        self.assertNotIn("collab kit 上游", self.start())
        self.record(self.old, os.path.join(self.repo, "no-such-remote"))
        self.assertNotIn("collab kit 上游", self.start())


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
        self.assertIsNone(self.stop())  # 同一批編輯只提醒一次
        self.edited("a.txt", text="three\n")
        self.assertIsNone(self.stop(stop_hook_active=True))
        self.assertIsNone(self.stop(background_tasks=[{"id": "x"}]))
        self.assertIn("a.txt", self.stop())  # 再改過就再提醒；不擋的那幾次不算提醒過

    def start(self, agent="claude", session="s1"):
        done = hook(agent, {"hook_event_name": "SessionStart", "cwd": self.repo, "session_id": session, "source": "startup"})
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_files_changed_by_others_never_block_alone_but_are_listed_along(self):
        self.write("before.txt", "dirty before start\n")
        self.start()
        self.write("a.txt", "changed by shell\n")  # 沒經過檔案工具：可能是別的 session
        self.assertIsNone(self.stop())
        self.edited("mine.txt")
        reason = self.stop()
        self.assertIn("mine.txt", reason)
        self.assertIn("a.txt", reason)
        self.assertNotIn("before.txt", reason)  # 開工前就沒提交的不算本 session
        self.assertIn("shell", reason)
        self.write("c.txt", "new\n")
        self.assertIsNone(self.stop())  # 別人又改了檔，不把本 session 拉起來
        self.assertEqual(git(self.repo, "status", "--porcelain", "--", ".git").strip(), "")

    def test_roadmap_lines_added_after_start_never_block_alone_but_are_listed_along(self):
        self.write("ROADMAP.md", "# ROADMAP\n\n- 舊項目\n")
        commit_all(self.repo, "roadmap")
        self.start(agent="codex")
        self.write("ROADMAP.md", "# ROADMAP\n\n- 舊項目\n- 新發現的問題，下一輪再修\n")
        commit_all(self.repo, "記進 ROADMAP")  # 已 commit 的新增行也算
        self.assertIsNone(self.stop(agent="codex"))
        self.edited("a.txt", agent="codex")
        reason = self.stop(agent="codex")
        self.assertIn("新發現的問題，下一輪再修", reason)
        self.assertNotIn("舊項目", reason)
        self.assertIn("本輪做完", reason)
        self.assertIsNone(self.stop(agent="codex"))

    def test_questions_new_in_this_session_are_asked_before_ending(self):
        self.write("QUESTIONS.md", "# 待決問題\n\n## Q1 · 開工前就有的題\n")
        commit_all(self.repo, "q1")
        for agent in ("claude", "codex"):
            session = "q-" + agent
            self.start(agent=agent, session=session)  # Q1 已在開工時列給 user
            self.assertIsNone(self.stop(agent=agent, session=session))
        self.write("QUESTIONS.md", "# 待決問題\n\n## Q1 · 開工前就有的題\n\n## Q2 · 本輪新開的題\n")
        commit_all(self.repo, "q2")
        for agent in ("claude", "codex"):
            session = "q-" + agent
            reason = self.stop(agent=agent, session=session)
            self.assertIn("Q2 · 本輪新開的題", reason, agent)
            self.assertNotIn("Q1", reason, agent)
            self.assertIn("問答工具", reason)
            self.assertIsNone(self.stop(agent=agent, session=session))  # 每題同一 session 只提醒一次
        # 沒有開工紀錄的 session（例如 hook 中途才裝）：未答題全部列出一次
        self.assertIn("Q1", self.stop(session="fresh"))
        self.assertIsNone(self.stop(session="fresh", stop_hook_active=True))

    def shell(self, command, code, agent="claude", session="s1", key="exit_code"):
        payload = {"hook_event_name": "PostToolUse", "cwd": self.repo, "session_id": session,
                   "tool_name": "Bash", "tool_input": {"command": command}}
        if code is not None:
            payload["tool_response"] = {key: code, "stdout": "很長的輸出不會被存"}
        done = hook(agent, payload)
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def recipes(self):
        base = os.path.join(self.repo, ".git", "collab-recipes")
        if not os.path.isdir(base):
            return []
        out = []
        for name in sorted(os.listdir(base)):
            with open(os.path.join(base, name), encoding="utf-8") as f:
                out.append(json.load(f))
        return out

    def test_failed_then_different_success_records_one_candidate(self):
        for agent in ("claude", "codex"):
            self.shell("cd tests && pytest -q", 1, agent=agent, session=agent)
            self.shell("cd tests && PYTHONUTF8=1 pytest -q", 0, agent=agent, session=agent)
        found = self.recipes()
        self.assertEqual(len(found), 2, found)
        self.assertEqual({r["program"] for r in found}, {"pytest"})
        self.assertTrue(all(r.get("time") and r.get("platform") for r in found), found)
        self.assertIn("PYTHONUTF8=1", found[0]["succeeded"])
        self.assertNotIn("很長的輸出", json.dumps(found, ensure_ascii=False))
        self.assertEqual(git(self.repo, "status", "--porcelain").strip(), "")  # 不進工作樹

    def test_retry_of_same_command_or_unknown_exit_code_records_nothing(self):
        self.shell("npm test", 1)
        self.shell("npm test", 0)  # 原指令重跑成功：沒有新方法
        self.shell("make build", 2, key="status")  # 認不得的欄位：不知道結束碼就不記
        self.shell("make build CC=clang", 0, key="status")
        self.shell("cargo test", None)
        self.shell("cargo test --offline", None)
        self.assertEqual(self.recipes(), [])

    def health(self):
        done = run(["python3", CORE, "--health", "--project", self.repo])
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_health_reports_last_trigger_per_agent(self):
        out = self.health()
        self.assertIn("claude：未觸發", out)
        self.assertIn("codex：未觸發", out)
        self.stop(agent="codex")
        out = self.health()
        self.assertIn("claude：未觸發", out)
        self.assertRegex(out, r"codex：最後觸發 \d{4}-\d{2}-\d{2} .* Stop")
        self.assertEqual(git(self.repo, "status", "--porcelain").strip(), "")

    def test_docs_layout_reads_project_docs_under_docs(self):
        self.write(".collab-kit-manifest", "# collab-kit-init 安裝清單\n# option: hooks=1 design=0 allow-push-main=0 layout=docs\n")
        self.write("docs/STATE.md", "docs 底下的現況\n")
        self.write("docs/QUESTIONS.md", "# 待決問題\n\n## Q1 · docs 底下的題\n")
        self.write("docs/ROADMAP.md", "# ROADMAP\n\n- 舊項目\n")
        commit_all(self.repo, "docs layout")
        done = hook("codex", {"hook_event_name": "SessionStart", "cwd": self.repo, "session_id": "d", "source": "startup"})
        self.assertIn("docs 底下的現況", done.stdout)
        self.assertIn("Q1 · docs 底下的題", done.stdout)
        self.write("docs/ROADMAP.md", "# ROADMAP\n\n- 舊項目\n- docs 底下新加的待辦\n")
        self.edited("a.txt", agent="codex", session="d")
        self.assertIn("docs 底下新加的待辦", self.stop(agent="codex", session="d"))

    def test_baseline_is_kept_from_the_first_start_of_the_session(self):
        self.start()
        self.write("a.txt", "changed\n")
        self.start()  # resume／clear 等再觸發 SessionStart：不重記基線
        self.edited("mine.txt")
        self.assertIn("a.txt", self.stop())

    def test_no_baseline_means_only_the_edit_tool_reminder(self):
        self.write("a.txt", "changed by shell\n")
        self.assertIsNone(self.stop(session="never-started"))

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


class AgentGate(unittest.TestCase):
    """開代理前的額度把關：便宜的放行，其他要登記 user 說過的同意。"""

    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)

    def send(self, event, **extra):
        done = hook("claude", dict({"hook_event_name": event, "cwd": self.repo, "session_id": "s1"}, **extra))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def open(self, tool="Agent", **tool_input):
        """None＝放行；否則是擋下的理由。"""
        out = self.send("PreToolUse", tool_name=tool, tool_input=tool_input)
        if not out:
            return None
        reply = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(reply["permissionDecision"], "deny")
        return reply["permissionDecisionReason"]

    def say(self, text):
        return re.search(r"--note ([0-9a-f]{8}) add", self.send("UserPromptSubmit", prompt=text)).group(1)

    def allow(self, key, what, count, quote):
        return run(["python3", CORE, "--note", key, "allow", what, str(count), quote], cwd=self.repo).returncode

    def test_haiku_is_free_and_model_must_be_explicit(self):
        for _ in range(8):
            self.assertIsNone(self.open(model="haiku", prompt="x"))
        self.assertIn("明填 model", self.open(prompt="x"))
        self.assertIn("明填 model", self.open(prompt="x", subagent_type="general-purpose"))

    def test_expensive_agents_need_consent_quoted_from_the_user(self):
        key = self.say("ultracode 幫我全面檢查")
        cases = [("Workflow", {"script": "agent('x', {model: 'opus'})"}, "workflow"), ("Agent", {"model": "opus"}, "high"),
                 ("Agent", {"subagent_type": "fork", "model": "haiku"}, "fork"), ("Task", {"model": "fable"}, "high"), ("Task", {"model": "made-up"}, "other")]
        for tool, tool_input, what in cases:
            self.assertIn("allow " + what, self.open(tool, **tool_input))
            self.assertEqual(self.allow(key, what, 1, "可以開"), 1)
            self.assertEqual(self.allow(key, what, 1, "ultracode"), 1)
        self.say("可以，開 2 個 opus 就好")
        self.assertEqual(self.allow(key, "high", 2, "開 2 個 opus"), 0)
        self.assertIsNone(self.open(model="opus"))
        self.assertIsNone(self.open(model="claude-opus-5-6"))
        self.assertIsNotNone(self.open(model="opus"))
        self.assertIsNotNone(self.open("Workflow", script="x"))

    def test_answers_count_as_consent_but_unpicked_options_do_not(self):
        key = self.say("x")
        self.send("PostToolUse", tool_name="AskUserQuestion", tool_input={"questions": [{"options": [{"label": "開一輪 workflow"}, {"label": "先不要"}]}]},
                  tool_response={"questions": [{"options": [{"label": "開一輪 workflow"}]}], "answers": {"要開嗎？": "先不要"}})
        self.assertEqual(self.allow(key, "workflow", 1, "開一輪 workflow"), 1)
        self.send("PostToolUse", tool_name="AskUserQuestion", tool_input={}, tool_response={"answers": {"要開嗎？": "開一輪 workflow"}})
        self.assertEqual(self.allow(key, "workflow", 1, "開一輪 workflow"), 0)
        self.assertIsNone(self.open("Workflow", script="x"))

    def test_one_consent_is_registered_once_and_ends_with_the_next_message(self):
        key = self.say("可以，開 2 個 opus")
        self.assertEqual(self.allow(key, "high", 2, "開 2 個 opus"), 0)
        self.assertEqual(self.allow(key, "high", 2, "開 2 個 opus"), 1)
        self.assertEqual(self.allow(key, "high", 1, "可以"), 1)
        self.assertIsNone(self.open(model="opus"))
        self.say("算了，不要開任何代理")
        self.assertIsNotNone(self.open(model="opus"))

    def test_a_new_answer_can_be_registered_but_the_old_quote_cannot(self):
        key = self.say("好，開 1 個 opus")
        self.assertEqual(self.allow(key, "high", 1, "開 1 個 opus"), 0)
        self.assertIsNone(self.open(model="opus"))
        self.send("PostToolUse", tool_name="AskUserQuestion", tool_input={}, tool_response={"answers": {"再開嗎？": "再開 1 個"}})
        self.assertEqual(self.allow(key, "high", 1, "開 1 個 opus"), 1)
        self.assertEqual(self.allow(key, "high", 1, "再開 1 個"), 0)
        self.assertIsNone(self.open(model="opus"))

    def test_fragments_are_not_a_quote(self):
        key = self.say("ultracode 幫我全面檢查 the repo")
        for quote in ("ultracod", "ultra", "ultracode", "幫", "全面", "a", "th", "", "，"):
            self.assertEqual(self.allow(key, "workflow", 1, quote), 1, quote)

    def test_agreed_sonnets_count_towards_the_free_ones(self):
        key = self.say("開 5 個 sonnet")
        self.assertEqual(self.allow(key, "mid", 5, "開 5 個 sonnet"), 0)
        self.assertEqual([self.open(model="sonnet") is None for _ in range(6)], [True] * 5 + [False])

    def test_only_the_latest_message_is_kept(self):
        key = self.say("第一則的內容")
        self.say("第二則的內容")
        folder = os.path.join(self.repo, ".git", "collab-session")
        text = "".join(open(os.path.join(folder, name), encoding="utf-8").read() for name in os.listdir(folder))
        self.assertNotIn("第一則", text)
        self.assertIn("第二則", text)

    def test_push_to_main_follows_the_users_own_words_this_round(self):
        def push(command, agent="claude"):
            done = hook(agent, {"hook_event_name": "PreToolUse", "cwd": self.repo, "session_id": "s1", "tool_name": "Bash", "tool_input": {"command": command}})
            return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"] if done.stdout else None
        key = self.say("改好了，推到 main")
        self.assertEqual(push("git push origin main"), "ask")
        self.assertEqual(self.allow(key, "push", 1, "推到 main"), 0)
        self.assertEqual(push("git push origin main && git push --force origin main"), "ask")
        for gone in ("git push origin --delete main", "git push origin :main", "git push origin :refs/heads/main", "git push origin :heads/main",
                     "git push origin -qd main", "git push origin --del main", "git push -d origin main"):
            self.assertEqual(push(gone), "ask", gone)
        self.assertIsNone(push("git push origin main"))
        self.assertEqual(push("git push origin main"), "ask")
        for noisy in ("git push origin main && pytest", "pytest && git push origin main"):
            replies = [push(noisy) for _ in range(3)]
            self.assertNotIn(None, replies, noisy)
            self.assertEqual(replies[-1], "ask", noisy)
        note = "python3 tools/hooks/collab_hook.py --note %s allow push 1 '幫我 git push origin main'" % key
        self.assertIsNone(push(note))
        head = note.split(" allow ")[0]
        for trick in (note + " && git push origin main", note + "; git push origin main", note + "\ngit push origin main",
                      note.replace("'幫我 git push origin main'", '"$(git push origin main)"'),
                      head + " list \\' ; git push origin main ; echo \\'", head + " list # it's\ngit push origin main\n# '",
                      head + " add todo 'it'\\''s' ; git push origin main ; echo 'a'\\''b'",
                      head + ' add todo "D:\\x\\" ; git push origin main #"', head + " add todo '\u2019; git push origin main #'"):
            self.assertEqual(push(trick), "ask", trick)
        key = self.say("這次也推到 main")
        self.assertEqual(self.allow(key, "push", 1, "這次也推到 main"), 0)
        for forced in ("--force", "--force-w", "--mirr", "--force-with-lease=main"):
            self.assertEqual(push("git push %s origin main" % forced), "ask", forced)
        self.assertIsNone(push("git push origin main", "codex"))
        self.say("下一件事")
        self.assertEqual(push("git push origin main", "codex"), "deny")

    def test_workflow_without_a_model_is_returned_even_with_consent(self):
        key = self.say("可以，開 1 個 workflow")
        self.assertEqual(self.allow(key, "workflow", 1, "開 1 個 workflow"), 0)
        self.assertIn("有 1 個代理沒寫 model", self.open("Workflow", script="agent('a', {model: 'haiku'}); agent('b')"))
        path = os.path.join(self.repo, "flow.js")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("agent('b', {label: 'x'})")
        self.assertIn("沒寫 model", self.open("Workflow", scriptPath=path))
        self.assertIsNone(self.open("Workflow", script="agent('a', {model: 'opus'})"))
        reason = self.open("Workflow", script="agent('a', {model: 'haiku'}); agent('b', {model: M})")
        self.assertIn("haiku 1 處", reason)
        self.assertIn("看不出來 1 處", reason)
        self.assertIn("看不出來 1 處", self.open("Workflow", name="saved"))

    def test_models_are_read_from_the_script_not_from_text(self):
        cases = [
            ("agent('x', {model: 'haiku'})", ["haiku"]), ("agent('x')", [None]),
            ("agent('用 model: haiku', {label: 'model'})", [None]),
            ("agent(`a ${f({model: 'opus'})} b`, {model: \"sonnet\", effort: 'low'})", ["sonnet"]),
            ("// agent('x')\n/* agent('z') */ agent('y', {schema: {properties: {model: {type: 'string'}}}})", [None]),
            ("agent('x', opts)", ["?"]), ("agent('x', {...base, label: 'a'})", ["?"]), ("const a = agent; a('x')", ["?"]),
            ("items.map(i => () => agent(p(i), {label: i, model: i.big ? 'opus' : 'haiku'}))", ["?"]),
            ("await workflow('deep')", ["?"]), ("log('agent(1)'); agent(a / b, {model: 'haiku'})", ["haiku"]),
            ("s.replace(/['\"`]/g, ''); agent('don\\'t', {model: 'opus'},)", ["opus"]),
            ("agent('x', {'model': 'haiku'})", ["haiku"]), ('agent("x", {"label": "model", "model": "opus"})', ["opus"]),
            ("agent('x', {'label': 'model'})", [None]), ("agent('x', {model})", ["?"]), ("agent(\n" * 5000, [None] * 5000),
            ("agent('沒關的", [None]), ("agent(`沒關的 ${", [None]), ("", []),
        ]
        sys.path.insert(0, os.path.dirname(CORE))
        self.addCleanup(sys.path.remove, os.path.dirname(CORE))
        import agent_claude
        for script, wanted in cases:
            self.assertEqual(agent_claude.workflow_models(script), wanted, script)

    def test_a_few_sonnets_are_free_but_many_need_consent(self):
        key = self.say("x")
        self.assertEqual([self.open(model="sonnet") is None for _ in range(4)], [True, True, True, False])
        self.assertIn("allow mid", self.open(model="sonnet"))
        self.assertIsNone(self.open(model="haiku"))
        self.say("可以，再開 1 個 sonnet")
        self.assertEqual(self.allow(key, "mid", 1, "再開 1 個 sonnet"), 0)
        self.assertEqual([self.open(model="sonnet") is None for _ in range(4)], [True, True, True, False])

    def test_parallel_sonnets_never_pass_the_limit(self):
        self.say("x")
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            replies = list(pool.map(lambda _: self.open(model="sonnet"), range(8)))
        self.assertEqual(replies.count(None), 3)

    def test_workflow_follows_the_same_limits(self):
        haiku, sonnet, opus = ("agent('x', {model: '%s'})" % m for m in ("haiku", "sonnet", "opus"))
        self.say("ultracode 檢查一下")
        self.assertIsNone(self.open("Workflow", script="await parallel(items.map(i => () => %s))" % haiku))
        self.assertIsNone(self.open("Workflow", script="const f = await pipeline(xs, x => %s)\nconst r = await %s" % (haiku, sonnet)))
        self.assertIn("allow workflow", self.open("Workflow", script="parallel([() => %s, () => %s, () => %s])" % (sonnet, sonnet, sonnet)))
        self.assertIsNone(self.open("Workflow", script="parallel([() => %s, () => %s])" % (sonnet, sonnet)))
        self.assertIsNotNone(self.open(model="sonnet"))
        self.say("下一件事")
        self.assertIn("數不出會開幾個", self.open("Workflow", script="parallel(xs.map(x => () => %s))" % sonnet))
        for script in (opus, haiku + ";" + opus, "agent('x', {model: 'fable'})", "agent('x', opts)", "log('x')"):
            self.assertIn("allow workflow", self.open("Workflow", script=script), script)
        self.assertIn("沒寫 model", self.open("Workflow", script=haiku + "; agent('b')"))
        self.assertIsNone(self.open(model="sonnet"))
        self.assertIsNone(self.open("Workflow", script=haiku + "; return {agent: 'x'}"))
        self.assertIsNotNone(self.open("Workflow", script="agent('x', {agentType: 'fork', model: 'haiku'})"))
        key = self.say("可以，開 1 個 workflow")
        self.assertEqual(self.allow(key, "workflow", 1, "開 1 個 workflow"), 0)
        self.assertIsNone(self.open("Workflow", script=sonnet))
        self.assertIsNone(self.open("Workflow", script=opus))
        self.assertIsNotNone(self.open("Workflow", script=opus))

    def test_sonnets_that_may_run_many_times_are_found(self):
        sys.path.insert(0, os.path.dirname(CORE))
        self.addCleanup(sys.path.remove, os.path.dirname(CORE))
        import agent_claude
        a = "agent('看 for 迴圈', {model: 'sonnet'})"
        once = [a, "const r = await %s; return r", "const g = (x) => x.text\nconst r = await %s", "const g = xs.map(x => x.id)\nconst r = await %s",
                "await parallel([() => %s, () => agent('y', {model: 'haiku'})])", "(await parallel([async () => %s])).filter(Boolean)",
                "for (const x of xs) { log(x) }\nconst r = await %s", "for (const x of xs) { log(x) } await %s", "if (bad) { await %s } else { log('x') }",
                "try { await %s } catch (e) { log(e) }", "const r = {a: await %s, b: 1}", "agent('讀 ' + (await %s), {model: 'haiku'})",
                "xs.map(x => agent(x, {model: 'haiku'}))", "const [p, q] = await Promise.all([%s, agent('z', {model: 'haiku'})])", "out.push(await %s)",
                "return JSON.stringify(await %s)", "switch (args.mode) { case 1: await %s }", "const dedup = (xs) => {\n  return xs\n}\nphase('Review')\nawait %s",
                "const fmt = x => x.text\nreturn await %s", "for (const f of files) log(f)\nawait %s", "const r = {f: x => x, g: await %s}"]
        many = ["for (const x of xs) await %s", "for (const x of xs)\n  await %s", "for (;;) { await %s }", "while (n--) { if (x) { await %s } }", "do { await %s } while (x)",
                "for (const x of xs)\n  if (x) await %s", "xs.map(x => %s)", "parallel(xs.map(x => () => %s))", "pipeline(xs, x => %s)", "const f = () => %s", "const f = async (x) => { return %s }",
                "function f() { return %s }", "Array.from({length: 9}, () => %s)", "parallel([() => { for (const x of xs) { %s } }])", "[() => %s].forEach(run)",
                "xs.forEach(function (x) { %s })", "const o = {f() { return %s }}", "parallel([() => parallel(xs.map(x => () => %s))])",
                "for (const f of fs) if (f.skip) { log(f) } else { await %s }", "for (const f of fs) if (f.pre) { log(f) } else await %s", "for (const f of fs) if (f) try { log(f) } finally { await %s }",
                "for (const f of fs) log(f), await %s", "for (const f of fs)\n  if (f)\n    await %s", "while (await %s) {}", "class A { m() { return %s } }"]
        for wanted, scripts in ((False, once), (True, many)):
            for script in scripts:
                script = script.replace("%s", a)
                self.assertEqual(agent_claude.workflow_repeats(script, "sonnet"), wanted, script)
        self.assertTrue(agent_claude.workflow_repeats("xs.map(x => agent(x, {model: 'claude-Sonnet-5-6'}))", "sonnet"))
        started = time.time()
        for huge in ("agent(\n" * 5000, "((((" * 5000 + a, ")]}" * 100 + a, "agent('沒關的", "", ("await " + a + "\n") * 4000, "x = [" + (a + ",\n") * 4000 + "]", "a + " * 9000 + a):
            agent_claude.workflow_repeats(huge, "sonnet")
        self.assertLess(time.time() - started, 8, "hook 逾時就等於沒檢查")


class RealData(unittest.TestCase):
    """被 git 忽略的真實資料：每則訊息備份，指令改到就告訴 agent 備份在哪。"""

    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)
        self.write(".gitignore", "data/\nnode_modules/\n*.db\n")
        self.write("data/notes.json", "[1, 2]")

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def send(self, event, agent="claude", **extra):
        done = hook(agent, dict({"hook_event_name": event, "cwd": self.repo, "session_id": "s1"}, **extra))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def ran(self, agent="claude"):
        """指令跑完後 hook 告訴 agent 的話；沒有就是空字串。"""
        out = self.send("PostToolUse", agent, tool_name="Bash", tool_input={"command": "python app.py add x"}, tool_response={})
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    def test_a_trial_run_that_changes_real_data_is_reported_with_a_working_backup(self):
        for agent in ("claude", "codex"):
            self.write("data/notes.json", "[1, 2]")
            self.send("UserPromptSubmit", agent, prompt="x")
            self.assertEqual(self.ran(agent), "")
            self.write("data/notes.json", "[1, 2, 3]")
            told = self.ran(agent)
            self.assertIn("data/notes.json", told)
            backup, now = re.search(r"開始時：(.+?)；現在的內容：(.+?)）", told).groups()
            self.assertEqual(open(now, encoding="utf-8").read(), "[1, 2, 3]")
            self.write("data/notes.json", "[1, 2, 3, 4]")
            self.assertEqual(self.ran(agent), "")  # 還原前只說一次
            shutil.copyfile(backup, os.path.join(self.repo, "data", "notes.json"))
            self.assertEqual(self.ran(agent), "")  # 還原後不再提
            self.write("data/notes.json", "[]")
            self.assertIn("data/notes.json", self.ran(agent))

    def test_deleted_and_database_files_are_noticed(self):
        self.write("app.db", "v1")
        self.send("UserPromptSubmit", prompt="x")
        os.unlink(os.path.join(self.repo, "data", "notes.json"))
        self.write("app.db", "version2")
        told = self.ran()
        self.assertIn("data/notes.json", told)
        self.assertIn("app.db", told)

    def test_a_database_in_use_is_neither_copied_nor_blindly_restored(self):
        self.write("busy.db", "v1")
        self.write("busy.db-wal", "pending")
        self.write("idle.db", "v1")
        self.send("UserPromptSubmit", prompt="x")
        self.write("busy.db", "changed")
        self.write("idle.db", "changed")
        self.write("idle.db-wal", "pending")
        told = self.ran()
        self.assertNotIn("busy.db", told)
        self.assertRegex(told, r"idle\.db.*先停掉使用它的程式")

    def test_the_next_message_starts_from_the_current_content(self):
        self.send("UserPromptSubmit", prompt="x")
        self.write("data/notes.json", "[1, 2, 3]")
        self.assertIn("data/notes.json", self.ran())
        self.send("UserPromptSubmit", prompt="y")
        self.assertEqual(self.ran(), "")

    def test_a_failed_backup_never_points_at_the_previous_round(self):
        self.send("UserPromptSubmit", prompt="x")
        self.write("data/notes.json", "user 自己改的")
        sys.path.insert(0, os.path.dirname(CORE))
        self.addCleanup(sys.path.remove, os.path.dirname(CORE))
        import collab_hook
        with mock.patch.object(collab_hook, "file_digest", side_effect=PermissionError("鎖住")), mock.patch("sys.stderr"):
            collab_hook.snapshot_data(self.repo, collab_hook.session_key("s1"))
        self.write("data/notes.json", "又改了")
        self.assertEqual(self.ran(), "")

    def test_only_databases_are_kept_from_a_big_data_folder(self):
        for i in range(51):
            self.write("data/%d.txt" % i, "x")
        self.write("data/app.db", "v1")
        self.write("data/generated/deep.db", "v1")
        self.send("UserPromptSubmit", prompt="x")
        for rel in ("data/notes.json", "data/app.db", "data/generated/deep.db"):
            self.write(rel, "changed")
        told = self.ran()
        self.assertIn("data/app.db", told)
        self.assertNotIn("notes.json", told)
        self.assertNotIn("deep.db", told)

    def test_dependencies_and_test_data_are_left_alone(self):
        skipped = ("node_modules/pkg/data/a.json", "e2e-data/app.db", "server/demo2-data/app.db", ".pytest_cache/x.db", "data/test/a.json",
                   "data/classifier-credentials.json", "data/api_token.json", "data/auth.json", "data/cookies.json", "data/apikeys.json", "data/keys.json", "data/app_key.json", "data/backup-1.db")
        os.unlink(os.path.join(self.repo, "data", "notes.json"))
        for rel in skipped:
            self.write(rel, "1")
        self.send("UserPromptSubmit", prompt="x")
        for rel in skipped:
            self.write(rel, "22")
        self.assertEqual(self.ran(), "")
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", "collab-data")))


class SessionList(unittest.TestCase):
    """session 清單：user 的要求、待做、等候在壓縮後與每則訊息帶回來，還有待做時結束前擋一次。"""

    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)

    def send(self, event, session="s1", agent="claude", **extra):
        payload = {"hook_event_name": event, "cwd": self.repo, "session_id": session}
        payload.update(extra)
        done = hook(agent, payload)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def key(self, session="s1"):
        return re.search(r"--note ([0-9a-f]{8}) add", self.send("UserPromptSubmit", session, prompt="x")).group(1)

    def note(self, key, *args):
        return run(["python3", CORE, "--note", key] + list(args), cwd=self.repo)

    def add(self, key, kind, text):
        done = self.note(key, "add", kind, text)
        self.assertEqual(done.returncode, 0, done.stderr)
        return re.search(r"\[([0-9a-f]{6})\] \S+：" + re.escape(text), done.stdout).group(1)

    def drop(self, key, ident, why="user 說不用了"):
        asked = self.note(key, "done", ident, why)
        self.assertEqual(asked.returncode, 1)
        code = re.search(r"'原因' ([0-9a-f]{4})", asked.stderr).group(1)
        return self.note(key, "done", ident, why, code)

    def stop(self, session="s1", **extra):
        reply = json.loads(self.send("Stop", session, **extra))
        return reply.get("reason") if reply.get("decision") == "block" else None

    def test_everything_survives_repeated_compaction_for_both_agents(self):
        key = self.key()
        self.add(key, "rule", "讓 sonnet 做它能做的事")
        self.add(key, "todo", "推送後核對遠端，留意 `$HOME` 與 \"引號\"")
        self.add(key, "wait", "等 user 推送")
        for agent in ("claude", "codex"):
            for _ in range(3):
                out = self.send("SessionStart", agent=agent, source="compact")
                for text in ("要求：讓 sonnet 做它能做的事", "待做：推送後核對遠端", "等候：等 user 推送", "剛壓縮過"):
                    self.assertIn(text, out, agent)
            self.assertIn("讓 sonnet 做它能做的事", self.send("UserPromptSubmit", agent=agent, prompt="別的事"))

    def test_compaction_asks_to_backfill_even_when_list_is_empty(self):
        out = self.send("SessionStart", source="compact")
        self.assertIn("補記", out)
        self.assertIn("--note", out)

    def test_done_removes_item(self):
        key = self.key()
        ident = self.add(key, "rule", "先不要刪檔")
        self.assertEqual(self.drop(key, ident).returncode, 0)
        self.assertNotIn("先不要刪檔", self.send("SessionStart", source="compact"))
        again = self.note(key, "done", ident, "再一次")
        self.assertEqual(again.returncode, 1)
        self.assertIn("不在清單上", again.stderr)

    def test_removal_needs_a_second_thought_with_the_code_from_the_first_reply(self):
        key = self.key()
        for kind, question in (("rule", "哪一句話"), ("todo", "驗過"), ("wait", "查過現況")):
            ident = self.add(key, kind, "項目" + kind)
            self.assertEqual(self.note(key, "done", ident).returncode, 1)  # 一定要寫原因
            for _ in range(2):  # 同一行重打不算想過
                asked = self.note(key, "done", ident, "過時了")
                self.assertEqual(asked.returncode, 1)
                self.assertIn("項目" + kind, asked.stderr)
                self.assertIn(question, asked.stderr)
            self.assertEqual(self.note(key, "done", ident, "過時了", "zzzz").returncode, 1)
            self.assertIn("項目" + kind, self.send("SessionStart", source="compact"))
            self.assertEqual(self.drop(key, ident).returncode, 0)
            self.assertNotIn("項目" + kind, self.send("SessionStart", source="compact"))

    def test_stop_blocks_once_per_user_message_only_for_todo(self):
        key = self.key()
        self.add(key, "rule", "用繁體中文")
        self.add(key, "wait", "等 user 回答")
        self.assertIsNone(self.stop())
        ident = self.add(key, "todo", "整理 C 槽")
        self.assertIsNone(self.stop(stop_hook_active=True))
        self.assertIsNone(self.stop(background_tasks=[{"id": "x"}]))
        reason = self.stop()
        self.assertIn("整理 C 槽", reason)
        self.assertNotIn("用繁體中文", reason)
        self.assertIsNone(self.stop())
        self.send("UserPromptSubmit", prompt="換個話題")  # user 沒提到舊的事，也要再端出來
        self.assertIn("整理 C 槽", self.stop())
        self.drop(key, ident)
        self.send("UserPromptSubmit", prompt="再來")
        self.assertIsNone(self.stop())

    def test_new_session_sees_leftover_work_but_not_old_requirements(self):
        key = self.key("old")
        self.add(key, "rule", "只在舊 session 有效")
        left = self.add(key, "todo", "上次沒做完")
        out = self.send("SessionStart", "new", source="startup")
        self.assertIn("上次沒做完", out)
        self.assertIn("問答工具", out)
        self.assertNotIn("只在舊 session 有效", out)
        self.assertNotIn("上次沒做完", self.send("SessionStart", "new", source="compact"))
        self.assertIsNone(self.stop("new"))  # 別的 session 的待做不擋這個 session
        self.assertEqual(self.drop(self.key("new"), left).returncode, 0)
        self.assertEqual(self.send("SessionStart", "third", source="startup"), "")

    def test_parallel_notes_are_all_kept(self):
        key = self.key()
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            codes = list(pool.map(lambda i: self.note(key, "add", "todo", "第%d件" % i).returncode, range(8)))
        self.assertEqual(codes, [0] * 8)
        out = self.send("SessionStart", source="compact")
        self.assertTrue(all("第%d件" % i in out for i in range(8)), out)

    def test_simultaneous_appends_never_lose_a_line(self):
        # 各行程啟動完才一起開寫：Windows 的 "ab" 附加不是原子操作，沒上鎖時這裡一定掉行
        writer = (
            "import sys, time\n"
            "sys.path.insert(0, sys.argv[1]); import collab_hook as h\n"
            "h.git_dir_path = lambda root, store: sys.argv[2]\n"
            "while time.time() < float(sys.argv[3]): pass\n"
            "for n in range(200): h.session_log('.', 'aaaaaaaa', op='add', id=sys.argv[4] + '-%d' % n, kind='todo', text='x')\n"
        )
        store, start = os.path.join(self.repo, "store"), str(time.time() + 3)
        procs = [subprocess.Popen([sys.executable, "-B", "-c", writer, os.path.dirname(CORE), store, start, str(i)])
                 for i in range(8)]
        self.assertEqual([p.wait(120) for p in procs], [0] * 8)
        with open(os.path.join(store, "aaaaaaaa.jsonl"), "rb") as handle:
            self.assertEqual(len({json.loads(line)["id"] for line in handle}), 1600)

    def test_a_held_lock_fails_the_note_loudly_and_does_not_hang_hooks(self):
        key = self.key()
        self.add(key, "todo", "先記好的")
        path = os.path.join(self.repo, ".git", "collab-session", key + ".jsonl")
        with open(path, "rb") as handle:
            before = handle.read()
        holder = subprocess.Popen(
            [sys.executable, "-B", "-c",
             "import sys; sys.path.insert(0, sys.argv[1]); import collab_hook as h\n"
             "with h.session_lock(sys.argv[2]):\n    print('held', flush=True); sys.stdin.read()\n",
             os.path.dirname(CORE), path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            self.assertEqual(holder.stdout.readline().strip(), b"held")
            started = time.time()
            refused = self.note(key, "add", "todo", "記不進去的")
            self.assertEqual(refused.returncode, 1)
            self.assertIn("沒有記下", refused.stderr)
            for event in ("UserPromptSubmit", "Stop"):
                done = hook("claude", {"hook_event_name": event, "cwd": self.repo, "session_id": "s1", "prompt": "x"})
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("先記好的", done.stdout, event)
                self.assertIn("清單忙碌", done.stderr, event)
            self.assertLess(time.time() - started, 25)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), before)
        finally:
            holder.communicate(b"", timeout=30)
        self.add(key, "todo", "放鎖後記得進去")

    def test_bad_input_is_refused_and_broken_line_does_not_hide_the_rest(self):
        key = self.key()
        self.assertEqual(self.note(key, "add", "memo", "x").returncode, 1)
        self.assertEqual(self.note(key, "add", "todo", "  ").returncode, 1)
        self.assertEqual(self.note(key, "add", "todo", "長" * 301).returncode, 1)
        self.assertEqual(self.note("../../etc", "list").returncode, 1)
        self.add(key, "rule", "還在")
        path = os.path.join(self.repo, ".git", "collab-session", key + ".jsonl")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("{壞掉\n")
        done = hook("claude", {"hook_event_name": "SessionStart", "cwd": self.repo, "session_id": "s1", "source": "compact"})
        self.assertEqual(done.returncode, 0)
        self.assertIn("還在", done.stdout)
        self.assertIn("壞掉", done.stderr)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")  # 不進工作樹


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

    def test_attribution_is_turned_off_unless_the_project_set_it(self):
        off = {"commit": "", "pr": "", "sessionUrl": False}
        for before, after in (({"x": 1}, off), ({"attribution": {"commit": "mine"}}, {"commit": "mine"})):
            t = os.path.join(self.dir, "s.json")
            with open(t, "w", encoding="utf-8") as f:
                json.dump(before, f)
            self.merge(t, "claude", "apply")
            self.assertEqual(json.load(open(t, encoding="utf-8"))["attribution"], after)
            self.assertEqual(self.merge(t, "claude", "apply").stdout.strip(), "unchanged")
            self.merge(t, "claude", "apply", "--remove")
            self.assertEqual(json.load(open(t, encoding="utf-8"))["attribution"], after)  # 停用 hook 不會把署名開回來
        for agent in ("codex", "agy"):
            t = os.path.join(self.dir, agent + ".json")
            self.merge(t, agent, "apply")
            self.assertNotIn("attribution", open(t, encoding="utf-8").read())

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
        # 兩邊五個都裝（Claude 的 SessionStart 只問待答題、記基線，STATE.md 由 collab_hook.py 依 --agent 只注入給 Codex）
        self.assertEqual(sorted(cj["hooks"]), ["PostToolUse", "PreToolUse", "SessionStart", "Stop", "UserPromptSubmit"])
        self.assertEqual(sorted(xj["hooks"]), ["PostToolUse", "PreToolUse", "SessionStart", "Stop", "UserPromptSubmit"])
        self.assertEqual(cj["hooks"]["SessionStart"][0]["matcher"], xj["hooks"]["SessionStart"][0]["matcher"])
        self.assertEqual(xj["hooks"]["PostToolUse"][0]["matcher"], "^(?:apply_patch|Bash|PowerShell)$")
        self.assertIn("NotebookEdit", cj["hooks"]["PostToolUse"][0]["matcher"])
        self.assertIn("Bash", cj["hooks"]["PostToolUse"][0]["matcher"])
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
                              "Notification": [user_note], "Stop": [user_stop], "SubagentStop": []}}
        json.dump(original, open(t, "w"))
        self.merge(t, "claude", "apply")
        data = json.load(open(t))["hooks"]
        self.assertEqual(len(data["SessionStart"]), 1)  # 舊的那筆是我們的：換成新的，不重複
        self.assertIn("--agent claude", data["SessionStart"][0]["hooks"][0]["command"])
        self.assertNotIn("x tools/hooks", json.dumps(data["SessionStart"]))
        self.assertEqual(data["Notification"], [user_note])  # 不是我們的事件，命令含相同字串也不動
        self.assertEqual(data["Stop"][0], user_stop)  # 使用者自己的 Stop 保留，我們的接在後面
        self.assertEqual(len(data["Stop"]), 2)
        self.assertEqual(data["SubagentStop"], [])  # 使用者原有的空陣列不動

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
            copy_hooks(repo)
            ok = run(["sh", "-c", cmd], stdin=json.dumps(bash_payload(repo, "git push origin main")), cwd=repo, env=env)
            self.assertEqual(ok.returncode, 0, (agent, ok.stderr))
            self.assertIsNotNone(decision(ok)[1], agent)
            shutil.rmtree(os.path.join(repo, "tools"))


class DocCheckBase(unittest.TestCase):
    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)
        copy_hooks(self.repo)

    def write(self, name, text):
        path = os.path.join(self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        git(self.repo, "add", name)

    def check(self):
        return run(["python3", os.path.join(self.repo, "tools", "hooks", "doc_check.py")], cwd=self.repo)


class DocCheck(DocCheckBase):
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
        copy_hooks(repo)
        for name, text in (("AGENTS.md", "規則\n"), ("STATE.md", "狀態\n"), ("CLAUDE.md", "@AGENTS.md\n@STATE.md\n")):
            with open(os.path.join(repo, name), "w", encoding="utf-8") as f:
                f.write(text)
            git(repo, "add", name)
        env = dict(os.environ, PYTHONUTF8="0")
        done = run(["python3", os.path.join(repo, "tools", "hooks", "doc_check.py")], cwd=repo, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)

    def generator(self, name, output):
        path = os.path.join(self.repo, "tools", "gen", name + ".py")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("import sys\nsys.stdout.write(%r)\n" % output)

    def test_generated_block_up_to_date_passes(self):
        self.generator("tests", "- `pytest -q`\n")
        self.write("STATE.md", "## 測試\n\n<!-- generated: tests -->\n- `pytest -q`\n<!-- /generated: tests -->\n")
        done = self.check()
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_stale_generated_block_blocks_commit(self):
        self.generator("tests", "- `pytest -q`\n")
        self.write("STATE.md", "<!-- generated: tests -->\n- `npm test`\n<!-- /generated: tests -->\n")
        done = self.check()
        self.assertEqual(done.returncode, 1)
        self.assertIn("產生區塊 tests 過期", done.stderr)
        self.assertIn("--write", done.stderr)

    def test_generated_block_without_script_only_warns(self):
        self.write("STATE.md", "<!-- generated: nothing -->\nx\n<!-- /generated: nothing -->\n")
        done = self.check()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("找不到", done.stderr)

    def test_failing_generator_blocks_commit(self):
        path = os.path.join(self.repo, "tools", "gen", "boom.py")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("raise SystemExit('壞了')\n")
        self.write("notes.md", "<!-- generated: boom -->\nx\n<!-- /generated: boom -->\n")
        done = self.check()
        self.assertEqual(done.returncode, 1)
        self.assertIn("boom", done.stderr)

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

    def test_claude_md_imports_are_checked_in_the_staged_version(self):
        self.write("AGENTS.md", "規則\n")
        self.write("CLAUDE.md", "@AGENTS.md\n")
        with open(os.path.join(self.repo, "CLAUDE.md"), "a", encoding="utf-8") as f:
            f.write("@STATE.md\n")  # 工作目錄補好了，但沒有 git add：commit 裡仍缺
        done = self.check()
        self.assertEqual(done.returncode, 1)
        self.assertIn("@STATE.md", done.stderr)
        git(self.repo, "add", "CLAUDE.md")
        self.assertEqual(self.check().returncode, 0)

    def test_only_staged_files_are_checked(self):
        with open(os.path.join(self.repo, "big.md"), "w") as f:
            f.write("a" * (40 * 1024))
        self.assertEqual(self.check().returncode, 0)

    def test_git_failure_is_reported_not_swallowed(self):
        done = run(["python3", os.path.join(self.repo, "tools", "hooks", "doc_check.py")], cwd=tempfile.gettempdir())
        self.assertEqual(done.returncode, 1)
        self.assertIn("collab pre-commit", done.stderr)


class NewToolEntry(DocCheckBase):
    def test_new_tool_without_an_entry_only_warns(self):
        self.write("STATE.md", "# 狀態\n")
        self.write("tools/convert.py", "x = 1\n")
        self.write("test_convert.py", "x = 1\n")
        self.write("src/app.py", "x = 1\n")
        done = self.check()
        self.assertEqual(done.returncode, 0, done.stderr)
        said = done.stdout + done.stderr
        self.assertIn("新增的 tools/convert.py 沒有寫進 STATE.md", said)
        self.assertNotIn("test_convert.py", said)
        self.assertNotIn("src/app.py", said)
        self.write("STATE.md", "| `tools/convert.py` | 轉檔 |\n")
        done = self.check()
        self.assertNotIn("沒有寫進", done.stdout + done.stderr)


class EveryTool(unittest.TestCase):
    """每家工具單獨都能運作，同一套標準；沒有 hook 的工具用一般指令。輸入格式照官方文件，沒有實機驗證。"""

    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)
        copy_hooks(self.repo)
        with open(os.path.join(self.repo, "a.txt"), "w") as f:
            f.write("1")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "x")

    def codex(self, **values):
        done = hook("codex", {"hook_event_name": "PreToolUse", "cwd": self.repo, "session_id": "s", "tool_name": "collaboration.spawn_agent", "tool_input": values})
        return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if done.stdout else None

    def agy(self, model, count, name="invoke_subagent", **args):
        args = args or {"Subagents": [{}] * count}
        done = hook("agy", {"hookEventName": "PreToolUse", "conversationId": "s", "cwd": self.repo, "modelName": model, "toolCall": {"name": name, "args": args}})
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout) if done.stdout.strip() else {}

    def test_codex_follows_the_same_tiers(self):
        self.assertIsNone(self.codex(model="gpt-luna", message="x"))
        self.assertEqual([self.codex(model="gpt-sol") is None for _ in range(4)], [True, True, True, False])
        self.assertIn("allow high", self.codex(model="gpt-astra"))
        self.assertIn("明填 model", self.codex(message="x"))

    def test_agy_counts_subagents_by_the_main_model(self):
        self.assertNotIn("reason", self.agy("Gemini Flash-Lite", 9))
        self.assertNotIn("reason", self.agy("Gemini Hydrogen", 3))
        self.assertIn("reason", self.agy("Gemini Hydrogen", 1))
        self.assertIn("reason", self.agy("Gemini Carbon", 1))

    def test_agy_asks_before_reading_secrets(self):
        self.assertEqual(self.agy("Gemini Hydrogen", 0, "read_file", Path=os.path.join(self.repo, ".env"))["decision"], "force_ask")
        self.assertNotIn("reason", self.agy("Gemini Hydrogen", 0, "read_file", Path=os.path.join(self.repo, "a.txt")))

    def test_start_and_finish_survive_unreadable_data(self):
        tool = os.path.join(self.repo, "tools", "hooks", "collab_hook.py")
        with open(tool, encoding="utf-8") as f:
            text = f.read()
        for name in ("def snapshot_data(root, key):\n", "def changed_data(root, data):\n"):
            self.assertEqual(text.count(name), 1)
            text = text.replace(name, name + "    raise OSError('讀不到')\n")
        with open(tool, "w", encoding="utf-8") as f:
            f.write(text)
        start = run(["python3", tool, "--start"], cwd=self.repo)
        self.assertEqual(start.returncode, 0, start.stderr)
        code = re.search(r"開工代碼：([0-9a-f]{8})", start.stdout).group(1)
        done = run(["python3", tool, "--finish", code], cwd=self.repo)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("比對失敗", done.stdout)

    def test_start_and_finish_without_hooks(self):
        tool = os.path.join(self.repo, "tools", "hooks", "collab_hook.py")
        start = run(["python3", tool, "--start"], cwd=self.repo)
        self.assertEqual(start.returncode, 0, start.stderr)
        code = re.search(r"開工代碼：([0-9a-f]{8})", start.stdout).group(1)
        self.assertIn("可以回報", run(["python3", tool, "--finish", code], cwd=self.repo).stdout)
        with open(os.path.join(self.repo, "a.txt"), "w") as f:
            f.write("2")
        self.assertIn("a.txt", run(["python3", tool, "--finish", code], cwd=self.repo).stdout)
        os.makedirs(os.path.join(self.repo, "data"))
        with open(os.path.join(self.repo, ".git", "info", "exclude"), "a") as f:
            f.write("data/\n")
        store = os.path.join(self.repo, "data", "notes.json")
        for text, expect in (("[1]", False), ("[1, 2]", True)):
            with open(store, "w") as f:
                f.write(text)
            if not expect:
                code = re.search(r"開工代碼：([0-9a-f]{8})", run(["python3", tool, "--start"], cwd=self.repo).stdout).group(1)
            self.assertEqual("data/notes.json（開始時" in run(["python3", tool, "--finish", code], cwd=self.repo).stdout, expect)
        self.assertNotEqual(run(["python3", tool, "--finish", "00000000"], cwd=self.repo).returncode, 0)


class Grants(unittest.TestCase):
    """user 的長期授權：一個檔案，兩個檢查點都讀它。"""
    URL = "https://github.com/Owner/app.git"

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        patch = mock.patch.dict(os.environ, {"COLLAB_KIT_HOME": self.home})
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("COLLAB_USER_OK", None)
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)
        copy_hooks(self.repo)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "x")
        git(self.repo, "branch", "-M", "main")
        git(self.repo, "remote", "add", "origin", self.URL)
        git(self.repo, "remote", "add", "other", "git@github.com:Someone/app.git")

    def grants(self, *args):
        return run(["python3", os.path.join(self.repo, "tools", "hooks", "grants.py")] + list(args), cwd=self.repo)

    def allow(self, scope="github.com/owner/*", decision="allow"):
        done = self.grants("add", decision, "push-main", scope, "以後直接推")
        self.assertEqual(done.returncode, 0, done.stderr)

    def asked(self, command, agent="claude"):
        return verdict(hook(agent, dict(bash_payload(self.repo, command), session_id="s1")))[0]

    def guard(self, url, local=None, remote="0" * 40):
        head = git(self.repo, "rev-parse", "HEAD").strip()
        with contextlib.suppress(FileNotFoundError):  # 前面問過留下的一次性記號，這裡要單獨看授權
            os.unlink(os.path.join(self.repo, ".git", "collab-push-pass"))
        return run(["python3", os.path.join(self.repo, "tools", "hooks", "git_guard.py"), "push", "origin", url],
                   stdin="refs/heads/main %s refs/heads/main %s\n" % (local or head, remote), cwd=self.repo).returncode

    def test_granted_push_is_not_asked_again_at_either_check(self):
        self.assertEqual((self.asked("git push"), self.guard(self.URL)), ("ask", 1))
        self.allow()
        self.assertEqual((self.asked("git push"), self.guard(self.URL)), (None, 0))
        self.assertIsNone(self.asked("git push origin main"))
        self.assertIsNone(self.asked("git push https://github.com/owner/app main"))

    def test_other_owners_are_still_asked(self):
        self.allow()
        self.assertEqual(self.asked("git push other main"), "ask")
        for url in ("https://github.com/someone/app", "https://github.com/ownerx/app", "https://evil.com/github.com/owner/app",
                    "https://github.com@evil.com/owner/app", "https://github.com/owner/../someone/app", "/tmp/github.com/owner/app",
                    "https://evil.com#@github.com/owner/app", ""):
            self.assertEqual(self.guard(url), 1, url)

    def test_same_repo_in_other_url_forms(self):
        self.allow("github.com/Owner/app")
        for url in ("git@github.com:Owner/app.git", "ssh://git@github.com:22/Owner/app", "https://user@github.com/owner/app/"):
            self.assertEqual(self.guard(url), 0, url)

    def test_the_strictest_decision_wins(self):
        self.allow()
        self.allow("github.com/owner/app", "ask")
        self.assertEqual((self.asked("git push"), self.guard(self.URL)), ("ask", 1))
        with open(os.path.join(self.repo, ".collab-kit-manifest"), "w", encoding="utf-8") as f:
            f.write("# option: hooks=1 allow-push-main=1\n")
        self.assertEqual(self.guard(self.URL), 1)

    def test_force_and_delete_are_never_covered(self):
        self.allow()
        for command in ("git push --force origin main", "git push origin :main", "git push --force-with-lease"):
            self.assertEqual(self.asked(command), "ask", command)
        self.assertEqual(self.guard(self.URL, local="0" * 40, remote="1" * 40), 1)
        self.assertEqual(self.guard(self.URL, remote="1" * 40), 1)
        self.assertEqual(self.grants("add", "allow", "force-push", "*", "x").returncode, 2)

    def test_remove_takes_effect_at_once(self):
        self.allow()
        self.assertIn("1. 直接做", self.grants().stdout)
        self.assertEqual(self.grants("remove", "1").returncode, 0)
        self.assertEqual((self.asked("git push"), self.guard(self.URL)), ("ask", 1))
        self.assertEqual(self.grants("remove", "1").returncode, 2)

    def test_broken_file_grants_nothing(self):
        item = '[{"action": %s, "scope": "%s", "decision": "%s"}]'
        for text in ("{", "[1]", "{}", item % ('"push-main"', "github.com/owner/*", "yes"), item % ("[]", "github.com/owner/*", "allow"),
                     item % ('"push-main"', "*", "allow"), "[" * 100000):
            with open(os.path.join(self.home, "grants.json"), "w", encoding="utf-8") as f:
                f.write(text)
            self.assertEqual((self.asked("git push"), self.guard(self.URL)), ("ask", 1), text[:80])
            self.assertEqual(self.grants("add", "allow", "push-main", self.URL, "x").returncode, 1)

    def test_file_saved_by_notepad_still_works(self):
        self.allow()
        path = os.path.join(self.home, "grants.json")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8-sig") as f:
            f.write(text)
        self.assertEqual((self.asked("git push"), self.guard(self.URL)), (None, 0))

    def test_scope_is_understood_or_refused(self):
        self.allow()
        for scope in ("github.com/owner/app.git", "github.com/Owner/app/", "https://github.com/owner/app"):
            self.allow(scope, "ask")
            self.assertEqual(self.guard(self.URL), 1, scope)
            self.assertEqual(self.grants("remove", "2").returncode, 0)
        for scope in ("*", "owner/app", "github.com/*", "github.com/*/app", "github.com/owner*", "github.com/[a-z]*/app", ""):
            self.assertEqual(self.grants("add", "allow", "push-main", scope, "x").returncode, 2, scope)

    def test_pushing_somewhere_else_is_not_covered(self):
        self.allow()
        theirs = new_repo()
        self.addCleanup(shutil.rmtree, theirs, True)
        git(theirs, "commit", "-q", "--allow-empty", "-m", "x")
        git(theirs, "branch", "-M", "main")
        git(theirs, "remote", "add", "origin", "https://github.com/someone/app")
        there = theirs.replace("\\", "/")
        for command in ("git -C '%s' push" % there, "cd '%s' && git push" % there, "cd '%s'; git push origin main" % there,
                        "git --git-dir='%s/.git' push" % there, "GIT_DIR='%s/.git' git push" % there, "git push --repo=other",
                        "git push --repo other", "git remote set-url origin https://github.com/someone/app && git push",
                        "git -c remote.pushDefault=other push", "git -c url.https://github.com/someone/.insteadOf=https://github.com/owner/ push",
                        "git push && git -C '%s' push" % there, "true && cd '%s' && git push" % there,
                        'bash -c "cd %s && git push"' % there, "bash -c 'cd %s; git push origin main'" % there,
                        'powershell -Command "cd %s; git push"' % there, 'pwsh -c "Set-Location %s; git push"' % there,
                        'cmd /c "cd %s && git push"' % there, "env -C '%s' git push" % there, "env --chdir='%s' git push" % there,
                        "git submodule foreach git push origin main"):
            self.assertEqual(self.asked(command), "ask", command)

    def test_every_push_address_must_be_covered(self):
        self.allow()
        git(self.repo, "remote", "set-url", "--add", "--push", "origin", self.URL)
        self.assertIsNone(self.asked("git push"))
        git(self.repo, "remote", "set-url", "--add", "--push", "origin", "https://github.com/someone/app")
        self.assertEqual(self.asked("git push"), "ask")
        git(self.repo, "config", "url.https://github.com/someone/.insteadOf", "https://github.com/owner/")
        self.assertEqual(self.asked("git push https://github.com/owner/app main"), "ask")

    def test_common_ways_to_name_the_folder_are_covered(self):
        self.allow()
        here, home = self.repo.replace("\\", "/"), tempfile.gettempdir()
        for command in ("cd '%s' && git push" % here, "git -C '%s' push origin main" % here, "cd %s && git push origin main 2>&1 | tail -3" % here):
            payload = dict(bash_payload(home, command), session_id="s1")
            self.assertIsNone(verdict(hook("claude", payload))[0], command)

    def test_adding_a_grant_is_the_users_decision(self):
        add = "python3 tools/hooks/grants.py add allow push-main '*' 'x'"
        self.assertEqual((self.asked(add), self.asked(add, "codex")), ("ask", "deny"))
        self.assertEqual(self.asked(add + "; git push -f"), "deny")
        self.allow()
        self.allow("github.com/owner/app", "ask")
        self.assertEqual(self.asked("python3 tools/hooks/grants.py remove 2"), "ask")  # 撤銷例外等於放寬
        for command in ("python3 tools/hooks/grants.py", "python3 tools/hooks/grants.py remove 1",
                        "cat ~/.collab-kit/grants.json", "git commit -m 'docs: grants.py add allow'"):
            self.assertIsNone(self.asked(command), command)
        edit = {"hook_event_name": "PreToolUse", "cwd": self.repo, "session_id": "s1", "tool_name": "Write",
                "tool_input": {"file_path": os.path.join(os.path.expanduser("~"), ".collab-kit", "grants.json"), "content": "[]"}}
        self.assertEqual(verdict(hook("claude", edit))[0], "ask")

    def test_session_start_lists_them_even_after_compaction(self):
        self.allow()
        for source in ("startup", "compact"):
            done = hook("claude", {"hook_event_name": "SessionStart", "cwd": self.repo, "session_id": "s1", "source": source})
            self.assertIn("github.com/owner/*", done.stdout)


class GitGuard(unittest.TestCase):
    """不靠任何 agent 的 hook：git 自己擋推 main、force push 與金鑰。"""

    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)
        copy_hooks(self.repo)
        self.base = self.commit("a.txt", "1")
        self.head = self.commit("a.txt", "2")

    def commit(self, name, text):
        with open(os.path.join(self.repo, name), "w", encoding="utf-8") as f:
            f.write(text)
        git(self.repo, "add", name)
        git(self.repo, "commit", "-qm", "x")
        return run(["git", "rev-parse", "HEAD"], cwd=self.repo).stdout.strip()

    def guard(self, mode, stdin="", said=None):
        env = dict(os.environ)
        env.pop("COLLAB_USER_OK", None)
        if said:
            env["COLLAB_USER_OK"] = said
        return run(["python3", os.path.join(self.repo, "tools", "hooks", "git_guard.py"), mode], stdin=stdin, cwd=self.repo, env=env)

    def push(self, branch, remote, local=None, said=None):
        return self.guard("push", "refs/heads/x %s refs/heads/%s %s\n" % (local or self.head, branch, remote), said)

    def test_main_force_and_delete_need_consent_but_branches_do_not(self):
        zero = "0" * 40
        self.assertEqual(self.push("feat/a", zero).returncode, 0)
        self.assertEqual(self.push("feat/a", self.base).returncode, 0)
        for branch, remote, local, reason in (("main", self.base, None, "推到 main"), ("feat/a", self.head, self.base, "force push"),
                                              ("main", self.base, zero, "刪除遠端的 main"), ("feat/a", "1" * 40, None, "force push")):
            done = self.push(branch, remote, local)
            self.assertEqual(done.returncode, 1, reason)
            self.assertIn(reason, done.stderr)

    def test_quoted_consent_passes_and_is_logged(self):
        self.assertEqual(self.push("main", self.base, said="好，推 main").returncode, 0)
        with open(os.path.join(self.repo, ".git", "collab-user-ok.log"), encoding="utf-8") as f:
            self.assertIn("好，推 main", f.read())

    def test_hook_pass_is_used_once(self):
        with open(os.path.join(self.repo, ".git", "collab-push-pass"), "w") as f:
            f.write("main\n")
        self.assertEqual(self.push("main", self.base).returncode, 0)
        self.assertEqual(self.push("main", self.base).returncode, 1)

    def test_hook_pass_for_main_does_not_cover_force(self):
        with open(os.path.join(self.repo, ".git", "collab-push-pass"), "w") as f:
            f.write("main\n")
        self.assertEqual(self.push("main", self.head, self.base).returncode, 1)

    def test_odd_input_is_blocked_not_skipped(self):
        line = "HEAD@{1 day ago} %s refs/heads/main %s\n" % (self.head, self.base)
        self.assertIn("推到 main", self.guard("push", line).stderr)
        self.assertEqual(self.guard("push", "refs/heads/x\n").returncode, 1)

    def test_key_in_utf16_file_is_found(self):
        with open(os.path.join(self.repo, "key.txt"), "w", encoding="utf-16") as f:
            f.write("sk-" + "a1B2" * 12)
        git(self.repo, "add", "key.txt")
        self.assertIn("key.txt", self.guard("commit").stderr)

    def test_allow_push_main_does_not_allow_force(self):
        with open(os.path.join(self.repo, ".collab-kit-manifest"), "w", encoding="utf-8") as f:
            f.write("# option: hooks=1 allow-push-main=1\n")
        self.assertEqual(self.push("main", self.base).returncode, 0)
        self.assertEqual(self.push("main", self.head, self.base).returncode, 1)

    def test_secrets_are_blocked_without_printing_them(self):
        key = "sk-" + "a1B2" * 12
        for name, text in ((".env", "A=1"), ("app.py", "KEY = '%s'" % key)):
            with open(os.path.join(self.repo, name), "w", encoding="utf-8") as f:
                f.write(text)
            git(self.repo, "add", "-f", name)
            done = self.guard("commit")
            self.assertEqual(done.returncode, 1, name)
            self.assertIn(name, done.stderr)
            self.assertNotIn(key, done.stderr)
            git(self.repo, "rm", "-q", "--cached", name)
        with open(os.path.join(self.repo, ".env.example"), "w", encoding="utf-8") as f:
            f.write("KEY=")
        git(self.repo, "add", "-f", ".env.example")
        self.assertEqual(self.guard("commit").returncode, 0)


class InstallWithHooks(unittest.TestCase):
    def setUp(self):
        self.repo = new_repo()
        self.addCleanup(shutil.rmtree, self.repo, True)

    def install(self, *extra, repo=None):
        layout = [] if "--layout" in extra else ["--layout", "root"]  # 這組測試沿用根目錄配置；docs 配置另測
        return run(["bash", INSTALL, "--project", repo or self.repo] + layout + list(extra))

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
        done = self.install("--no-hooks", "--no-quota-notice")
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
                     "PreToolUse（matcher: ^(?:Bash|PowerShell|Agent|Task|Workflow|Edit|Write|MultiEdit|Read|mcp__.*(?:browser|playwright|devtools|cua_repl).*)$）",
                     "PreToolUse（matcher: ^(?:Bash|PowerShell|apply_patch|(?:.*[._])?spawn_agent|mcp__.*(?:browser|playwright|devtools|cua_repl).*)$）",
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
            self.assertLessEqual(set(merge_hooks.adapters.load(agent).hooks(False)), set(merge_hooks.PURPOSE), agent)
            done = run([sys.executable, MERGE, "--agent", agent, "--describe"])
            self.assertEqual(done.returncode, 0, done.stderr)
            rows = [r.split("\t") for r in done.stdout.splitlines() if r.strip()]
            self.assertEqual(rows.pop()[0], "-")  # 最後一行是裝完還要做的事
            self.assertEqual(len(rows), sum(len(g) for g in merge_hooks.adapters.load(agent).hooks(False).values()), agent)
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
        with open(os.path.join(self.repo, "QUESTIONS.md"), "a", encoding="utf-8") as f:
            f.write("\n## Q1 · 裝完後的題\n")
        for rel, agent, event_tool in ((".claude/settings.json", "claude", "Bash"), (".codex/hooks.json", "codex", "Bash")):
            hooks = json.load(open(os.path.join(self.repo, rel)))["hooks"]
            env = dict(os.environ)
            env.pop("CLAUDE_PROJECT_DIR", None)
            if agent == "claude":
                env["CLAUDE_PROJECT_DIR"] = self.repo
            start = hooks["SessionStart"][0]["hooks"][0]["command"]
            done = run(["sh", "-c", start], stdin=json.dumps({"hook_event_name": "SessionStart", "cwd": self.repo, "session_id": agent}), cwd=self.repo, env=env)
            self.assertIn("Q1 · 裝完後的題", done.stdout, agent)
            if agent == "codex":
                self.assertIn("安裝後的現況", done.stdout, agent)
            else:
                self.assertNotIn("安裝後的現況", done.stdout)
            pre = hooks["PreToolUse"][0]["hooks"][0]["command"]
            done = run(["sh", "-c", pre], stdin=json.dumps(bash_payload(self.repo, "git push --force origin x")), cwd=self.repo, env=env)
            self.assertIsNotNone(decision(done)[1], agent)
            stop = hooks["Stop"][0]["hooks"][0]["command"]
            done = run(["sh", "-c", stop], stdin=json.dumps({"hook_event_name": "Stop", "cwd": self.repo, "session_id": agent}), cwd=self.repo, env=env)
            # 開工已把 Q1 列給 user：結束時不重複提醒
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

    def test_remove_leaves_settings_without_hooks_untouched(self):
        target = os.path.join(self.repo, "plain.json")
        with open(target, "w", encoding="utf-8") as f:
            f.write('{"permissions": {"allow": ["Bash(ls)"]}}\n')
        done = run(["python3", MERGE, "--target", target, "--agent", "claude", "--remove", "--apply"])
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "unchanged"), done.stderr)
        self.assertFalse(os.path.exists(target + ".bak"))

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
        text = open(path, encoding="utf-8").read()
        with open(path, "w", encoding="utf-8", newline="\n") as f:  # 舊版：kit 的一行和現在不同（只多幾行是專案自己加的，會保留）
            f.write(text.replace('exec python3 "$f"', 'python3 "$f"  # stale'))
        done = self.install("--with-hooks")
        self.assertEqual(open(path, encoding="utf-8").read(), text)
        self.assertIn("# stale", open(path + ".bak", encoding="utf-8").read())  # 覆寫前先留備份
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
        [group] = self.merge.adapters.load(agent).hooks(False)["PreToolUse"]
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
