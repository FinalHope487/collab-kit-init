#!/usr/bin/env python3
"""collab-kit-init 的 agent hook 共用核心，Claude Code 與 Codex 共用同一份。

用法（由 hook 設定呼叫，從 stdin 讀 JSON）：
    collab_hook.py --agent claude|codex [--allow-push-main]

事件：
  SessionStart  把專案根目錄的 STATE.md 以純文字 stdout 注入上下文（只裝給 Codex；
                Claude 已經由 CLAUDE.md 的 @STATE.md 載入，再注入是重複）。
                STATE.md 超過 6 KiB，或〈目標〉〈下一步〉缺少、重複、空白時，注入內容後附上警告
  PostToolUse   檔案工具（Claude 的 Edit／Write／MultiEdit／NotebookEdit、Codex 的 apply_patch）改過的路徑
                記進 git 目錄（`git rev-parse --git-path collab-close-round`），不寫工作樹
  Stop          本 session 用檔案工具改過、還沒 commit 的檔還在，就擋一次結束回合，提醒照
                docs/procedures/close-round.md 收尾。只提醒，不 commit、不 push。
                stop_hook_active（已續跑過一次）或 background_tasks（只是暫停等背景工作）時不擋
  PreToolUse    - Bash：只擋 git push 到 main / master／預設分支（--allow-push-main 時略過）與 force push
                - 檔案工具（Claude 的 Edit／Write／Read、Codex 的 apply_patch）：
                  擋改 docs/spec.md，以及碰 .env 與金鑰、憑證類檔案
                - 規則檔（AGENTS.md、docs/procedures/*.md）分兩步，同一 session、同一組檔各自計數：
                  第 1 次 deny，要 agent 想想該不該放別處（docs/project-rules.md、STATE.md、DECISIONS.md，
                  或寫進 QUESTIONS.md 等 user 決定回提 kit）；第 2 次起 Claude 回 ask 由 user 在權限提示決定；
                  Codex 不支援 ask，第 2 次 deny 並要 agent 用問答工具問 user，第 3 次起放行（user 已同意）。
                  理由都附「user 沒回答就把預計改動記進 ROADMAP.md，這一輪不再動文檔」。
                  次數記在 git 目錄（`git rev-parse --git-path collab-rules-edit`）；讀寫失敗或紀錄壞掉一律退回 deny。
                  Bash 改規則檔不偵測（不猜 Bash）

刻意不做的事：不用正規表示式去猜 Bash 指令會不會改檔或讀密鑰檔。那種偵測又誤擋又漏擋，
而且 hook 本來就不是強制邊界；受保護的檔案只看檔案工具的路徑。

只輸出兩邊共同支援的合約：阻擋用 hookSpecificOutput.permissionDecision = "deny"（例外：Claude 改規則檔第 2 次起用 "ask"）。
Codex 不支援 "ask"（回 ask 會讓工具照樣執行），所以一律 deny，理由裡寫明
「請用內建問答工具問 user，user 同意後由 user 自己執行」。

hook 只是護欄，不是強制邊界：兩邊的文件都說明 hook 逾時或出錯時工具會照常執行。
本腳本出錯一律以結束碼 1 加 stderr 說明收場（兩邊都視為非阻擋錯誤、會顯示出來），
絕不使用結束碼 2：兩邊都把 2 當成「阻擋」，腳本缺檔或壞掉不能變成整個工作被擋死。
"""
import hashlib
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import collab_adapters as adapters  # noqa: E402

AGENTS = ("claude", "codex")
STATE_MAX_CHARS = 9000  # Claude 的 additionalContext 上限是 10,000 字元，留一點餘裕
STATE_MAX_BYTES = 6144  # 規則檔〈撰寫文件〉的 STATE.md 上限；doc_check.py 在 commit 時同樣檢查
STATE_SECTIONS = ("目標", "下一步")
STORE = "collab-close-round"  # 收尾提醒的紀錄放在 git 目錄下，不進工作樹
NO_FILE = "0" * 40  # git log --raw 表示「檔案已刪除」的 blob
SHOWN = 20
REMINDER = (
    "這些檔案你改過但還沒 commit：{files}。照 docs/procedures/close-round.md 收尾。"
    "如果是驗證沒過、工作未完成、user 明確要求不 commit 或含密鑰檔而不能 commit，在回報寫明原因。"
)

