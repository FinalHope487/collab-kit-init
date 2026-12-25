---
name: collab-kit-init
description: 在目前專案初始化或更新「協作規則骨架」——把通用規則整份寫進 AGENTS.md，把條件成立才讀的程序檔寫進 docs/procedures/，並建立專案自己維護的檔：STATE.md、DECISIONS.md、QUESTIONS.md、ROADMAP.md＋ROADMAP/later.md＋ROADMAP/parked.md、docs/spec.md、docs/plans/README.md、docs/project-rules.md、docs/testing.md、docs/cold-review.md、tools/outline.py。user 說「初始化協作規則」「裝 hook」「裝 collab kit」「幫這個專案補上 CLAUDE.md 規則」「更新 kit 版本」「建立 QUESTIONS.md 流程」時使用這個 skill；即使 user 只說「幫這個新專案設好我的工作規則」而沒點名 collab-kit，也用它。
disable-model-invocation: true
---

# Collab Kit Init

## 誰擁有哪個檔

| 擁有者 | 檔案 | 安裝與升級時 |
|---|---|---|
| kit | 規則檔（`AGENTS.md`）、`docs/procedures/*.md`、`.collab-kit-version`、`.collab-kit-manifest` | 每次整份覆寫。規則檔內容不同時舊檔留成 `.bak`（或備份到 `--backup-dir`）。專案不改這些檔 |
| 專案 | `STATE.md`、`DECISIONS.md`、`QUESTIONS.md`、`ROADMAP.md`、`ROADMAP/`、`docs/spec.md`、`docs/plans/`、`docs/project-rules.md`、`docs/testing.md`、`docs/cold-review.md`、`tools/outline.py` | 缺才建，已存在不覆蓋 |
| kit（預設裝） | `.claude/skills/quota-notice/` | Claude Code 的額度提醒 mod，每次整份覆寫；加 `--no-quota-notice` 不裝 |
| 專案（預設建） | `DESIGN.md`、`docs/uiux-exploration.md`、`docs/uiux-resources.md` | 缺才建，已存在不覆蓋；加 `--no-design` 就完全不碰 |
| 專案 | `CLAUDE.md` | 只保證它匯入 `AGENTS.md` 與 `STATE.md`。不存在就新建；已有 `@` 匯入時保留原內容、只補缺的行；完全沒有 `@` 匯入時換成兩行匯入並留 `.bak` |

專案專屬的規則寫進 `docs/project-rules.md`，不寫進規則檔或 `docs/procedures/`：那兩處下次升級會被覆寫。

## 選裝 JavaScript 靜態分析

只在 user 要求時加 `--with-js-lint`。只補建專案擁有的 `tools/lint-indexed-call.mjs`，重裝不覆蓋。依驗證程序另確認 ESLint 相依與入口授權。接法見 kit README〈JavaScript 靜態分析〉。

## 這個 skill 的資源

| 檔案 | 用途 |
|---|---|
| `scripts/install.sh` | 實際寫檔的腳本。跑它，不要自己一個一個複製 |
| `assets/agents-rules.md` | 規則全文：不隨專案進度改變的規則，加一張程序觸發表 |
| `assets/procedures/` | 按需讀取的程序，包含模型分級與委派。觸發條件見規則全文〈程序〉 |
| `assets/STATE.md` | 專案現況的模板：目標、生效中的契約、下一步、停損訊號、檔案地圖、測試指令 |
| `assets/DECISIONS.md` | 決策表的模板：一個決定一行 |
| `assets/spec.md`、`assets/plans-README.md` | `docs/spec.md` 與 `docs/plans/README.md` 的模板 |
| `assets/project-rules.md`、`assets/testing.md`、`assets/cold-review.md` | 專案自己填值的模板 |
| `assets/design/` | 預設安裝（`--no-design` 不裝）：`DESIGN.md` 兩層介面規範（底線加預設風格）、`uiux-exploration.md` 上限探索流程、`uiux-resources.md` 外部資源索引 |
| `assets/hooks/` | hook（預設安裝，`--no-hooks` 不裝）：`collab_hook.py` 共用核心、`collab_adapters.py` 共用介面、`agent_<名稱>.py` 各家工具的差異、`git_guard.py` 與 `pre-push`／`pre-commit` 的 git 保護（任何 agent 都有效）、`doc_check.py` 文件檢查 |
| `assets/agents/` | 各家工具的說明檔，裝到 `docs/agents/`：每家一份 `<名稱>.md`，沒有專屬檔的工具用 `generic.md`。共用規則不寫任何一家的名字；要支援新工具就加一份說明檔和一個 `agent_<名稱>.py`，核心與安裝腳本不用改 |
| `scripts/merge_hooks.py` | 把 hook 設定冪等合併進各 agent 的設定檔（見步驟 5） |
| `assets/environment.md` | 腳本不建；專案需要記外部事實時手動複製成 `docs/environment.md` |

