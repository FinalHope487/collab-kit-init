# 開發 collab-kit-init

給改 kit 本身的人。怎麼安裝與使用見 [README](README.md)。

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
├── scripts/merge_hooks.py          把 hooks 區塊合併進各 agent 的設定檔（見 README〈hook〉）
└── assets/environment.md           需要時手動複製成 docs/environment.md
```

## 改規則的流程

規則全文只有一份：`assets/agents-rules.md`。

1. 在 kit 改 `assets/agents-rules.md` 或 `assets/procedures/`。
2. 跑測試。
3. 對每個要更新的專案重跑 `install.sh`。比對 `.collab-kit-version` 可知哪些專案還沒更新。

不要在專案裡直接改規則檔或 `docs/procedures/`：下次安裝會被覆寫。專案專屬的規則寫進 `docs/project-rules.md`。

## 測試

```bash
bash tests/test_install.sh      # 只跑安裝腳本，不串接 hook 測試
python3 tests/test_hooks.py     # 只跑 hook、pre-commit 與 hook 安裝
```

對暫存目錄真跑 `install.sh`，斷言：該建的檔都建了、規則檔與程序檔逐字等於 assets、
裝進專案的文件引用的路徑全部存在、專案擁有的既有檔不被覆蓋、程序檔與版本戳會被覆寫、重跑不重複加行、`--dry-run` 不寫檔。

## 沒有唯一正解時，如何驗證方法有效

先把「有用」寫成能被推翻的預測。例如，改寫選測規則後，agent 能省下無關測試，同時補齊必要驗證。答案可以不同，判準要能區分成功、失敗和證據不足。

1. **先定判準和停止點。** 寫下要改善的結果、不能犧牲的底線、可接受成本、試幾次及何時判定無效。主觀品質用具體樣本並排盲評，記下誰判斷、理由和分歧。
2. **保留原做法當對照。** 固定任務、版本、工具與可見資訊，只換待驗的方法。用新上下文獨立重做，別把預期答案寫進題目。事先留幾題不參與調整，最後再用。
3. **設計會讓決策翻轉的反例。** 例如測試中斷後，只改失敗案例的專用資料。必要的瀏覽器驗證若被中斷擋下，就補跑；若已獨立通過且輸入未變，就沿用。兩題都少跑的做法會漏驗，兩題都重跑也浪費時間。
4. **按主張收證據。** 看回答能驗證判斷，查實際命令和結果才能驗證執行。要說省時，就比較同環境的耗時，也記下漏驗、返工和額外成本。
5. **分開報告重現性與效益。** 逐題列出前後命中數、總次數、失敗例和適用範圍。每次都做錯也很穩定。小樣本全過只表示這批一致。調整方法後另開一批，保留先前失敗，再看沒用來調整的題目能否重現改善。

只在需要評估方法時做這項比較，依既有授權與預算選規模，不加入日常建置。