REASON_PUSH_MAIN = (
    "需 user 同意：push 到 main / master 或預設分支（規則檔〈必須先問 user〉）。"
    "請用內建問答工具向 user 確認；user 同意後，由 user 自己執行這條指令。"
)
REASON_FORCE = (
    "需 user 同意：force push（規則檔〈必須先問 user〉）。"
    "請用內建問答工具向 user 確認；user 同意後，由 user 自己執行這條指令。"
)
REASON_SECRET = (
    "需 user 同意：讀取、寫入或提交 .env、金鑰、憑證類檔案（規則檔〈必須先問 user〉）。"
    "請用內建問答工具向 user 確認；user 同意後，由 user 自己處理。"
)
REASON_KIT = (
    "{path} 由 kit 擁有，每次安裝整份覆寫，不要直接改。"
    "專案專屬的規則寫進 docs/project-rules.md；要改規則檔本身，請 user 修改 kit 後重裝。"
)
NO_ANSWER = (
    "user 沒回答時，把預計改什麼、要改到哪個檔寫進 ROADMAP.md〈待辦項目〉，之後這一輪不再動任何文檔。"
)
REASON_RULES_FIRST = (
    "{path} 由 kit 擁有，每次重裝整份覆寫。先想想這段內容有沒有更適合的地方："
    "本專案專屬的規則、授權、指令寫進 docs/project-rules.md；現況約束寫進 STATE.md；"
    "決定寫進 DECISIONS.md；若認為是各專案都適用的改進，寫進 QUESTIONS.md 等 user 決定是否回提 kit。"
    "確認非改 {path} 不可，再試一次會交給 user 決定。" + NO_ANSWER
)
REASON_RULES_ASK = (
    "要改 kit 擁有的 {path}，重裝會被覆寫。agent 已被提醒改放 docs/project-rules.md 等處，仍要改。"
    + NO_ANSWER
)
REASON_RULES_CODEX = (
    "要改 kit 擁有的 {path}，重裝會被覆寫。先用內建問答工具問 user：要改什麼、為什麼不能放 "
    "docs/project-rules.md 等處。user 同意後再改一次即放行。" + NO_ANSWER
)
RULES_STORE = "collab-rules-edit"  # 規則檔編輯嘗試次數，放在 git 目錄下


class RulesEdit(tuple):
    """check_files 回傳這個型別，表示這次要改 kit 擁有的規則檔（內容是相對路徑，已排序）。"""


REASON_SPEC = (
    "docs/spec.md（公開契約與驗收）只由 user 修改，user 要求你改時也一樣。"
    "請把修改後的完整內容寫進 docs/spec.proposed.md，並在 QUESTIONS.md 開一題，由 user 自己套用。"
)

# 檔名（basename）符合就視為密鑰或憑證類檔案。.env.example 之類的範本不算。
SECRET_NAME = [
    re.compile(p, re.I)
    for p in (
        r"^\.env$",
        r"^\.env\.(?!example$|sample$|template$|dist$).+$",
        r"\.pem$",
        r"\.key$",
        r"\.(p12|pfx|jks|keystore)$",
        r"^id_(rsa|dsa|ecdsa|ed25519)$",
        r"^credentials(\.json)?$",
        r"^\.(netrc|pypirc|npmrc)$",
        r"^service[-_]?account.*\.json$",
        r"^secrets?\.(json|ya?ml|toml)$",
    )
]

