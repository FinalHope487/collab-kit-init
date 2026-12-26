#!/usr/bin/env python3
"""把 collab hook 設定冪等地合併進各家工具的設定檔。有哪幾家、設定長什麼樣，看 assets/hooks/agent_<名稱>.py。

用法：
    merge_hooks.py --target FILE --agent <名稱> [--allow-push-main] [--remove] [--backup PATH] (--check | --dry-run | --apply)
    merge_hooks.py --agent <名稱> --describe
    merge_hooks.py --list

  --list     每行「設定檔路徑:名稱」，安裝腳本照這份清單逐家處理
  --describe 印出這家會裝的 hook：每行「事件<TAB>matcher<TAB>作用」（matcher 是 - 表示不限工具），
             最後一行「-<TAB>-<TAB>裝完還要做的事」，不讀寫檔
  --check    只驗證既有檔案是不是可合併的 JSON（壞掉結束碼 3，不寫任何東西）
  --dry-run  印出會發生什麼，不寫檔
  --apply    寫入；既有檔案內容有變時，舊檔先留成 .bak（已存在就用 .bak.1、.bak.2……）
  --backup PATH  和 --apply 併用：舊檔改備份到 PATH（不在目標旁留 .bak）；PATH 已被佔用時結束碼 3，不寫任何東西
  --remove   只移除我們的項目、不加新的（停用 hook 用）；檔案不存在時什麼都不建，回 unchanged

stdout 一行：created、updated<TAB>備份檔路徑、unchanged。
只動命令含 tools/hooks/collab_hook.py 的項目：先移除舊的、再加新的，其他事件、其他項目原封不動；
移除後變成空陣列的事件就刪掉那個鍵；重跑結果相同。
各家另有 settings（例如 Claude Code 的 attribution，關掉提交署名）：專案沒寫才補上，已經有就不動；--remove 不移除。
"""
import json
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "hooks"))
import collab_adapters as adapters  # noqa: E402

# 給安裝報告用的一句話說明；鍵是事件名稱。agent_<名稱>.py 用到新事件時一併補上（測試會檢查）
PURPOSE = {
    "SessionStart": "開工時 QUESTIONS.md 有未答題就要求先用問答工具全部問完；記下開工基線給 Stop 比對；"
    "工具不會自動載入 STATE.md 時把它注入上下文（超過上限或〈目標〉〈下一步〉有問題時附警告）；帶出 session 清單（上下文壓縮後也帶），以及別的 session 沒做完的事",
    "UserPromptSubmit": "每則 user 訊息帶出 session 清單（要求、待做、等候），要 agent 先記下新的再動手；另存 user 最新一則訊息的全文，只用來核對同意的原話，下一則就覆寫（都存在 .git 內，不會提交）",
    "PreToolUse": "push main / master／預設分支、force push、碰 .env 與金鑰檔要 user 同意；"
    "擋用 file:// 開本機頁面；改 AGENTS.md、docs/procedures/、docs/agents/、docs/spec.md、DESIGN.md 第 1 次擋下，第 2 次起交給 user；"
    "跑全套測試、Windows 上含反斜線的 sed -i 第 1 次擋下提醒；"
    "開代理時，低階與每則 user 訊息 3 個以內的中階模型放行，高階、fork、更多或數不出幾個的中階要 user 同意，沒寫 model 就退回",
    "PostToolUse": "shell 指令改到不在 git 裡的真實資料時，告訴 agent 改了哪個檔與備份位置；記下檔案工具改過的檔與 user 在問答工具的回答（核對同意用）；shell 指令先失敗後成功時記一筆成功方法候選（都存在 .git 內，不進工作樹）",
    "Stop": "結束回合時還有沒 commit 的改動就擋一次，提醒照 docs/procedures/close-round.md 收尾；"
    "另列開工後 shell 改的檔與 ROADMAP 新增的行（同樣內容只提醒一次）；QUESTIONS.md 有本 session 還沒列給 user 的未答題時，"
    "擋一次要 agent 結束前用問答工具問完（每題同一 session 只提醒一次）；session 清單還有待做時，每則 user 訊息之後最多擋一次",
}
PURPOSE["PreInvocation"] = PURPOSE["UserPromptSubmit"] + "；指令改到不在 git 裡的真實資料時也在這裡說"


def describe(agent):
    for event, groups in agent.hooks(False).items():
        for group in groups:
            print("%s\t%s\t%s" % (event, group.get("matcher") or "-", PURPOSE[event]))
    print("-\t-\t%s" % agent.after_install)
    return 0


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
        elif a in ("--check", "--dry-run", "--apply", "--describe", "--list"):
            opts["mode"] = a[2:]
            i += 1
        else:
            raise ValueError("未知參數：%s" % a)
    if opts["mode"] == "list":
        return opts
    opts["agent"] = adapters.load(opts["agent"])
    if opts["mode"] != "describe" and (not opts["target"] or not opts["mode"]):
        raise ValueError("需要 --target、--agent，以及 --check／--dry-run／--apply 其中之一")
    return opts


def main(argv):
    try:
        opts = parse(argv)
    except ValueError as exc:
        sys.stderr.write("merge_hooks: %s\n" % exc)
        return 2
    if opts["mode"] == "list":
        rows = ["%s:%s" % (adapters.load(name).config, name) for name in adapters.names()]  # 有一家載不進來就整個失敗，不給一半的清單
        print("\n".join(rows))
        return 0
    if opts["mode"] == "describe":
        return describe(opts["agent"])
    target = opts["target"]
    try:
        existing, existed = load(target)
        if opts["remove"] and (not existed or not isinstance(existing, dict) or adapters.SCRIPT not in json.dumps(existing)):
            if opts["mode"] != "check":
                print("unchanged")
            return 0
        result = opts["agent"].merge(existing, opts["allow"], opts["remove"])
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