規則全文與模板一律由 `scripts/install.sh` 複製，不要自己寫入、也不要憑記憶重打。

## 步驟 1：跑腳本

```bash
bash <本 skill 目錄>/scripts/install.sh --project <專案根目錄> [--backup-dir <專案外的目錄>] [--no-hooks | --remove-hooks] [--no-design] [--no-quota-notice] [--layout root|docs] [--plan <計畫檔>] [--dry-run]
```

- 文件位置（`--layout`）：全新專案預設 `docs`，`STATE.md`、`DECISIONS.md`、`QUESTIONS.md`、`ROADMAP.md`、`ROADMAP/`、`DESIGN.md` 建在 `docs/` 底下，`CLAUDE.md` 匯入 `@docs/STATE.md`；根目錄已有這些檔或已裝過 kit 的專案用 `root`。記在 `.collab-kit-manifest`，裝過之後不能切換（腳本不搬既有檔）。下面寫的這些檔名，`docs` 配置時都在 `docs/` 底下
- 重裝已裝過 kit 的專案：先跑 `python3 <本 skill 目錄>/scripts/plan.py --project <專案根目錄> --json <專案外的暫存檔>`，看摘要。`same`／`update`／`create` 照裝；`keep-local`（只有專案改過）與 `conflict`（兩邊都改）把摘要裡的檔名與差異列給 user。再用 `--plan <同一份計畫檔>` 安裝：計畫之後 kit 版本、安裝選項或任一檔變了會中止。`--plan` 只用於選項不變的重裝；要改選項（含 `--no-hooks`、`--remove-hooks`）就不帶 `--plan`，`keep-local`、`conflict` 的檔不覆寫
- 額度提醒 mod（只給 Claude Code，預設裝，不另外問）：5 小時額度已用 50% 起減少非必要探索，75% 起擋下新子代理，90% 起審查只讀結論，97% 與每週 99% 收尾寫交接、不 commit；重設前 30 分鐘內不送新提醒。裝完在回報裡告訴 user 它會擋子代理；不要的專案加 `--no-quota-notice`（已裝的要刪 `.claude/skills/quota-notice/` 才停用）
- kit 新版偵測（隨 hook）：每個 session 開工時向安裝清單記的上游（`git ls-remote`，最多等 4 秒，連不上就略過）查版本，有新版就要 agent 問 user「安裝／稍後／略過此版本」。略過只記在這台電腦的 `.git/`。`--no-hooks` 的專案不檢查；已安裝的專案要重裝一次才會開始檢查
- `--remove-hooks`：移除先前裝的 hook（設定裡的項目、安裝清單列過的 `tools/hooks/` kit 腳本、kit 裝的 `pre-commit`；專案改過的先備份）。會刪檔，只在 user 明說要移除 hook 時用。`--no-hooks` 只是這次不裝，不移除

