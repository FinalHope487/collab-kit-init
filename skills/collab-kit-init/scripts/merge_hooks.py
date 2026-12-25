#!/usr/bin/env python3
"""把 collab hook 設定冪等地合併進 .claude/settings.json 或 .codex/hooks.json。

用法：
    merge_hooks.py --target FILE --agent claude|codex [--allow-push-main] [--remove] [--backup PATH] (--check | --dry-run | --apply)
    merge_hooks.py --agent claude|codex --describe

  --describe 印出這個 agent 會裝的 hook：每行「事件<TAB>matcher<TAB>作用」（matcher 是 - 表示不限工具），不讀寫檔

  --check    只驗證既有檔案是不是可合併的 JSON（壞掉結束碼 3，不寫任何東西）
  --dry-run  印出會發生什麼，不寫檔
  --apply    寫入；既有檔案內容有變時，舊檔先留成 .bak（已存在就用 .bak.1、.bak.2……）
  --backup PATH  和 --apply 併用：舊檔改備份到 PATH（不在目標旁留 .bak）；PATH 已被佔用時結束碼 3，不寫任何東西
  --remove   只移除我們的項目、不加新的（停用 hook 用）；檔案不存在時什麼都不建，回 unchanged

stdout 一行：created、updated<TAB>備份檔路徑、unchanged。
只動 SessionStart、UserPromptSubmit、PreToolUse、PostToolUse、Stop 五個事件裡「命令含 tools/hooks/collab_hook.py」的項目：
先移除舊的、再加新的，其他事件、其他項目原封不動；移除後變成空陣列的事件就刪掉那個鍵；重跑結果相同。
兩邊五個都裝。UserPromptSubmit 每則 user 訊息帶出 session 清單。SessionStart 要求先問完 QUESTIONS.md 的未答題並記開工基線；只有 Codex 另注入 STATE.md
（Claude 已經由 CLAUDE.md 的 @STATE.md 載入，再注入是重複，由 collab_hook.py 依 --agent 判斷）。
PostToolUse 與 Stop 是收尾提醒：記下檔案工具改過的檔，結束回合時還沒 commit 就擋一次；
PostToolUse 另記 shell 指令「先失敗後成功」的候選，Stop 另要 agent 結束前問完本 session 還沒列給 user 的未答題。
"""
import json
import os
import shutil
import sys
import tempfile

MARK = "tools/hooks/collab_hook.py"

# 兩邊命令的差異（抽出來的部分）：
#   Claude 有 CLAUDE_PROJECT_DIR，沒有就退回 git 根目錄；Codex 文件建議以 git 根目錄解析路徑。
# 腳本缺檔時以結束碼 1 收場（非阻擋錯誤）；結束碼 2 在兩邊都代表「阻擋」，不能出現在這裡。
_SCRIPT_CHECK = '[ -f "$f" ] || { echo "collab hook: 找不到 $f" >&2; exit 1; }'


def command(agent, allow_push_main):
    extra = " --allow-push-main" if allow_push_main else ""
    if agent == "claude":
        base = 'f="${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}/' + MARK + '"'
    else:
        base = 'f="$(git rev-parse --show-toplevel 2>/dev/null)/' + MARK + '"'
    return "sh -c '%s; %s; exec python3 \"$f\" --agent %s%s'" % (base, _SCRIPT_CHECK, agent, extra)


OUR_EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")

# 瀏覽器類 MCP 工具（名稱含 browser、playwright、devtools、cua_repl）：collab_hook.py 用同一組字樣擋 file:// 開頁
BROWSER_TOOLS = "mcp__.*(?:browser|playwright|devtools|cua_repl).*"