_WORD = re.compile(r"[^\s'\"`<>|;&()=]+")
_PUSH = re.compile(
    r"\bgit\b((?:\s+(?:-C\s+\S+|-c\s+\S+|--[A-Za-z][\w-]*(?:=\S+)?|-[pP]))*)\s+push\b([^;&|\n]*)"
)
# 帶值的 git push 選項：值不是 refspec，要跳過
_PUSH_OPTS_WITH_VALUE = ("-o", "--push-option", "--repo", "--receive-pack", "--exec")
_REDIRECT = re.compile(r"\d*[<>]+&?\d*")
_FILE_URL = re.compile(r"(?<![\w:/])file:[/\\]", re.I)
_BROWSER_TOOL = re.compile(r"^mcp__.*(?:browser|playwright|devtools|cua_repl)", re.I)
_OPEN_COMMAND = re.compile(
    r"""(?:^|[;&|\n])\s*(?:&\s*)?(?:"[^"\n]*[/\\]|'[^'\n]*[/\\]|[^\s'";&|]*[/\\])?"""
    r"""(?:open|xdg-open|start|start-process|invoke-item|explorer|chrome|chromium|msedge|firefox)"""
    r"""(?:\.exe)?['"]?\s+[^;&|\n]*?(?<![\w:/])file:[/\\]""",
    re.I,
)
_REASON_FILE_PREVIEW = (
    "已阻擋直接用 file:// 開啟頁面。手動預覽請使用環境允許的 HTTP(S) 預覽入口；"
    "需要本機預覽時，只對 127.0.0.1 提供核准的網頁產物。"
    "自動驗收請使用專案文件指定的瀏覽器稽核指令。"
)


def fail(message):
    sys.stderr.write("collab_hook: " + message + "\n")
    return 1


def emit(text):
    sys.stdout.buffer.write(text.encode("utf-8"))
    sys.stdout.buffer.flush()


def deny(reason, decision="deny"):
    emit(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": decision,
                    "permissionDecisionReason": reason,
                }
            },
            ensure_ascii=False,
        )
    )
    return 0