- 第一次安裝（`.collab-kit-manifest` 沒有 `# option:` 行）先用內建問答工具一次問 user 兩題：要不要裝 hook、介面給誰用。介面設計文件預設安裝，user 說不要才加 `--no-design`。依答案加 `--no-hooks`，受眾寫進 `docs/uiux-exploration.md` 第 7 節。選項由腳本記在 `.collab-kit-manifest`，重裝時沿用，不再問也不重新判斷（報告的〈安裝選項〉列出值與來源）；這兩題以外的事不另外問，但授權、衝突、資料遺失風險照常要問。裝了 design 時：（1）在 `STATE.md` 檔案地圖加一列 `DESIGN.md`，寫明「涉及 UI、UX、樣式、版面或視覺元件時先讀」，讓 UI 工作找得到它（`AGENTS.md` 是 kit 擁有，不為此改）；（2）`docs/uiux-exploration.md` 第 7 節「本專案情境」其餘若還是模板佔位，依 `docs/spec.md` 與原始碼填寫，已填過的內容保留不動，取不到的在 `QUESTIONS.md` 開題。`DESIGN.md` 要 user 明確同意這次修改才改，照 `AGENTS.md`〈禁止，除非 user 主動要求〉
- 預設同時安裝 hook 與 git `pre-commit`（見步驟 5），`--project` 必須是 git 專案的頂層目錄。不是 git 專案、或 user 不要 hook 時加 `--no-hooks`
- 規則一律寫進 `AGENTS.md`，內容不同時舊檔留成 `AGENTS.md.bak`
- 預檢：`CLAUDE.md` 或 `AGENTS.md` 是 symlink、兩者是同一個檔（硬連結）、任何要寫的檔是目錄或斷掉的 symlink、任何要寫的路徑經過 symlink 目錄（如 `docs`、`tools/hooks`、`.claude`）、`docs/procedures/` 的檔、`.collab-kit-version` 或 `.collab-kit-manifest` 是 symlink 時，腳本中止（結束碼 3），不寫任何東西（含 `--dry-run`）。把問題清單轉給 user 處理。`.bak` 已存在時不覆蓋，改用 `.bak.1`、`.bak.2`
- `CLAUDE.md` 不存在：新建成 `@AGENTS.md` 與 `@STATE.md` 兩行
- `CLAUDE.md` 已有單獨一行 `@<路徑>` 匯入：保留原內容，只補缺的 `@AGENTS.md`、`@STATE.md`。原本匯入的其他檔不動；其中若有舊版規則全文，回報會提醒手動移除
- `CLAUDE.md` 沒有任何 `@` 匯入（規則直接寫在裡面）：換成兩行匯入，舊檔留成 `CLAUDE.md.bak`
- `.collab-kit-version` 是規則全文、程序檔、hook 檔與安裝腳本（`install.sh`、`merge_hooks.py`、`plan.py`）的內容雜湊。腳本回報印出舊值與新值
- `--backup-dir <目錄>`：所有舊檔（規則檔、`CLAUDE.md`、hook 設定、自己裝的 `pre-commit`）改備份到 `<目錄>/<專案相對路徑>`，專案內不留 `.bak`；同名已存在就用 `.1`、`.2`，並在 `<目錄>/index.md` 記一行。目錄必須在專案外、不可含 `.` 或 `..` 路徑段、不可經過 symlink 或一般檔（已存在的目錄裡，各 agent 的 hook 設定目錄、`git-hooks`、`index.md` 也不可是 symlink；清單見〈hook〉），否則預檢中止。Windows 路徑（`D:\...`）會先轉成 POSIX 形式。user 指定備份位置時才加
- `.collab-kit-manifest` 列出 kit 擁有的檔與內容雜湊，不算進版本戳。舊清單裡有、kit 已不再出貨的檔，回報會列成「孤兒」並分「內容未改」「專案已改」。腳本不刪孤兒；把清單轉給 user，搬移或刪除由 user 逐檔決定
- `--dry-run` 只印出會做什麼（含會備份到哪、有哪些孤兒），不建備份目錄、不寫清單

## 步驟 2：填 `STATE.md`

這個檔還是模板（含 `<` 開頭的佔位字）時，照已知事實填：

- **目標**：從 README、`docs/spec.md`、user 在對話中的說法取得。取不到就在 `QUESTIONS.md` 開一題，不猜
- **生效中的契約**：只寫現在綁住工作的約束。沒有就留空表
- **下一步**、**測試**：填得出來才填
- 上限 6 KiB。不寫沿革、不寫測試數字

## 步驟 3：填 `docs/project-rules.md`

這個檔只有開頭註解時，唯讀偵測後寫進去：

- **目錄**：Python 目錄（`pyproject.toml` 所在）、前端目錄
- **驗證指令**：內層（`package.json` 的 `scripts.test`、`pytest.ini`／`pyproject.toml`、`Makefile`、`cargo test`、`go test ./...`）、
  user 層（Playwright、Cypress、WebDriver、對真執行檔跑的整合測試）、真依賴與替身
- **開發服務埠**：推送前要確認沒人佔的埠
- **專案專屬工具**：例如 `tools/outline.py` 在本專案的執行方式

偵測到什麼寫什麼。偵測不到 user 層時不用內層測試填，在 `QUESTIONS.md` 開一題。
確認不適用的層寫「不適用」加理由。測試數字不寫進任何檔，寫在 commit message。
需要新增相依套件時只開題，不安裝。
授權類內容（push `main` / `master` 放行、外部工具、額度上限）不偵測、不推論，只在 user 明示後才寫入。

## 步驟 4：處理 `.bak` 與被覆寫的程序檔