def desired(agent, allow_push_main):
    cmd = command(agent, allow_push_main)
    pre = {"type": "command", "command": cmd, "timeout": 10, "statusMessage": "檢查 collab 規則"}
    post = {"type": "command", "command": cmd, "timeout": 10}
    stop = {"type": "command", "command": cmd, "timeout": 30, "statusMessage": "檢查是否還有沒 commit 的改動"}
    start_matcher = "startup|resume|clear|compact"
    prompt = {"type": "command", "command": cmd, "timeout": 10}
    if agent == "codex":
        start = {"type": "command", "command": cmd, "timeout": 10, "statusMessage": "載入 STATE.md 與待答問題"}
        # Codex 預設只讓每個 hook 的 additionalContext 佔約 2500 token，STATE.md 可能被截成預覽。
        start["additionalContextLimit"] = 6000
        return {
            "SessionStart": [{"matcher": start_matcher, "hooks": [start]}],
            "UserPromptSubmit": [{"hooks": [prompt]}],
            "PreToolUse": [{"matcher": "^(?:Bash|PowerShell|apply_patch|" + BROWSER_TOOLS + ")$", "hooks": [pre]}],
            "PostToolUse": [{"matcher": "^(?:apply_patch|Bash|PowerShell)$", "hooks": [post]}],
            "Stop": [{"hooks": [stop]}],
        }
    start = {"type": "command", "command": cmd, "timeout": 10, "statusMessage": "載入待答問題"}
    return {
        "SessionStart": [{"matcher": start_matcher, "hooks": [start]}],
        "UserPromptSubmit": [{"hooks": [prompt]}],
        "PreToolUse": [{"matcher": "^(?:Bash|PowerShell|Agent|Task|Workflow|Edit|Write|MultiEdit|Read|" + BROWSER_TOOLS + ")$", "hooks": [pre]}],
        "PostToolUse": [{"matcher": "^(?:Edit|Write|MultiEdit|NotebookEdit|Bash|PowerShell|AskUserQuestion)$", "hooks": [post]}],
        "Stop": [{"hooks": [stop]}],
    }


# 給安裝報告用的一句話說明；鍵是事件名稱。desired() 新增事件時一併補上（測試會檢查）
PURPOSE = {
    "SessionStart": "開工時 QUESTIONS.md 有未答題就要求先用問答工具全部問完；記下開工基線給 Stop 比對；"
    "只有 Codex 另把 STATE.md 注入上下文（超過上限或〈目標〉〈下一步〉有問題時附警告）；帶出 session 清單（上下文壓縮後也帶），以及別的 session 沒做完的事",
    "UserPromptSubmit": "每則 user 訊息帶出 session 清單（要求、待做、等候），要 agent 先記下新的再動手；另存 user 最新一則訊息的全文，只用來核對同意的原話，下一則就覆寫（都存在 .git 內，不會提交）",
    "PreToolUse": "push main / master／預設分支、force push、碰 .env 與金鑰檔要 user 同意（Claude 用權限提示）；"
    "擋用 file:// 開本機頁面；改 AGENTS.md、docs/procedures/、docs/spec.md、DESIGN.md 第 1 次擋下，第 2 次起交給 user；"
    "跑全套測試、Windows 上含反斜線的 sed -i 第 1 次擋下提醒；"
    "Claude 開代理時，Haiku 與每則 user 訊息 3 個以內的 Sonnet 放行（寫在 workflow 裡也一樣），Opus、fork、更多或數不出幾個的 Sonnet 要 user 同意，沒寫 model 就退回",
    "PostToolUse": "shell 指令改到不在 git 裡的真實資料時，告訴 agent 改了哪個檔與備份位置；記下檔案工具改過的檔與 user 在問答工具的回答（核對同意用）；shell 指令先失敗後成功時記一筆成功方法候選（都存在 .git 內，不進工作樹）",
    "Stop": "結束回合時還有沒 commit 的改動就擋一次，提醒照 docs/procedures/close-round.md 收尾；"
    "另列開工後 shell 改的檔與 ROADMAP 新增的行（同樣內容只提醒一次）；QUESTIONS.md 有本 session 還沒列給 user 的未答題時，"
    "擋一次要 agent 結束前用問答工具問完（每題同一 session 只提醒一次）；session 清單還有待做時，每則 user 訊息之後最多擋一次",
}


def describe(agent):
    for event, groups in desired(agent, False).items():
        for group in groups:
            print("%s\t%s\t%s" % (event, group.get("matcher") or "-", PURPOSE[event]))
    return 0


def is_ours(handler):
    return isinstance(handler, dict) and MARK in str(handler.get("command", ""))


