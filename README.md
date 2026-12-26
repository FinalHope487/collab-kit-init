# collab-kit-init

一個 [Claude Code Skill](https://docs.claude.com/en/docs/claude-code/skills)：在專案根目錄初始化一整套人機協作規則與骨架。

手動觸發。其他專案、其他 session 不載入、不佔 token。

## 設計

每個檔和每個步驟都要答得出：「誰讀它，讀完會做什麼不一樣的事？」答不出來就不裝。

- **開工只先讀兩個檔**（有 `CLAUDE.md` 匯入的平台自動載入）：規則檔（不隨進度改變的規則）與 `STATE.md`（專案現況）。
- **程序條件成立才讀**：提問、驗證、改資料格式、委派、收尾、雜務各一個檔，規則檔裡只有一張觸發表。
- **一件事只有一個家**：其餘位置用路徑加編號指過去。對 user 的訊息相反，直接寫內容。
- **現行檔只寫生效中的事**：理由與沿革留在 git。
- **kit 的檔與專案的檔分開**：升級只覆寫 kit 的檔。

## 它會建立什麼

kit 擁有，每次安裝整份覆寫：

| 檔案 | 作用 |
|---|---|
| 規則檔 | 一律是 `AGENTS.md`，只讀 `AGENTS.md` 的 agent 也讀得到。內容是 `assets/agents-rules.md` 全文。內容不同時舊檔留成 `.bak` |
| `docs/procedures/` | `questions.md`、`verification.md`、`data-format.md`、`model-selection.md`、`delegation.md`、`workflow.md`、`close-round.md`、`chores.md` |
| `.collab-kit-version` | 規則全文加程序檔的內容雜湊（12 位）。兩個專案的值相同，代表裝的是同一版 |

專案擁有，缺才建，已存在不覆蓋：

| 檔案 | 作用 |
|---|---|
| `CLAUDE.md` | 匯入 `AGENTS.md` 與 `STATE.md`。不存在就新建；已有 `@` 匯入時保留原內容，只補缺的行；完全沒有 `@` 匯入（規則寫在裡面）時換成兩行匯入並留 `.bak`，這是本表唯一會動既有檔的情況 |
| `STATE.md` | 目標、生效中的契約、下一步、停損訊號、檔案地圖、測試指令。上限 6 KiB |
| `DECISIONS.md` | 一個決定一行：日期、決定、決策者與 user 原話、反悔代價、釘住它的測試 |
| `QUESTIONS.md` | 需要拍板的事寫這裡，不停下來等。只放「問一次就答得完」的問題 |
| `ROADMAP.md`、`ROADMAP/later.md`、`ROADMAP/parked.md` | 未完成的待辦。做完就刪 |
| `docs/spec.md`、`docs/plans/README.md` | 公開契約與驗收；跨輪計畫的寫法 |
| `docs/project-rules.md` | 本專案專屬的目錄、驗證指令、替身、服務埠、工具執行方式，以及專案自己的規則 |
| `docs/testing.md`、`docs/cold-review.md` | 測試分層與推送前驗證；冷審查（獨立子代理優先，外部工具為選用） |
| `tools/outline.py` | 列出原始碼、`.css`、`.md` 各區塊的起訖行號；讀長檔時只讀要動的那一段 |
| `DESIGN.md`、`docs/uiux-exploration.md`、`docs/uiux-resources.md` | 預設建，加 `--no-design` 不建：介面設計規範（底線加預設風格）、user 指定的上限探索流程、外部資源索引。專案擁有，缺才建 |

用到才建、腳本不建：`docs/troubleshooting.md`（會重複出現的症狀與查法）、`docs/environment.md`（外部事實，從 `assets/environment.md` 複製）、`docs/specs/`（子規格）、`docs/spec.proposed.md`、`DESIGN.proposed.md`（user 還沒同意時，agent 寫的修改後完整內容；user 同意後由 agent 改原檔）。

## 檔案結構

```
skills/collab-kit-init/
├── SKILL.md                        安裝步驟（觸發時才載入的只有這一份）
├── scripts/install.sh              實際寫檔的腳本
├── scripts/plan.py                 重裝前的三方比對計畫（上次安裝／專案現況／新 kit），只讀不寫
├── assets/agents-rules.md          規則全文 → 規則檔
├── assets/procedures/*.md          → docs/procedures/
├── assets/STATE.md、DECISIONS.md、QUESTIONS.md、ROADMAP.md
├── assets/ROADMAP-later.md         → ROADMAP/later.md
├── assets/ROADMAP-parked.md        → ROADMAP/parked.md
├── assets/spec.md                  → docs/spec.md
├── assets/plans-README.md          → docs/plans/README.md
├── assets/project-rules.md、testing.md、cold-review.md → docs/
├── assets/outline.py               → tools/outline.py
├── assets/design/                  → DESIGN.md、docs/uiux-*.md（預設安裝，--no-design 不裝）
├── assets/agents/                  → docs/agents/（各家工具的說明檔；沒有專屬檔的工具用 generic.md）
├── assets/hooks/                   → tools/hooks/、git pre-commit 與 pre-push（預設安裝，--no-hooks 不裝）
├── assets/quota-notice/            → .claude/skills/quota-notice/（Claude Code 額度提醒 mod，預設安裝，--no-quota-notice 不裝；測試：claude plugin test）
├── scripts/merge_hooks.py          把 hooks 區塊合併進各 agent 的設定檔（見〈hook〉）
└── assets/environment.md           需要時手動複製成 docs/environment.md
```

## hook

`install.sh` 預設就裝 hook（會改專案的 `.claude/settings.json`、`.codex/hooks.json`、`.agents/hooks.json` 與 git 的 `pre-commit`、`pre-push`），加 `--no-hooks` 不裝；`--with-hooks` 是舊參數，等同預設。安裝報告的〈安裝的 hook〉段逐項列出事件、matcher、作用與設定檔，安裝的 agent 要原樣列給 user；`--no-hooks` 時寫「未安裝 hook」。**Claude Code 與 Codex 都用 hook，共用同一份核心**，兩邊相同條件執行相同動作；差異只在輸入格式（集中在 `collab_adapters.py`）與 Codex 專屬的設定。

| 項目 | 做什麼 | Claude Code 與 Codex |
|---|---|---|
| `SessionStart` | `QUESTIONS.md` 有未答題（`## Q<編號>` 標題，程式碼區塊內的不算）時，要求開始本輪任務前先用內建問答工具全部問完，與本輪無關的也問，答案排進之後的工作；上下文壓縮（`compact`）時不注入。記下開工基線（HEAD 與當下未提交的檔，放在 git 目錄的 `collab-baseline`，同一 session 只記第一次）給 `Stop` 比對。只給 Codex：把 `STATE.md` 注入上下文，註明當輪要求優先、〈下一步〉不授權自動開工；超過 6 KiB 或〈目標〉〈下一步〉缺少、重複、空白時附警告 | 兩邊都裝（Claude 的 matcher 是 `startup\|resume\|clear\|compact`）。`STATE.md` 只注入給 Codex：Claude 已由 `CLAUDE.md` 的 `@STATE.md` 載入，再注入是重複。Codex 另設 `additionalContextLimit` |
| `SessionStart`＋`UserPromptSubmit`＋`Stop`（session 清單） | 讓 user 在 session 中說過的要求、還沒做完的事、在等的人，不因上下文壓縮或換話題而消失。agent 用 `collab_hook.py --note` 記三種項目：要求（只在這個 session 有效）、待做、等候，存在 `.git/collab-session/`，不進工作樹。過時的項目 agent 可以自己劃掉，但要分兩步：第一次只列出原文、依種類提問並給確認碼，想過再帶確認碼執行；劃掉的原因留在紀錄裡。壓縮後與每則 user 訊息都把清單帶回上下文；結束回合時還有待做就擋一次（每則 user 訊息之後最多一次）；開新 session 時列出別的 session 沒做完的待做與等候，要 agent 問 user 怎麼處理 | 兩邊都裝。記不記得下來仍靠 agent 判讀訊息，hook 只負責提醒記、把記下的帶回來。做到一半插入的訊息會不會觸發 `UserPromptSubmit` 依平台而定，未實機驗證 |
| `PreToolUse`（Bash） | push 到 `main` / `master`／預設分支與 force push 需要 user 同意（先剝掉重導向與 `-o` 等帶值選項再解析）；用 `file://` 開本機頁面擋下；跑全套測試（`docs/testing.md` 的 `<!-- collab:full-suite: 指令 -->` 清單，加上不帶範圍的 `pytest`、`npm test`、`cargo test`、`go test ./...`、`make test` 等）同一 session 同一指令第 1 次擋下，要 agent 確認本輪需要全套，再執行一次放行；Windows 上含反斜線的 `sed -i`／`perl -i` 第 1 次擋下，建議改用腳本檔或編輯工具 | 完全共用 |
| `PreToolUse`（開代理，只有 Claude） | 照 `AGENTS.md`〈用最省的做法〉把關：Haiku 與每則 user 訊息 3 個以內的 Sonnet 放行，沒填 model 擋下要求明填；`Workflow` 看腳本裡寫的模型，用同一套標準。Opus 等其他模型、fork、超過 3 個或寫在迴圈裡數不出幾個的 Sonnet、看不出模型的 `Workflow` 要 user 同意（開著 ultracode 也一樣）：agent 用 `--note <清單代碼> allow` 附上 user 的原話，hook 核對那是 user 最新訊息或問答回答裡的完整詞句才放行；workflow 腳本裡有 `agent()` 沒寫 `model` 就直接退回；每則訊息每種只能登記一次，用完個數或 user 再說話就失效。user 這一輪叫 agent 推 main 時也用同一個方式放行。核對用的訊息全文存在 `.git/collab-session/`，只留最新一則。要同意的 workflow，同意一次就是整個 workflow |
| `PreToolUse`（檔案工具） | 碰 `.env` 與金鑰憑證檔需要 user 同意。受保護檔分兩步（同一 session、同一組檔案計次）：kit 擁有的 `AGENTS.md`、`docs/procedures/*.md`，以及公開契約與介面規範 `docs/spec.md`、`DESIGN.md`。第 1 次擋下：規則檔要 agent 想想有沒有更適合的位置（`docs/project-rules.md`、`STATE.md`、`DECISIONS.md`，或寫進 `QUESTIONS.md` 提議回提 kit），契約檔要 agent 確認 user 已明確同意這次修改；理由另寫還沒問過 user 時的做法：不重試、不停下來等，在 `QUESTIONS.md` 開一題（`docs/spec.md`、`DESIGN.md` 另寫 `<檔名>.proposed.md`），先做不依賴它的工作，做完和其他題一起問。第 2 次起 Claude 回 `ask` 由 user 在權限提示決定；Codex 不支援 `ask`，第 2 次仍擋並說明 user 已在問答裡同意就再改一次，第 3 次放行 | 核心共用；Claude 取 `tool_input.file_path`（`Edit`／`Write`／`Read`），Codex 從 `apply_patch` 的 patch 文字解析路徑，差異集中在 `collab_adapters.py` |
| `UserPromptSubmit`＋`PreToolUse`＋`PostToolUse`（真實資料） | 每則 user 訊息先備份被 git 忽略的 `data/` 檔案與資料庫檔（`.db`、`.sqlite`、`.sqlite3`）到 `.git/collab-data/`，每檔留 5 份；整個被忽略的資料夾只看最上層，路徑含 e2e、test、demo、cache 等字的與金鑰憑證檔略過；shell 指令跑完發現內容變了，就告訴 agent 哪個檔變了、開始時與現在的內容各存在哪，確定是自己試跑造成的才還原。專案有這類資料時（看這一輪備份時記下的檔名清單，不重掃 git），在專案裡執行專案自己的程式（`python`、`node`、`uv run`、`npx tsx`、`npm run` 跑到根目錄內的腳本或模組，`python -c` 只在內容提到資料檔時）會先擋一次，請 agent 複製到暫存資料夾跑；同一支腳本每個 session 只擋一次，原指令再跑一次就放行。測試指令整個 session 只擋一次，和全套測試提醒同時成立時合成一次。cwd 或腳本在專案外、目錄含變數而判斷不出、`tools/hooks/`、`tools/outline.py`、lint／型別檢查／建置都不擋；直接打套件的指令名稱（例如 `uv run mytool`）認不出來。這是提醒不是保護。`data/` 超過 50 個檔時只顧資料庫；單檔超過 5 MB 的、或正在使用中的 SQLite（有內容的 `-wal`）不備份，也不提醒。 |
| `PostToolUse`＋`Stop`（收尾提醒） | 記下本 session 用檔案工具改過的檔（紀錄在 `.git/collab-close-round/`，不進工作樹）；shell 指令同一程式先失敗、後用不同指令成功時，記一筆成功方法候選到 `.git/collab-recipes/`（只記指令、平台、時間；只在要求整理成功方法時判斷要不要寫進 `docs/troubleshooting.md`；兩邊的結束碼欄位未實機驗證，拿不到就不記）；結束回合時還有沒 commit 的就擋一次，提醒照 `docs/procedures/close-round.md` 收尾；同一批編輯只提醒一次，再改過才再提醒。本來就要擋時順便列出：開工後才變成未提交、不在檔案工具紀錄裡的檔（shell 或別的 session 改的），以及開工後 `ROADMAP.md`、`ROADMAP/` 新增的行（要 agent 逐條確認是否本輪該做）；這兩項多半是別的 session 造成的，不單獨擋，免得沒事也續跑一次、浪費額度。`QUESTIONS.md` 有本 session 開工注入或先前提醒都沒列過的未答題時，也擋一次，要 agent 結束前用內建問答工具問完（每題同一 session 只提醒一次；按停止時不會問，下次開工由 `SessionStart` 補問）。已續跑過一次（`stop_hook_active`）或只是等背景工作時不擋；不 commit、不 push。中斷時的改動抓不到 | 核心共用；Claude 記 `Edit`／`Write`／`MultiEdit`／`NotebookEdit`，Codex 記 `apply_patch`。`Stop` 一律輸出 JSON |
| git `pre-push` | 推 `main`／`master`／預設分支（`--allow-push-main` 時不擋）、force push、刪除遠端的這些分支要 user 同意。人在終端機會問一次；agent 沒有終端機，直接擋下，附上 `COLLAB_USER_OK='user 的原話'` 才放行並記在 `.git/collab-user-ok.log`。任何工具都有效；原話是不是真的，腳本查不出來 |
| git `pre-commit` | 新增金鑰檔或金鑰內容擋下（放行方式同上）；Markdown 不超過 32 KiB、`STATE.md` 不超過 6 KiB、`CLAUDE.md` 有匯入 `AGENTS.md` 與 `STATE.md`、產生區塊（`<!-- generated: 名稱 -->` 到 `<!-- /generated: 名稱 -->`）等於 `tools/gen/<名稱>.py` 的輸出（擋 commit）；文件引用的路徑不存在、產生腳本不存在（只警告） | 與 agent 無關，人與兩個 agent 都適用 |

- 需要 user 同意的動作（push `main` / `master`／預設分支、force push、密鑰檔、受保護檔第 2 次起）：Claude 回 `ask`，user 在原生權限提示按允許後由 agent 執行。Codex 的 `PreToolUse` 不支援 `ask`（回 `ask` 會讓工具照樣執行），一律 `deny`：push 與密鑰檔要 agent 用內建問答工具問 user，user 同意後由 user 自己執行；受保護檔 user 在問答裡同意後，agent 再改一次即放行。
- `docs/spec.md`、`DESIGN.md` 還沒取得同意時，agent 把修改後的完整內容寫進 `<檔名>.proposed.md`（不受擋），並在 `QUESTIONS.md` 開一題；user 同意後由 agent 改原檔。
- 專案已明寫放行 push `main` / `master` 時加 `--allow-push-main`（force push 與檔案工具的保護仍擋；不能和 `--no-hooks` 併用）。
- **長期授權**：不想每次都被問的事，記在 `~/.collab-kit/grants.json`，所有專案、對話與 agent 共用，不進任何 repo。
  - `python3 tools/hooks/grants.py` 列出；`add allow push-main 'github.com/你的帳號/*' '原話'` 加入；`add ask …` 設例外（以較嚴的為準）；`remove <編號>` 撤銷，馬上生效。
  - 可授權的只有四件：`push-main`（hook 與 git 都會照它放行）、`merge-main`、`private-repo`、`kit-upgrade`（後三件靠 agent 照規則做）。force push、刪除、金鑰、花錢、對外發訊息不能長期授權。
  - agent 要加入時，Claude 會跳出同意視窗，Codex 與 agy 要由你自己執行；撤銷不用問（撤銷「照樣要問」的例外除外，那等於放寬）。範圍一定要寫明帳號，不能授權到所有人的 repo；`git -c`、`--repo`、中途換資料夾這類讓 hook 看不準推去哪裡的寫法照舊會問。做法參考 Codex 的 rules（允許、要問，以較嚴的為準），但記的是「動作＋範圍」，不是整串指令。
- 停用：`--no-hooks` 只是這次不裝；要移除先前裝的 hook 用 `--remove-hooks`（拿掉兩份設定裡我們的項目、刪安裝清單列過的 `tools/hooks/` kit 腳本與 kit 裝的 `pre-commit`，專案改過的先備份；之後重裝沿用不裝）。
- 有沒有生效：每次 hook 觸發都把時間記進 `.git/collab-heartbeat/<agent>`；`python3 tools/hooks/collab_hook.py --health` 印出兩邊最後觸發時間，從沒觸發過印「未觸發」。安裝報告最後也會印一次。
- Bash 的 `command` 若是陣列（有些 shell 工具版本如此）會逐項加引號接成字串再檢查；型別異常的輸入一律放行且不崩潰。
- **不在 hook 範圍**（已實測會放行）：git 別名（`git -c alias.p=push p origin main`）、包在腳本或 `make` 目標裡的 push（`make deploy`）、直譯器內呼叫 git；另外 MCP 工具（例如 GitHub 的 `push_files`、`create_or_update_file`、`merge_pull_request` 可以不經 `git push` 直接動 `main` / `master`）不在 matcher 內，兩個 agent 都一樣。`/usr/bin/git push`、`git -C . push` 則會擋。Codex 若以 shell 包裝 `apply_patch`，官方頁面沒有說明這條路徑是否經過檔案保護。Claude Code 另有靜態的 `permissions.deny` 規則，比 hook 強（deny 優先、涵蓋 Bash 的 `cat`／`sed`／`tee`／重導向、解析 symlink、不會逾時放行），但刻意不用：兩邊要共用同一份核心、行為一致；有需要的專案可以自己加在 `.claude/settings.json` 的 `permissions.deny`。
- 刻意不做：不用正規表示式去猜 Bash 指令會不會改檔或讀 `.env`（又誤擋又漏擋，而且 hook 本來就不是邊界）。Bash 讀 `.env`、改受保護檔不會被擋，靠規則約束；受保護檔只看檔案工具的路徑。
- 安裝 hook 要求 `--project` 是 git 專案的頂層目錄：hook 與 `pre-commit` 都以 git 根目錄定位腳本，裝在子目錄會全部失效，預檢會中止（不是 git 專案就加 `--no-hooks`）。
- Claude Code：互動 session 要先接受專案信任對話框，設定檔裡的 hook 才會執行。
- hook 只是護欄：兩邊的文件都說明 hook 逾時或出錯時工具會照常執行。腳本出錯一律以結束碼 1 收場，不用結束碼 2（兩邊都當成「阻擋」）。
- 需要 `python3`（3.7 以上）與 POSIX `sh`；不支援 Windows 的 `commandWindows`。Codex 端的行為依官方文件模擬驗證，未經 Codex 實機測試。

### 哪些工具實測過

| 工具 | hook | 狀態 |
|---|---|---|
| Claude Code | `.claude/settings.json` | 日常使用中 |
| Codex | `.codex/hooks.json` | 依官方文件模擬；開子代理的把關沒有在實機確認 |
| agy（Antigravity） | `.agents/hooks.json` | 依官方文件撰寫，沒有在實機確認 |
| 其他工具 | 沒有 hook | 開工與收尾自己跑 `collab_hook.py --start`、`--finish`，加上 git 自己的保護 |

用 `python3 tools/hooks/collab_hook.py --health` 看每家最後一次觸發的時間；沒觸發就照 `docs/agents/generic.md` 做。

### Codex 端：裝了不一定生效

下列情況 hook 會**靜默失效**，沒有錯誤訊息，使用者會以為有護欄：

1. **專案沒有被 Codex 信任。** 專案層的 `.codex/hooks.json` 只在受信任的專案載入。
2. **hook 定義變動後要重新核准。** Codex 以 hook 定義的雜湊記錄信任，新的或變動的 hook 會被標為待審並略過，直到在 `/hooks` 核准。重跑 `install.sh`（hook 有改時）、改 `--allow-push-main` 都會讓雜湊改變。
3. **非互動執行（`codex exec`、CI）沒有人可以核准。** 官方文件說明的做法是先核准過，或明確用 `--dangerously-bypass-hook-trust`；沒有核准的 hook 不會執行。非互動模式下已核准的 hook 是否照常載入，我沒有驗證。
4. **管理員可以關掉。** 設定 `[features].hooks = false`，或 `allow_managed_hooks_only = true`（只載入管理員的 hook，略過專案與使用者的 hook）。

裝完以後，在 Codex 開 `/hooks` 確認列出 collab 的 hook 且已核准。預設沙箱把 `<專案>/.git`、`.codex`、`.agents` 視為唯讀：agent 在沙箱內改不了 hook 設定，但在沙箱內 `git commit` 也需要升權。

### Codex 端：`AGENTS.md` 有 32 KiB 上限

Codex 從專案根目錄往下，把沿途每一層的 `AGENTS.md`（含 `AGENTS.override.md`）串接成一份指示，「combined size reaches the limit defined by `project_doc_max_bytes` (32 KiB by default)」就停止加入後面的檔。這個 kit 的規則檔約 13.1 KiB，所以：

- 專案子目錄自己的 `AGENTS.md` 不要太大，否則後面的內容（越靠近工作目錄越晚加入）會被截掉。
- 專案專屬的規則寫進 `docs/project-rules.md`，不要都塞進 `AGENTS.md`。
- 需要時可在 Codex 設定調高 `project_doc_max_bytes`。

## 改規則的流程

規則全文只有一份：`assets/agents-rules.md`。

1. 在 kit 改 `assets/agents-rules.md` 或 `assets/procedures/`。
2. 跑測試。
3. 對每個要更新的專案重跑 `install.sh`。比對 `.collab-kit-version` 可知哪些專案還沒更新。

不要在專案裡直接改規則檔或 `docs/procedures/`：下次安裝會被覆寫。專案專屬的規則寫進 `docs/project-rules.md`。

## 沒有唯一正解時，如何驗證方法有效

先把「有用」寫成能被推翻的預測。例如，改寫選測規則後，agent 能省下無關測試，同時補齊必要驗證。答案可以不同，判準要能區分成功、失敗和證據不足。

1. **先定判準和停止點。** 寫下要改善的結果、不能犧牲的底線、可接受成本、試幾次及何時判定無效。主觀品質用具體樣本並排盲評，記下誰判斷、理由和分歧。
2. **保留原做法當對照。** 固定任務、版本、工具與可見資訊，只換待驗的方法。用新上下文獨立重做，別把預期答案寫進題目。事先留幾題不參與調整，最後再用。
3. **設計會讓決策翻轉的反例。** 例如測試中斷後，只改失敗案例的專用資料。必要的瀏覽器驗證若被中斷擋下，就補跑；若已獨立通過且輸入未變，就沿用。兩題都少跑的做法會漏驗，兩題都重跑也浪費時間。
4. **按主張收證據。** 看回答能驗證判斷，查實際命令和結果才能驗證執行。要說省時，就比較同環境的耗時，也記下漏驗、返工和額外成本。
5. **分開報告重現性與效益。** 逐題列出前後命中數、總次數、失敗例和適用範圍。每次都做錯也很穩定。小樣本全過只表示這批一致。調整方法後另開一批，保留先前失敗，再看沒用來調整的題目能否重現改善。

只在需要評估方法時做這項比較，依既有授權與預算選規模，不加入日常建置。

## 測試

```bash
bash tests/test_install.sh      # 只跑安裝腳本，不串接 hook 測試
python3 tests/test_hooks.py     # 只跑 hook、pre-commit 與 hook 安裝
```

對暫存目錄真跑 `install.sh`，斷言：該建的檔都建了、規則檔與程序檔逐字等於 assets、
裝進專案的文件引用的路徑全部存在、專案擁有的既有檔不被覆蓋、程序檔與版本戳會被覆寫、重跑不重複加行、`--dry-run` 不寫檔。

## 安裝

複製 `skills/collab-kit-init/` 整個目錄（含 `assets/` 與 `scripts/`）到目標專案的
`.claude/skills/` 或 `skills/` 下，再手動觸發這個 skill。
完整步驟見 [`skills/collab-kit-init/SKILL.md`](skills/collab-kit-init/SKILL.md)。