規則檔或 `CLAUDE.md` 留了 `.bak`（用了 `--backup-dir` 時是備份目錄裡的同名檔）時，逐段看舊檔：

- 本專案的目錄、指令、專案專屬規則 → 搬進 `docs/project-rules.md`。通用規則不搬
- 專案的目標、現階段、目前綁住工作的約束 → 搬進 `STATE.md`
- `CLAUDE.md.bak` 裡除了規則以外的 `@` 匯入 → 加回 `CLAUDE.md`，排在 `@STATE.md` 之後
- 授權類內容（push `main` / `master` 放行、外部工具、額度上限）一律不搬，列出哪些行沒搬，由 user 決定是否寫入

搬完告訴 user 哪些行搬到哪、`.bak` 可以刪。不自己刪 `.bak`。

專案若改過 `docs/procedures/` 或 `tools/hooks/`：腳本覆寫前先把舊檔備份，報告該列寫「專案改過：舊檔留成 <備份路徑>，+a／-d 行」。照備份比對，把專案專屬的部分搬進 `docs/project-rules.md`，在回報列出。

更新 kit 後，若既有 `QUESTIONS.md` 要求每題預寫，提示改用提問程序，保留所有待決題。若專案既有 `docs/cold-review.md` 與新版收尾程序的審查收尾條件不一致，列出具體差異與建議修改，由 user 決定是否同步。保留專案自行設定的審查工具、額度與授權，不整份覆寫。

## 步驟 5：hook（預設安裝）

`install.sh` 預設就裝 hook，會改專案的 `.claude/settings.json`、`.codex/hooks.json`、`.agents/hooks.json` 與 git 的 `pre-commit`、`pre-push`。user 不要 hook、或專案不是 git 專案時加 `--no-hooks`。`--with-hooks` 是舊參數，現在等同預設。

```bash
bash <本 skill 目錄>/scripts/install.sh --project <專案根目錄> [--allow-push-main | --no-hooks] [--dry-run]
```