def merged(existing, agent, allow_push_main, remove=False):
    if existing is None:
        existing = {}
    if not isinstance(existing, dict):
        raise ValueError("最上層不是 JSON 物件")
    hooks = existing.get("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("hooks 不是物件")
    result = dict(existing)
    new_hooks = {}
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            raise ValueError("hooks.%s 不是陣列" % event)
        if event not in OUR_EVENTS:
            new_hooks[event] = groups
            continue
        kept, removed = [], False
        for group in groups:
            if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                handlers = [h for h in group["hooks"] if not is_ours(h)]
                if len(handlers) != len(group["hooks"]):
                    removed = True
                    if not handlers:
                        continue
                    group = dict(group, hooks=handlers)
            kept.append(group)
        if kept or not removed:
            new_hooks[event] = kept
    for event, groups in ({} if remove else desired(agent, allow_push_main)).items():
        new_hooks.setdefault(event, []).extend(groups)
    result["hooks"] = new_hooks
    return result


def load(target):
    if not os.path.exists(target):
        return None, False
    with open(target, "rb") as handle:
        raw = handle.read().decode("utf-8")
    if not raw.strip():
        return None, True
    return json.loads(raw), True


def next_bak(path):
    # lexists：斷掉的 symlink 也算已佔用，否則 copy2 會寫穿到連結的另一端
    base = path + ".bak"
    if not os.path.lexists(base):
        return base
    n = 1
    while os.path.lexists("%s.%d" % (base, n)):
        n += 1
    return "%s.%d" % (base, n)


def parse(argv):
    opts = {"target": None, "agent": None, "allow": False, "remove": False, "mode": None, "backup": None}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--target", "--agent", "--backup") and i + 1 < len(argv):
            opts[a[2:]] = argv[i + 1]
            i += 2
        elif a == "--allow-push-main":
            opts["allow"] = True
            i += 1
        elif a == "--remove":
            opts["remove"] = True
            i += 1
        elif a in ("--check", "--dry-run", "--apply", "--describe"):
            opts["mode"] = a[2:]
            i += 1
        else:
            raise ValueError("未知參數：%s" % a)
    if opts["mode"] == "describe" and opts["agent"] in ("claude", "codex"):
        return opts
    if not opts["target"] or opts["agent"] not in ("claude", "codex") or not opts["mode"]:
        raise ValueError("需要 --target、--agent claude|codex，以及 --check／--dry-run／--apply 其中之一")
    return opts


def main(argv):
    try:
        opts = parse(argv)
    except ValueError as exc:
        sys.stderr.write("merge_hooks: %s\n" % exc)
        return 2
    if opts["mode"] == "describe":
        return describe(opts["agent"])
    target = opts["target"]
    try:
        existing, existed = load(target)
        if opts["remove"] and (not existed or not isinstance(existing, dict) or "hooks" not in existing):
            if opts["mode"] != "check":
                print("unchanged")
            return 0
        result = merged(existing, opts["agent"], opts["allow"], opts["remove"])
    except (ValueError, UnicodeDecodeError) as exc:
        sys.stderr.write("%s 不是可合併的設定檔：%s\n" % (target, exc))
        return 3
    if opts["mode"] == "check":
        return 0
    if existed and existing == result:
        print("unchanged")
        return 0
    if opts["mode"] == "dry-run":
        print("updated" if existed else "created")
        return 0
    bak = ""
    if existed:
        if opts["backup"]:
            bak = opts["backup"]
            if os.path.lexists(bak):  # 呼叫端選的名稱已被佔用：不覆寫、不寫穿
                sys.stderr.write("備份位置已存在：%s\n" % bak)
                return 3
            os.makedirs(os.path.dirname(bak) or ".", exist_ok=True)
        else:
            bak = next_bak(target)
        shutil.copy2(target, bak)
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    # 暫存檔用 mkstemp（O_EXCL、名稱唯一）：固定名稱會截斷或寫穿任何已佔用該名稱的檔案或 symlink
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(target) + ".collab-tmp.", dir=os.path.dirname(target) or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.chmod(tmp, (os.stat(target).st_mode & 0o777) if existed else 0o644)  # mkstemp 預設 0600，維持原權限
        os.replace(tmp, target)
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise
    print(("updated\t" + bak) if existed else "created")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