def git(args, cwd):
    """跑 git，回傳去尾的 stdout；失敗回傳 None（不吞錯誤：呼叫端依 None 走保守路徑）。"""
    try:
        done = subprocess.run(
            ["git"] + args, cwd=cwd, capture_output=True, text=True, timeout=5,
            encoding="utf-8", errors="replace",  # 不靠系統碼頁：Windows 上中文路徑會解碼失敗
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    return done.stdout.strip()


def project_root(cwd):
    return git(["rev-parse", "--show-toplevel"], cwd) or cwd


def rels_to_root(path, cwd, root):
    """路徑換成相對專案根目錄的正斜線形式清單（在專案外的不列入）。

    兩邊都解析 symlink：git 回傳的是實體路徑，cwd 或檔案路徑若經過 symlink 就會對不上。
    清單含兩種：「只解析父目錄」（保留最後一段檔名，抓得到直接改受保護檔）與「完整解析」
    （抓得到受保護檔本身是 symlink 的情況）。
    """
    full = path if os.path.isabs(path) else os.path.join(cwd, path)
    full = os.path.normpath(full)
    real_root = os.path.realpath(root)
    candidates = {
        os.path.join(os.path.realpath(os.path.dirname(full)), os.path.basename(full)),
        os.path.realpath(full),
    }
    rels = []
    for candidate in candidates:
        rel = os.path.relpath(candidate, real_root).replace(os.sep, "/")
        if rel != ".." and not rel.startswith("../"):
            rels.append(rel)
    return rels


def is_secret_name(path):
    base = path.replace("\\", "/").rsplit("/", 1)[-1]
    return any(p.search(base) for p in SECRET_NAME)


def is_rules_file(rel):
    return rel == "AGENTS.md" or (rel.startswith("docs/procedures/") and rel.endswith(".md"))


def protected_reason(rel):
    if is_rules_file(rel):
        return RulesEdit((rel,))
    if rel == "docs/spec.md":
        return REASON_SPEC
    return None


def protected_branches(cwd):
    names = {"main", "master"}
    head = git(["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd)
    if head:
        names.add(head.split("/", 1)[-1])
    return names


def check_push(command, cwd, allow_push_main):
    for match in _PUSH.finditer(command):
        raw = [t.strip("'\")") for t in match.group(2).split()]
        args, skip = [], False
        for t in raw:
            if skip:
                skip = False
                continue
            if not t:
                continue
            if _REDIRECT.fullmatch(t):  # `>`、`2>`、`>>` 後面跟的是目標檔
                skip = not re.search(r"&\d*$", t)
                continue
            if re.match(r"\d*[<>]", t):  # `2>/dev/null` 這類目標黏在一起
                continue
            if t in _PUSH_OPTS_WITH_VALUE:
                skip = True
                continue
            args.append(t)
        force = False
        for t in args:
            if t in ("--force", "-f", "--mirror") or t.startswith(
                ("--force-with-lease", "--force-if-includes")
            ):
                force = True
            elif re.fullmatch(r"-[A-Za-z]*f[A-Za-z]*", t):
                force = True
            elif t.startswith("+"):
                force = True
        if force:
            return REASON_FORCE
        if allow_push_main:
            continue
        positional = [t for t in args if not t.startswith("-")]
        refspecs = positional[1:]
        current = git(["symbolic-ref", "--short", "-q", "HEAD"], cwd)
        protected = protected_branches(cwd)
        if "--all" in args:
            return REASON_PUSH_MAIN
        if not refspecs:
            if current is None or current in protected:
                return REASON_PUSH_MAIN
            continue
        for spec in refspecs:
            dst = spec.split(":", 1)[-1] if ":" in spec else spec
            if dst.startswith("refs/heads/"):
                dst = dst[len("refs/heads/"):]
            if dst == "HEAD":
                dst = current or "main"
            if dst in protected:
                return REASON_PUSH_MAIN
    return None


def _shell_segments(text):
    """依「沒加引號」的 ; & | ( ) 與換行把指令切成簡單指令，回傳 [[token, ...], ...]，token 已去掉引號。
    引號沒配成對時回傳 None。不處理 $(...)、反引號、heredoc、變數展開，跳脫字元只認雙引號裡的 \\"。"""
    segments, tokens, cur, in_token, quote, i = [], [], [], False, None, 0
    while i < len(text):
        c = text[i]
        if quote:
            if c == quote:
                quote = None
            elif c == "\\" and quote == '"' and text[i + 1:i + 2] == '"':
                cur.append('"')
                i += 1
            else:
                cur.append(c)
        elif c in "'\"":
            quote, in_token = c, True
        elif c in ";&|()\n":
            if in_token:
                tokens.append("".join(cur))
                cur, in_token = [], False
            if tokens:
                segments.append(tokens)
                tokens = []
        elif c.isspace():
            if in_token:
                tokens.append("".join(cur))
                cur, in_token = [], False
        else:
            cur.append(c)
            in_token = True
        i += 1
    if quote:
        return None
    if in_token:
        tokens.append("".join(cur))
    if tokens:
        segments.append(tokens)
    return segments


_OPEN_PROGRAMS = {
    "open", "xdg-open", "start", "start-process", "invoke-item", "explorer",
    "chrome", "google-chrome", "chromium", "msedge", "firefox",
}
_WRAPPERS = {"sudo", "env", "command", "nohup", "exec", "time", "call", "builtin", "nice"}
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "cmd", "powershell", "pwsh"}
_SHELL_PAYLOAD_FLAGS = {"-c", "-lc", "-ic", "-command", "/c", "/k"}


def _program_name(token):
    name = re.split(r"[/\\]", token)[-1].lower()
    return re.sub(r"\.(exe|com|cmd|bat)$", "", name)


def _opens_file_url(command, depth=0):
    """True＝指令把 file:// 交給開啟程式（open、start、chrome 等）。只看實際的指令與參數，
    引號裡的文字（rg 'file://'、git commit -m "..."、echo ...）不算；sh -c、cmd /c、powershell -Command 的內容會再解一層。"""
    segments = _shell_segments(command)
    if segments is None:  # 引號不成對：無法判斷，退回保守的字面比對
        return bool(_OPEN_COMMAND.search(command))
    for tokens in segments:
        i = 0
        while i < len(tokens) and (re.match(r"\w+=", tokens[i]) or _program_name(tokens[i]) in _WRAPPERS):
            i += 1
        if i >= len(tokens):
            continue
        program, args = _program_name(tokens[i]), tokens[i + 1:]
        if program in _OPEN_PROGRAMS and any(_FILE_URL.search(a) for a in args):
            return True
        if program in _SHELLS and depth < 2:
            for j, a in enumerate(args):
                if a.lower() in _SHELL_PAYLOAD_FLAGS:
                    if _opens_file_url(" ".join(args[j + 1:]), depth + 1):
                        return True
                    break
    return False


def check_shell(command, cwd, root, allow_push_main):
    if _opens_file_url(command):
        return _REASON_FILE_PREVIEW
    return check_push(command, cwd, allow_push_main)


# 頁面上要輸入的文字，不是導覽目標：欄位名稱符合就不檢查（browser_type 的 text、表單的 value、按鍵 key 等）
_TEXT_INPUT_KEYS = {"text", "value", "values", "key", "keys"}


def contains_file_url(value):
    if isinstance(value, str):
        return bool(_FILE_URL.search(value))
    if isinstance(value, dict):
        return any(contains_file_url(item) for key, item in value.items() if str(key).lower() not in _TEXT_INPUT_KEYS)
    if isinstance(value, list):
        return any(contains_file_url(item) for item in value)
    return False


def check_files(agent, tool_name, tool_input, cwd, root):
    targets = adapters.file_targets(agent, tool_name, tool_input)
    rules = set()
    for action, path in targets:
        if is_secret_name(path):
            return REASON_SECRET
        if action == "edit":
            for rel in rels_to_root(path, cwd, root):
                reason = protected_reason(rel)
                if isinstance(reason, RulesEdit):
                    rules.update(reason)  # 先看完其他檔：同一個 patch 若也碰別的受保護檔，那條優先
                elif reason:
                    return reason
    if rules:
        return RulesEdit(sorted(rules))
    patch = adapters.patch_text(agent, tool_name, tool_input)
    if patch is not None and not targets:
        # 解析不到檔案標頭：不依賴 patch 格式，改用整段文字保守比對。
        if any(is_secret_name(w) for w in _WORD.findall(patch)):
            return REASON_SECRET
        if "AGENTS.md" in patch or "docs/procedures/" in patch:
            return REASON_KIT.format(path="AGENTS.md 或 docs/procedures/")
        if "docs/spec.md" in patch:
            return REASON_SPEC
    return None


def state_problems(raw, text):
    """STATE.md 不符模板的地方（續做方向會因此讀錯）。回傳說明清單，沒問題就是空清單。"""
    problems = []
    if len(raw) > STATE_MAX_BYTES:
        problems.append("STATE.md 有 %d bytes，超過 6 KiB 上限：把非現行的內容移走" % len(raw))
    parts = re.split(r"^## (.+?)[ \t]*$", text.replace("\r\n", "\n"), flags=re.M)
    headings = parts[1::2]
    for name in STATE_SECTIONS:
        count = headings.count(name)
        if count != 1:
            problems.append("STATE.md 需要剛好一個〈%s〉，現在有 %d 個" % (name, count))
        elif not parts[2 + 2 * headings.index(name)].strip():
            problems.append("STATE.md〈%s〉是空的" % name)
    return problems


def session_start(root):
    path = os.path.join(root, "STATE.md")
    if not os.path.isfile(path):
        return 0
    with open(path, "rb") as handle:
        raw = handle.read()
    text = raw.decode("utf-8-sig", "replace")
    problems = state_problems(raw, text)
    note = ""
    if len(text) > STATE_MAX_CHARS:
        text = text[:STATE_MAX_CHARS]
        note = "\n\n（STATE.md 超過 %d 字元，上面只注入前段；請自行讀取完整檔案）" % STATE_MAX_CHARS
    if problems:
        note += "\n\n【STATE.md 需要修】" + "；".join(problems) + "。續做方向可能不準，先向 user 回報，不要猜下一步。"
    emit("【STATE.md：開工自動注入。當輪 user 明確要求優先；〈下一步〉是續做參考，不授權自動開工】\n" + text + note + "\n")
    return 0


# ---- 收尾提醒（PostToolUse 記錄、Stop 檢查）----


def git_out(args, root):
    """跑 git 並回傳原樣 stdout；失敗就丟例外，由 main 以結束碼 1 收場（不擋人）。"""
    done = subprocess.run(
        ["git", "-C", root] + args, capture_output=True, timeout=20
    )
    if done.returncode != 0:
        raise RuntimeError("git %s 失敗：%s" % (" ".join(args[:2]), done.stderr.decode("utf-8", "replace").strip()))
    return done.stdout.decode("utf-8", "replace")


def close_round_store(root, session_id):
    base = git_out(["rev-parse", "--git-path", STORE], root).strip()
    if not os.path.isabs(base):
        base = os.path.join(root, base)
    return os.path.join(base, hashlib.sha1(session_id.encode("utf-8")).hexdigest())


def record_edits(agent, data, root):
    """每個改過的路徑一筆紀錄，四行：編輯當下 HEAD 與各分支指向的 commit、編輯留下的 blob、
    當時 git 有沒有追蹤這個路徑、相對專案根目錄的路徑。"""
    session_id = data.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        return 0
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else root
    targets = [p for action, p in adapters.file_targets(agent, data.get("tool_name") or "", data.get("tool_input")) if action == "edit"]
    if not targets:
        return 0
    store = close_round_store(root, session_id)
    real_root = os.path.realpath(root)
    for path in targets:
        full = os.path.normpath(path if os.path.isabs(path) else os.path.join(cwd, path))
        full = os.path.join(os.path.realpath(os.path.dirname(full)), os.path.basename(full))
        rel = os.path.relpath(full, real_root).replace(os.sep, "/")
        if rel == ".." or rel.startswith("../") or os.path.isabs(rel):
            continue
        tips = git_out(["rev-parse", "HEAD"], root) + git_out(
            ["for-each-ref", "--format=%(objectname)", "refs/heads", "refs/remotes"], root
        )
        fields = (
            " ".join(sorted(set(tips.split()))),
            # 用 git 自己算的 blob，換行轉換等過濾器和 git add 時一致
            git_out(["hash-object", "--", rel], root).strip() if os.path.isfile(full) else NO_FILE,
            "tracked" if git_out(["--literal-pathspecs", "ls-files", "--", rel], root).strip() else "untracked",
            rel,
        )
        os.makedirs(store, exist_ok=True)
        name = hashlib.sha1(rel.encode("utf-8")).hexdigest()
        with open(os.path.join(store, name), "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(fields))
    return 0


def edit_committed(root, tips, version, tracking, rel):
    """編輯之後做的 commit 有沒有收下這次編輯留下的版本。「之後」＝編輯當下沒有任何分支摸得到。
    只是近似：之後 fetch 或 reset 帶進來的舊 commit 也算；目前 HEAD 摸不到的 commit 不算。
    編輯當下 git 有追蹤的路徑被刪掉並提交也算（shell 刪檔不會被記錄）。"""
    wanted = {version, NO_FILE} if tracking == "tracked" else {version}
    # -m：否則 merge commit 不列檔案，而解完衝突的版本只存在那裡
    changes = git_out(
        ["--literal-pathspecs", "log", "--ignore-missing", "-m", "--raw", "--no-abbrev", "--no-renames",
         "--format=", "HEAD", "--not"] + tips.split() + ["--", rel],
        root,
    )
    return any(line.split()[3] in wanted for line in changes.splitlines() if line.startswith(":"))


def uncommitted_edits(root, store):
    """紀錄裡 git status 仍顯示、且最後一次編輯沒被任何 commit 收下的檔。其餘紀錄刪掉：
    之後的改動算別人的。"""
    if not os.path.isdir(store):
        return []
    entries = [os.path.join(store, n) for n in os.listdir(store)]
    if not entries:
        return []
    # --no-optional-locks：其他 session 共用這份工作樹，一般的 status 可能搶 index 鎖
    status = git_out(["--no-optional-locks", "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all"], root)
    dirty = {os.path.normcase(item[3:]) for item in status.split("\0") if item}
    left = []
    for entry in entries:
        with open(entry, encoding="utf-8") as handle:
            fields = handle.read().split("\n", 3)
        if len(fields) == 4 and os.path.normcase(fields[3]) in dirty and not edit_committed(root, *fields):
            left.append(fields[3])
        else:
            os.unlink(entry)
    return sorted(left)


def stop(data, root):
    reply = {}
    session_id = data.get("session_id")
    if isinstance(session_id, str) and session_id:
        left = uncommitted_edits(root, close_round_store(root, session_id))
        if left and not data.get("stop_hook_active") and not data.get("background_tasks"):
            files = "、".join(left[:SHOWN]) + ("等共 %d 個" % len(left) if len(left) > SHOWN else "")
            reply = {"decision": "block", "reason": REMINDER.format(files=files)}
    emit(json.dumps(reply, ensure_ascii=False))  # Codex 的 Stop 即使放行也要 JSON
    return 0


def rules_edit_attempts(data, root, rels):
    """本 session 對這組規則檔的編輯嘗試次數加一並回傳（含這次）。key＝session＋檔案清單：
    每個檔各自計數，user 對 AGENTS.md 的同意不會順帶放行程序檔。紀錄讀寫失敗或內容壞掉就丟例外。"""
    session = data.get("session_id") or data.get("transcript_path") or "no-session"
    if not isinstance(session, str):
        session = "no-session"
    base = git(["rev-parse", "--git-path", RULES_STORE], root)
    if not base:
        raise OSError("找不到 git 目錄")
    if not os.path.isabs(base):
        base = os.path.join(root, base)
    key = session + "\n" + "\n".join(rels)
    path = os.path.join(base, hashlib.sha1(key.encode("utf-8")).hexdigest())
    count = 0
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            count = int(handle.read().strip())  # 壞掉就丟 ValueError
        if count < 1:
            raise ValueError("次數紀錄不合理：%d" % count)
    os.makedirs(base, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(str(count + 1))
    return count + 1


def rules_edit_gate(agent, data, root, rels):
    """第 1 次擋下要 agent 重想位置；第 2 次 Claude 交給 user（ask），Codex 擋下要 agent 問 user；
    Codex 第 3 次起放行（user 已在問答裡同意）。Claude 第 2 次起每次都 ask。"""
    path = "、".join(rels)
    try:
        attempts = rules_edit_attempts(data, root, rels)
    except (OSError, ValueError) as exc:
        sys.stderr.write("collab_hook: 規則檔次數紀錄無法使用（%s），照舊擋下\n" % exc)
        return deny(REASON_KIT.format(path=path))
    if attempts == 1:
        return deny(REASON_RULES_FIRST.format(path=path))
    if agent == "claude":
        return deny(REASON_RULES_ASK.format(path=path), decision="ask")
    if attempts == 2:
        return deny(REASON_RULES_CODEX.format(path=path))
    return 0


def pre_tool_use(agent, data, root, allow_push_main):
    tool_name = data.get("tool_name") or ""
    tool_input = data.get("tool_input")
    cwd = data.get("cwd") or root
    command = adapters.shell_command(agent, tool_name, tool_input)
    if command is not None:
        reason = check_shell(command, cwd, root, allow_push_main)
    elif _BROWSER_TOOL.match(tool_name) and contains_file_url(tool_input):
        reason = _REASON_FILE_PREVIEW
    else:
        reason = check_files(agent, tool_name, tool_input, cwd, root)
    if isinstance(reason, RulesEdit):
        return rules_edit_gate(agent, data, root, list(reason))
    if reason:
        return deny(reason)
    return 0


def parse_args(argv):
    agent, allow = None, False
    i = 0
    while i < len(argv):
        if argv[i] == "--agent" and i + 1 < len(argv):
            agent = argv[i + 1]
            i += 2
        elif argv[i] == "--allow-push-main":
            allow = True
            i += 1
        else:
            return None, False, "未知參數：%s" % argv[i]
    if agent not in AGENTS:
        return None, False, "--agent 必須是 %s" % " 或 ".join(AGENTS)
    return agent, allow, None


def main(argv):
    agent, allow_push_main, error = parse_args(argv)
    if error:
        return fail(error)
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except (ValueError, OSError) as exc:
        return fail("stdin 不是有效的 JSON：%s" % exc)
    if not isinstance(data, dict):
        return fail("stdin 的 JSON 不是物件")
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else os.getcwd()
    root = project_root(cwd)
    event = data.get("hook_event_name")
    if event == "SessionStart":
        return session_start(root)
    if event == "PreToolUse":
        return pre_tool_use(agent, data, root, allow_push_main)
    if event == "PostToolUse":
        return record_edits(agent, data, root)
    if event == "Stop":
        return stop(data, root)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as exc:  # 非預期錯誤：說明原因並以 1 結束，不能變成 2（阻擋）
        sys.exit(fail("非預期錯誤：%r" % (exc,)))