- 安裝內容：`tools/hooks/`（共用核心、各家工具的差異、git 保護、文件檢查）；三份設定的 hooks 區塊（冪等合併，舊檔留 `.bak` 或備份到 `--backup-dir`，其他設定不動）；git `pre-commit`（已有別人的 hook 就不覆蓋）
- hook 做什麼：`SessionStart` 在 `QUESTIONS.md` 有未答題時要求開工前用內建問答工具全部問完（與本輪無關的也問，答案排進之後的工作），並記下開工基線；只給 Codex 另注入 `STATE.md`（Claude 已由 `CLAUDE.md` 載入）。三個事件（`SessionStart`、`UserPromptSubmit`、`Stop`）共用 session 清單：把 user 在這個 session 的要求、待做與等候的事，在上下文壓縮後與每則訊息帶回來，結束回合時還有待做就擋一次。`PreToolUse` 的 Bash：push 到 `main` / `master`／預設分支與 force push 需要 user 同意、擋 `file://` 開本機頁面、同一 session 第一次跑全套測試先擋一次（清單在 `docs/testing.md` 的 `collab:full-suite` 註解）、Windows 上含反斜線的 `sed -i`／`perl -i` 先擋一次。檔案工具碰 `.env`、金鑰憑證檔需要 user 同意（Bash 讀 `.env`、改受保護檔不擋）；Claude 開代理時（含寫在 workflow 裡的）Haiku 與每則 user 訊息 3 個以內的 Sonnet 放行，Opus、fork、更多或數不出幾個的 Sonnet 要引用 user 的原話登記同意，沒寫模型就退回；改受保護檔（`AGENTS.md`、`docs/procedures/*.md`、`docs/spec.md`、`DESIGN.md`）分兩步（同一 session、同一組檔案計次）：第 1 次先擋，規則檔要 agent 想想有沒有更適合的位置（`docs/project-rules.md`、`STATE.md`、`DECISIONS.md`，或寫進 `QUESTIONS.md` 提議回提 kit），契約檔要 agent 確認 user 已明確同意；還沒問過 user 時不重試、不停下來等，開成 `QUESTIONS.md` 的一題，先做其他工作再一起問。第 2 次起 Claude 回 `ask` 由 user 在權限提示決定，Codex 不支援 `ask`，第 2 次仍擋，user 已在問答裡同意時第 3 次放行。每則 user 訊息先備份被 git 忽略的 `data/` 與資料庫檔，shell 指令跑完發現變了就告訴 agent 備份在哪；`PostToolUse` 記下檔案工具改過的檔，shell 指令同一程式先失敗、後用不同指令成功時記一筆成功方法候選（等 user 要求整理成功方法時判斷，結束碼欄位未實機驗證）；`Stop` 在本 session 用檔案工具改過的檔還沒 commit 時擋一次結束回合，提醒照 `docs/procedures/close-round.md` 收尾（同一批編輯只提醒一次；開工後 shell 改的檔、`ROADMAP` 新增的行只順便列出，不單獨擋）；另外擋一次的是本 session 還沒列給 user 的 `QUESTIONS.md` 未答題（要 agent 結束前用問答工具問完，每題只提醒一次）；每次觸發都記下時間，`python3 tools/hooks/collab_hook.py --health` 印出兩邊最後觸發時間；`pre-commit` 檢查 Markdown 不超過 32 KiB、`STATE.md` 不超過 6 KiB、`CLAUDE.md` 有匯入、產生區塊（`<!-- generated: 名稱 -->`）等於 `tools/gen/<名稱>.py` 的輸出（擋 commit），文件引用的路徑不存在只警告
- `file://` 攔截的範圍：Bash／PowerShell 指令中，open、start、xdg-open、explorer、chrome、msedge、firefox 等開啟程式的參數含 `file://`（含 `sh -c`、`cmd /c`、`powershell -Command` 內一層）；名稱含 browser、playwright、devtools、cua_repl 的 MCP 工具，除了 `text`、`value`、`key` 等頁面輸入欄位以外的參數含 `file://`。引號內的文字、頁面輸入的文字不擋。不解析 `$(...)`、變數、heredoc，也不攔腳本語言自己開頁面；這是護欄，不是安全邊界
- 專案已在 `docs/project-rules.md` 明寫放行 push `main` / `master` 時加 `--allow-push-main`（不能和 `--no-hooks` 併用）（force push 與檔案工具的保護仍擋）。這是 user 在安裝時的明示決定，不要自己判斷
- 需要 user 同意的動作（push `main` / `master`、force push、密鑰檔、受保護檔第 2 次起）：Claude 回 ask，由 user 在權限提示按允許後 agent 執行；Codex 不支援 ask 一律 deny，push 與密鑰檔由 user 同意後自己執行。`docs/spec.md`、`DESIGN.md` 還沒取得同意時，agent 把修改後的完整內容寫進 `<檔名>.proposed.md` 並在 `QUESTIONS.md` 開一題，user 同意後由 agent 改原檔
- 預檢（`--project` 不是 git 頂層目錄、symlink、硬連結、目錄、斷掉的 symlink、git hooks 目錄不是目錄、既有設定檔不是可合併的 JSON）有問題時中止，結束碼 3，不寫任何東西
- **裝完把回報的〈安裝的 hook〉段原樣列給 user**：每個 hook 的事件、matcher、作用與所在設定檔，加上 git `pre-commit`；用了 `--no-hooks` 時回報寫「未安裝 hook」，也照實告訴 user
- 裝完告訴 user：Codex 要開 `/hooks` 核准這些 hook 才會執行（專案未受信任、hook 定義變動、`codex exec` 非互動、管理員關閉時會靜默失效，見 README〈Codex 端：裝了不一定生效〉）；Claude Code 要接受專案信任對話框。hook 只是護欄，兩邊逾時或出錯時工具都會照常執行；Codex 端行為未經實機驗證。

## 完成後回報

- `AGENTS.md`、`CLAUDE.md` 各自有沒有留 `.bak`（含 `.bak.N`）；`CLAUDE.md` 是補行，還是整份換成兩行；腳本「注意」行列出的其他匯入檔（原文轉給 user，請 user 手動移除其中的舊規則全文）
- 版本戳的舊值與新值；用了 `--backup-dir` 時，備份目錄的位置
- 回報裡的「孤兒」逐項原文轉給 user，不自己搬或刪
- 哪些新建、哪些已存在、哪些被覆寫
- 步驟 2、3 各項填了什麼，有沒有開成 `QUESTIONS.md` 的題
- 步驟 4：哪些行搬到哪、哪些授權行沒搬、從程序檔與 hook 檔的備份（報告寫「專案改過：舊檔留成」）搬了什麼、`.bak` 可以刪
- **建立或修改的檔案裡，有哪些命中 `.gitignore`**
- 回報〈安裝的 hook〉段原樣列給 user（裝了哪些 hook、在哪個設定檔；`--no-hooks` 時是「未安裝 hook」）
