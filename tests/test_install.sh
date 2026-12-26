#!/usr/bin/env bash
# install.sh 的驗收：對暫存目錄真跑腳本，斷言建出的檔案與內容。
# 用法: bash tests/test_install.sh
set -uo pipefail
# Git Bash 的 ln -s 預設會改成複製檔案；要求建真 symlink，建不出來就讓 ln 失敗，而不是悄悄測到複本。
export MSYS="${MSYS:+$MSYS }winsymlinks:nativestrict"

export COLLAB_KIT_HOME="$(mktemp -d)"  # 不讀這台電腦真正的長期授權

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INSTALL="$KIT/skills/collab-kit-init/scripts/install.sh"
ASSETS="$KIT/skills/collab-kit-init/assets"
RULES_SRC="$ASSETS/agents-rules.md"

PASS=0; FAIL=0
ok()   { PASS=$((PASS + 1)); echo "  ok    $1"; }
bad()  { FAIL=$((FAIL + 1)); echo "  FAIL  $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
same() { cmp -s <(tr -d '\r' < "$1") <(tr -d '\r' < "$2"); }
TWO_IMPORTS="$(printf '@AGENTS.md\n@STATE.md')"
claude_is_two_imports() { [ "$(tr -d '\r' < "$1/CLAUDE.md")" = "$TWO_IMPORTS" ]; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK" "$COLLAB_KIT_HOME"' EXIT

# 安裝後要存在的檔
FILES=(
  CLAUDE.md AGENTS.md STATE.md DECISIONS.md QUESTIONS.md
  ROADMAP.md ROADMAP/later.md ROADMAP/parked.md
  docs/spec.md docs/plans/README.md
  docs/project-rules.md docs/testing.md docs/cold-review.md
  tools/outline.py .collab-kit-version
)

echo "== 全域 core.hooksPath =="
G="$WORK/global-hooks"; mkdir -p "$G/shared" "$G/p" "$G/own"; git -C "$G/p" init -q; git -C "$G/own" init -q
GIT_CONFIG_GLOBAL="$G/config" git config --global core.hooksPath "$G/shared"
GIT_CONFIG_GLOBAL="$G/config" bash "$INSTALL" --layout root --project "$G/p" > "$G/p.out" 2>&1; RC=$?
check "全域 hooksPath：裝進專案自己的 .git/hooks，不寫共用資料夾，並提醒要轉呼叫" "[ $RC -eq 0 ] && [ -f '$G/p/.git/hooks/pre-commit' ] && [ -f '$G/p/.git/hooks/pre-push' ] && [ -z \"\$(ls -A '$G/shared')\" ] && grep -q '全域設了 core.hooksPath' '$G/p.out'"
printf '#!/bin/sh\n# collab-kit-init pre-commit\n' > "$G/shared/pre-commit"
GIT_CONFIG_GLOBAL="$G/config" bash "$INSTALL" --layout root --project "$G/p" --remove-hooks > "$G/p.out" 2>&1; RC=$?
check "全域 hooksPath：--remove-hooks 只移除專案自己的" "[ $RC -eq 0 ] && [ ! -e '$G/p/.git/hooks/pre-commit' ] && [ -f '$G/shared/pre-commit' ]"
git -C "$G/own" config core.hooksPath .hooks
GIT_CONFIG_GLOBAL="$G/config" bash "$INSTALL" --layout root --project "$G/own" > "$G/own.out" 2>&1; RC=$?
check "專案自己設的 hooksPath 照舊使用" "[ $RC -eq 0 ] && [ -f '$G/own/.hooks/pre-commit' ] && ! grep -q '全域設了 core.hooksPath' '$G/own.out'"

echo "== 全新專案 =="
P="$WORK/fresh"; mkdir -p "$P"; git -C "$P" init -q
bash "$INSTALL" --layout root --project "$P" > "$WORK/fresh.out" 2>&1; RC=$?
check "腳本結束碼 0" "[ $RC -eq 0 ]"
check "預設安裝 hook：tools/hooks、三份設定檔、pre-commit 與 pre-push 都在" "[ -f \"\$P/tools/hooks/collab_hook.py\" ] && [ -f \"\$P/.claude/settings.json\" ] && [ -f \"\$P/.codex/hooks.json\" ] && [ -f \"\$P/.agents/hooks.json\" ] && [ -f \"\$P/.git/hooks/pre-commit\" ] && [ -f \"\$P/.git/hooks/pre-push\" ]"
check "報告有〈安裝的 hook〉並逐項列出事件與設定檔" "grep -q '== 安裝的 hook' \"\$WORK/fresh.out\" && grep -q '.claude/settings.json（claude）' \"\$WORK/fresh.out\" && grep -q '.codex/hooks.json（codex）' \"\$WORK/fresh.out\" && grep -qF -- '- PreToolUse（matcher: ^(?:Bash|PowerShell|Agent|Task|Workflow|Edit|Write|MultiEdit|Read|mcp__.*(?:browser|playwright|devtools|cua_repl).*)\$）：' \"\$WORK/fresh.out\" && grep -q -- '- Stop：' \"\$WORK/fresh.out\""
P2="$WORK/fresh-nohooks"; mkdir -p "$P2"; git -C "$P2" init -q
bash "$INSTALL" --layout root --project "$P2" --no-hooks --no-quota-notice > "$WORK/nohooks.out" 2>&1; RC=$?
check "--no-hooks：結束碼 0，報告寫『未安裝 hook』" "[ $RC -eq 0 ] && grep -q '未安裝 hook' \"\$WORK/nohooks.out\""
check "--no-hooks：沒有 tools/hooks、.claude、.codex、pre-commit" "[ ! -e \"\$P2/tools/hooks\" ] && [ ! -e \"\$P2/.claude\" ] && [ ! -e \"\$P2/.codex\" ] && [ ! -e \"\$P2/.git/hooks/pre-commit\" ]"
P2="$WORK/nogit-default"; mkdir -p "$P2"
bash "$INSTALL" --layout root --project "$P2" > "$WORK/nogit.out" 2>&1; RC=$?
check "非 git 專案不加參數：結束碼 3、提示 --no-hooks、不寫任何東西" "[ $RC -eq 3 ] && grep -q -- '--no-hooks' \"\$WORK/nogit.out\" && [ -z \"\$(ls -A \"\$P2\")\" ]"
bash "$INSTALL" --layout root --project "$P2" --no-hooks --allow-push-main > "$WORK/nohooks-allow.out" 2>&1; RC=$?
check "--no-hooks 加 --allow-push-main：結束碼 2、不寫任何東西" "[ $RC -eq 2 ] && [ -z \"\$(ls -A \"\$P2\")\" ]"
for f in "${FILES[@]}"; do check "建立 $f" "[ -f \"\$P/$f\" ]"; done
for src in "$ASSETS"/procedures/*.md; do
  n="$(basename "$src")"
  check "docs/procedures/$n 逐字等於 assets" "same \"\$P/docs/procedures/$n\" \"$src\""
done
check "規則檔 AGENTS.md 逐字等於 assets 規則全文" "same \"\$P/AGENTS.md\" \"\$RULES_SRC\""
check "全新安裝的 docs/cold-review.md 逐字等於 assets" "same \"\$P/docs/cold-review.md\" \"\$ASSETS/cold-review.md\""
check "CLAUDE.md 只有 @AGENTS.md 與 @STATE.md 兩行" "claude_is_two_imports \"\$P\""
check "版本戳是 12 位十六進位" "grep -qxE '[0-9a-f]{12}' \"\$P/.collab-kit-version\""
check "project-rules.md 只有開頭註解" \
  "[ -z \"\$(awk '/<!--/{c=1} !c && NF{print} /-->/{c=0}' \"\$P/docs/project-rules.md\")\" ] && grep -q '<!--' \"\$P/docs/project-rules.md\""

# kit 裝進專案的每個 Markdown 檔，引用到的路徑都要存在。
# 例外：用到才建的檔（DESIGN.md 只在 --with-design 時裝），與規則裡當作檔名家族提到的字。
ALLOW='^(docs/troubleshooting\.md|docs/environment\.md|docs/spec\.proposed\.md|DESIGN(\.proposed)?\.md|docs/specs/.*|docs/plans/.+|\.github/.*|archive/)$'
missing=""
while IFS= read -r ref; do
  [ -n "$ref" ] || continue
  [ -e "$P/$ref" ] || missing="$missing $ref"
done < <(cd "$P" && cat CLAUDE.md AGENTS.md STATE.md DECISIONS.md QUESTIONS.md ROADMAP.md \
           docs/procedures/*.md docs/plans/README.md docs/testing.md docs/cold-review.md \
         | tr -d '\r' | grep -oE '`[^` <>]+`' | tr -d '`' \
         | grep -E '(/|\.(md|json|jsonl|py)$)' | grep -vE '^(cd |-|git|npm|node|https?:)' \
         | grep -vE '[*$]|…|／' | sed -E 's/[#:].*$//' | grep -vE "$ALLOW" | sort -u)
check "裝進專案的文件引用的檔案全部存在（缺:${missing:- 無}）" "[ -z \"\$missing\" ]"

echo "== 既有規則檔（CLAUDE.md 以 @AGENTS.md 匯入舊版）與既有檔 =="
P="$WORK/old"; mkdir -p "$P/docs/procedures"; git -C "$P" init -q
printf '@AGENTS.md\n' > "$P/CLAUDE.md"
printf '# 舊規則\n\n舊內容\n' > "$P/AGENTS.md"
printf '# 待決問題\n\n## Q1 · 既有的題\n' > "$P/QUESTIONS.md"
printf '# 現況\n\n專案自己寫的現況\n' > "$P/STATE.md"
printf '被專案改過的程序\n' > "$P/docs/procedures/questions.md"
printf '專案自訂冷審查規則與授權\n' > "$P/docs/cold-review.md"
cp "$P/docs/cold-review.md" "$WORK/cold-review.orig"
printf '000000000000\n' > "$P/.collab-kit-version"
cp "$P/QUESTIONS.md" "$WORK/questions.orig"
cp "$P/STATE.md" "$WORK/state.orig"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/old.out" 2>&1
check "AGENTS.md 換成新版全文" "same \"\$P/AGENTS.md\" \"\$RULES_SRC\""
check "舊 AGENTS.md 留在 AGENTS.md.bak" "grep -q '舊內容' \"\$P/AGENTS.md.bak\""
check "CLAUDE.md 保留 @AGENTS.md 並補上 @STATE.md" "claude_is_two_imports \"\$P\""
check "既有 QUESTIONS.md 不覆蓋" "cmp -s \"\$P/QUESTIONS.md\" \"\$WORK/questions.orig\""
check "既有 STATE.md 不覆蓋" "cmp -s \"\$P/STATE.md\" \"\$WORK/state.orig\""
check "既有 docs/cold-review.md 不覆蓋" "cmp -s \"\$P/docs/cold-review.md\" \"\$WORK/cold-review.orig\""
check "docs/procedures/ 被 kit 版覆寫" "same \"\$P/docs/procedures/questions.md\" \"\$ASSETS/procedures/questions.md\""
check "版本戳從舊值換成新值" "! grep -qx '000000000000' \"\$P/.collab-kit-version\""
check "回報印出版本變動" "grep -q '000000000000 → ' \"\$WORK/old.out\""

echo "== 重跑 =="
rm -f "$P/AGENTS.md.bak"
cp "$P/CLAUDE.md" "$WORK/claude.after"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/rerun.out" 2>&1
check "規則檔已是新版時不產生 .bak" "[ ! -e \"\$P/AGENTS.md.bak\" ]"
check "重跑不再往 CLAUDE.md 加行" "cmp -s \"\$P/CLAUDE.md\" \"\$WORK/claude.after\""
check "重跑回報版本未變" "grep -q '未變' \"\$WORK/rerun.out\""

echo "== 既有 CLAUDE.md 沒有 @ 匯入（規則直接寫在裡面） =="
P="$WORK/inline"; mkdir -p "$P"; git -C "$P" init -q
printf '# 我的規則\n\n直接寫在 CLAUDE.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/inline.out" 2>&1
check "舊 CLAUDE.md 留在 CLAUDE.md.bak" "grep -q '直接寫在 CLAUDE.md' \"\$P/CLAUDE.md.bak\""
check "CLAUDE.md 換成兩行匯入" "claude_is_two_imports \"\$P\""
check "規則寫進 AGENTS.md" "same \"\$P/AGENTS.md\" \"\$RULES_SRC\""

echo "== CLAUDE.md 另外匯入其他檔（團隊規則、個人檔） =="
P="$WORK/other"; mkdir -p "$P/docs"; git -C "$P" init -q
printf '# 團隊規則\n\n團隊自己的內容\n' > "$P/docs/team-rules.md"
printf '前言\n@docs/team-rules.md\n@~/personal.md\n' > "$P/CLAUDE.md"
cp "$P/docs/team-rules.md" "$WORK/team.orig"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/other.out" 2>&1
check "規則一律寫進 AGENTS.md" "same \"\$P/AGENTS.md\" \"\$RULES_SRC\""
check "被匯入的團隊規則檔原封不動" "cmp -s \"\$P/docs/team-rules.md\" \"\$WORK/team.orig\""
check "CLAUDE.md 保留原有匯入" "grep -qx '@docs/team-rules.md' \"\$P/CLAUDE.md\" && grep -qx '@~/personal.md' \"\$P/CLAUDE.md\""
check "CLAUDE.md 補上 @AGENTS.md 與 @STATE.md" "grep -qx '@AGENTS.md' \"\$P/CLAUDE.md\" && grep -qx '@STATE.md' \"\$P/CLAUDE.md\""
check "CLAUDE.md 不產生 .bak（內容沒被取代）" "[ ! -e \"\$P/CLAUDE.md.bak\" ]"
check "回報提醒另外匯入的檔" "grep -q 'docs/team-rules.md' \"\$WORK/other.out\" && grep -q '手動移除' \"\$WORK/other.out\""
cp "$P/CLAUDE.md" "$WORK/other.claude"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/other2.out" 2>&1
check "重跑不再往 CLAUDE.md 加行" "cmp -s \"\$P/CLAUDE.md\" \"\$WORK/other.claude\""

echo "== 匯入判斷：fence、註解、行尾空白、./ 前綴 =="
P="$WORK/fence"; mkdir -p "$P"; git -C "$P" init -q
printf '```\n@AGENTS.md\n@STATE.md\n```\n@docs/x.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/fence.out" 2>&1
check "fence 裡的匯入不算數：補上 @AGENTS.md 與 @STATE.md" "[ \"\$(tail -n 2 \"\$P/CLAUDE.md\")\" = \"\$TWO_IMPORTS\" ]"
P="$WORK/cmt"; mkdir -p "$P"; git -C "$P" init -q
printf '<!--\n@AGENTS.md\n-->\n@docs/x.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/cmt.out" 2>&1
check "HTML 註解裡的匯入不算數" "[ \"\$(tail -n 2 \"\$P/CLAUDE.md\")\" = \"\$TWO_IMPORTS\" ]"
P="$WORK/trail"; mkdir -p "$P"; git -C "$P" init -q
printf '@AGENTS.md  \n@docs/x.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/trail.out" 2>&1
check "行尾空白的 @AGENTS.md 不重複加行" "[ \"\$(grep -c '^@AGENTS\\.md' \"\$P/CLAUDE.md\")\" = 1 ]"
P="$WORK/dot"; mkdir -p "$P"; git -C "$P" init -q
printf '@./AGENTS.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/dot.out" 2>&1
check "@./AGENTS.md 視為 @AGENTS.md，不重複加行" "[ \"\$(grep -c 'AGENTS\\.md' \"\$P/CLAUDE.md\")\" = 1 ]"
check "@./AGENTS.md 不被當成『另外匯入』提醒" "! grep -q '另外匯入' \"\$WORK/dot.out\""

echo "== symlink 與既有 .bak：不得遺失使用者檔案 =="
P="$WORK/sym"; mkdir -p "$P"; git -C "$P" init -q
printf '# my rules\nkeep me\n' > "$P/AGENTS.md"
ln -s AGENTS.md "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/sym.out" 2>&1; RC=$?
check "CLAUDE.md 是 symlink 時結束碼 3" "[ $RC -eq 3 ]"
check "symlink 情況不寫入任何東西（AGENTS.md 原樣、無 STATE.md）" "grep -q 'keep me' \"\$P/AGENTS.md\" && [ ! -e \"\$P/STATE.md\" ] && [ ! -e \"\$P/AGENTS.md.bak\" ]"
bash "$INSTALL" --layout root --project "$P" --no-hooks --dry-run > "$WORK/sym2.out" 2>&1; RC=$?
check "symlink 情況 --dry-run 也中止" "[ $RC -eq 3 ]"
P="$WORK/bak"; mkdir -p "$P"; git -C "$P" init -q
printf 'v1\n' > "$P/AGENTS.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/bak1.out" 2>&1
printf 'v2\n' > "$P/AGENTS.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/bak2.out" 2>&1
check "既有 AGENTS.md.bak 不被覆寫（仍是 v1）" "grep -qx 'v1' \"\$P/AGENTS.md.bak\""
check "第二份舊檔留成 AGENTS.md.bak.1（v2）" "grep -qx 'v2' \"\$P/AGENTS.md.bak.1\""
P="$WORK/bakdangle"; mkdir -p "$P"; git -C "$P" init -q
printf 'v1\n' > "$P/AGENTS.md"
if ln -s "$WORK/bakdangle-gone.txt" "$P/AGENTS.md.bak" 2>/dev/null && [ -L "$P/AGENTS.md.bak" ]; then
  bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/bakdangle.out" 2>&1
  check "斷掉的 symlink 佔著 .bak 名稱：不寫穿，舊檔改留成 .bak.1" "[ ! -e \"$WORK/bakdangle-gone.txt\" ] && grep -qx 'v1' \"\$P/AGENTS.md.bak.1\""
else
  echo "  skip  斷掉的 .bak symlink（這個環境建不出檔案 symlink）"
fi
P="$WORK/dry2"; mkdir -p "$P"
bash "$INSTALL" --layout root --project "$P" --no-hooks --dry-run > "$WORK/dry2.out" 2>&1
check "CLAUDE.md 不存在時 --dry-run 印『待建立』" "grep -q '待建立 CLAUDE.md' \"\$WORK/dry2.out\""

echo "== 匯入判斷（續）：~~~ fence、四反引號、BOM、句中註解、重複匯入 =="
P="$WORK/tilde"; mkdir -p "$P"; git -C "$P" init -q
printf '~~~\n@AGENTS.md\n@STATE.md\n~~~\n@docs/x.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/tilde.out" 2>&1
check "~~~ fence 裡的匯入不算數" "[ \"\$(tail -n 2 \"\$P/CLAUDE.md\")\" = \"\$TWO_IMPORTS\" ]"
P="$WORK/fence4"; mkdir -p "$P"; git -C "$P" init -q
printf '````\n```\n````\n@AGENTS.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/fence4.out" 2>&1
check "四反引號 fence 內夾三反引號不翻轉狀態：fence 外的匯入仍算數，不整份換掉" "[ ! -e \"\$P/CLAUDE.md.bak\" ] && grep -qx '@STATE.md' \"\$P/CLAUDE.md\" && [ \"\$(grep -c '^@AGENTS.md\$' \"\$P/CLAUDE.md\")\" = 1 ]"
P="$WORK/bom"; mkdir -p "$P"; git -C "$P" init -q
printf '\xef\xbb\xbf@AGENTS.md\n@STATE.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/bom.out" 2>&1
check "BOM 開頭的 @AGENTS.md 不重複加行" "[ \"\$(grep -c 'AGENTS\\.md' \"\$P/CLAUDE.md\")\" = 1 ]"
P="$WORK/inc"; mkdir -p "$P"; git -C "$P" init -q
printf 'text <!-- start\n@AGENTS.md\n-->\n@docs/x.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/inc.out" 2>&1
check "句中開始的 HTML 註解裡的匯入不算數" "[ \"\$(tail -n 2 \"\$P/CLAUDE.md\")\" = \"\$TWO_IMPORTS\" ]"
P="$WORK/dupimp"; mkdir -p "$P"; git -C "$P" init -q
printf '@docs/x.md\n@docs/x.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/dupimp.out" 2>&1
check "同一個匯入寫兩次，提醒只列一次且沒有多餘空白" "grep -q '另外匯入：docs/x.md。' \"\$WORK/dupimp.out\""

echo "== 預檢：硬連結、目錄、斷掉的 symlink、AGENTS.md 是 symlink =="
P="$WORK/hard"; mkdir -p "$P"; git -C "$P" init -q
printf '# rules\nkeep\n' > "$P/CLAUDE.md"; ln "$P/CLAUDE.md" "$P/AGENTS.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/hard.out" 2>&1; RC=$?
check "CLAUDE.md 與 AGENTS.md 是硬連結時結束碼 3" "[ $RC -eq 3 ]"
check "硬連結情況不寫入任何東西" "grep -q 'keep' \"\$P/CLAUDE.md\" && [ ! -e \"\$P/STATE.md\" ] && [ ! -e \"\$P/AGENTS.md.bak\" ]"
P="$WORK/cdir"; mkdir -p "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/cdir.out" 2>&1; RC=$?
check "CLAUDE.md 是目錄時結束碼 3，且沒有裝一半（無 AGENTS.md）" "[ $RC -eq 3 ] && [ ! -e \"\$P/AGENTS.md\" ]"
P="$WORK/adir"; mkdir -p "$P/AGENTS.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/adir.out" 2>&1; RC=$?
check "AGENTS.md 是目錄時結束碼 3，規則沒被複製進目錄" "[ $RC -eq 3 ] && [ -z \"\$(ls -A \"\$P/AGENTS.md\")\" ]"
P="$WORK/dangle"; mkdir -p "$P"; ln -s "$WORK/nowhere.md" "$P/STATE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/dangle.out" 2>&1; RC=$?
check "STATE.md 是斷掉的 symlink 時結束碼 3，且沒有裝一半" "[ $RC -eq 3 ] && [ ! -e \"\$P/AGENTS.md\" ]"
bash "$INSTALL" --layout root --project "$P" --no-hooks --dry-run > "$WORK/dangle2.out" 2>&1; RC=$?
check "斷掉的 symlink 情況 --dry-run 也中止（乾跑與實跑一致）" "[ $RC -eq 3 ]"
P="$WORK/asym"; mkdir -p "$P"; git -C "$P" init -q
printf 'real\n' > "$P/CLAUDE.md"; ln -s CLAUDE.md "$P/AGENTS.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/asym.out" 2>&1; RC=$?
check "AGENTS.md 是 symlink 時結束碼 3，CLAUDE.md 原樣" "[ $RC -eq 3 ] && [ \"\$(cat \"\$P/CLAUDE.md\")\" = real ]"

echo "== 預檢：symlink 目錄與覆寫目標（寫入不得落到專案外或連結另一端）=="
# 建 symlink 目錄：先用 ln -s；沒有權限的 Windows 退回 NTFS junction（Git Bash 同樣視為 symlink 目錄）。
make_dir_link() {  # $1=連結路徑 $2=目標目錄
  ln -s "$2" "$1" 2>/dev/null && [ -L "$1" ] && return 0
  rm -rf "$1" 2>/dev/null
  command -v cmd >/dev/null 2>&1 && cmd //c "mklink /J $(cygpath -w "$1") $(cygpath -w "$2")" >/dev/null 2>&1 && [ -L "$1" ]
}
make_file_link() { ln -s "$2" "$1" 2>/dev/null && [ -L "$1" ]; }
tree_hash() { (cd "$1" && find . -path ./.git -prune -o -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum); }
for D in docs docs/procedures; do
  OUT="$WORK/out-$(echo "$D" | tr / _)"; P="$WORK/dirlink-$(echo "$D" | tr / _)"; mkdir -p "$OUT" "$P"; git -C "$P" init -q
  [ "$D" = docs ] || mkdir -p "$P/docs"
  if make_dir_link "$P/$D" "$OUT"; then
    before="$(tree_hash "$OUT")"
    bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/dirlink.out" 2>&1; RC=$?
    check "$D 是 symlink 目錄時結束碼 3" "[ $RC -eq 3 ]"
    check "$D 是 symlink 目錄時訊息指名 $D" "grep -q \"$D 是 symlink\" \"\$WORK/dirlink.out\""
    check "$D 是 symlink 目錄時沒有任何東西寫到連結另一端" "[ -z \"\$(ls -A \"\$OUT\")\" ] && [ \"\$before\" = \"\$(tree_hash \"\$OUT\")\" ]"
    check "$D 是 symlink 目錄時沒有裝一半（無 AGENTS.md）" "[ ! -e \"\$P/AGENTS.md\" ]"
    bash "$INSTALL" --layout root --project "$P" --no-hooks --dry-run > "$WORK/dirlink2.out" 2>&1; RC=$?
    check "$D 是 symlink 目錄時 --dry-run 也中止" "[ $RC -eq 3 ]"
  else
    echo "  skip  $D symlink 目錄（這個環境建不出 symlink 或 junction）"
  fi
done
for D in .claude .codex tools/hooks; do
  OUT="$WORK/out-hk-$(echo "$D" | tr / _)"; P="$WORK/hooklink-$(echo "$D" | tr / _)"; mkdir -p "$OUT" "$P"; git -C "$P" init -q
  [ "$D" != tools/hooks ] || mkdir -p "$P/tools"
  if make_dir_link "$P/$D" "$OUT"; then
    bash "$INSTALL" --layout root --project "$P" --with-hooks > "$WORK/hooklink.out" 2>&1; RC=$?
    check "--with-hooks：$D 是 symlink 目錄時結束碼 3" "[ $RC -eq 3 ]"
    check "--with-hooks：$D 是 symlink 目錄時沒有任何東西寫到連結另一端" "[ -z \"\$(ls -A \"\$OUT\")\" ]"
    check "--with-hooks：$D 是 symlink 目錄時沒有裝一半（無 AGENTS.md、無 pre-commit）" "[ ! -e \"\$P/AGENTS.md\" ] && [ ! -e \"\$P/.git/hooks/pre-commit\" ]"
  else
    echo "  skip  $D symlink 目錄（這個環境建不出 symlink 或 junction）"
  fi
done
P="$WORK/okdirs"; mkdir -p "$P/docs"; git -C "$P" init -q
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/okdirs.out" 2>&1; RC=$?
check "docs 是一般目錄時照常安裝（預檢沒有誤擋）" "[ $RC -eq 0 ] && [ -f \"\$P/docs/procedures/questions.md\" ]"
EXT="$WORK/ext-files"; mkdir -p "$EXT"; printf 'unrelated\n' > "$EXT/target.txt"
P="$WORK/verlink"; mkdir -p "$P"; git -C "$P" init -q
if make_file_link "$P/.collab-kit-version" "$EXT/target.txt"; then
  bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/verlink.out" 2>&1; RC=$?
  check ".collab-kit-version 是指向既有檔的 symlink 時結束碼 3，目標檔原樣" "[ $RC -eq 3 ] && [ \"\$(cat \"\$EXT/target.txt\")\" = unrelated ]"
  check ".collab-kit-version 是 symlink 時沒有裝一半" "[ ! -e \"\$P/AGENTS.md\" ]"
else
  echo "  skip  .collab-kit-version symlink（這個環境建不出檔案 symlink）"
fi
P="$WORK/proclink"; mkdir -p "$P/docs/procedures"; git -C "$P" init -q
if make_file_link "$P/docs/procedures/questions.md" "$EXT/target.txt"; then
  bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/proclink.out" 2>&1; RC=$?
  check "程序檔是指向既有檔的 symlink 時結束碼 3，目標檔原樣" "[ $RC -eq 3 ] && [ \"\$(cat \"\$EXT/target.txt\")\" = unrelated ]"
else
  echo "  skip  程序檔 symlink（這個環境建不出檔案 symlink）"
fi

echo "== --backup-dir：備份寫到專案外，專案內不留 .bak =="
no_bak_in() { [ -z "$(cd "$1" && find . -path ./.git -prune -o -name '*.bak*' -print)" ]; }
P="$WORK/bkp"; BK="$WORK/backups/bkp/run1"; mkdir -p "$P"; git -C "$P" init -q
printf 'v1\n' > "$P/AGENTS.md"; printf '# 我的規則\n直接寫在 CLAUDE.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bkp1.out" 2>&1; RC=$?
check "--backup-dir 結束碼 0" "[ $RC -eq 0 ]"
check "--backup-dir：專案內沒有任何 .bak" "no_bak_in \"\$P\""
check "--backup-dir：舊 AGENTS.md 備份在 <dir>/AGENTS.md" "grep -qx 'v1' \"\$BK/AGENTS.md\""
check "--backup-dir：舊 CLAUDE.md 備份在 <dir>/CLAUDE.md" "grep -q '直接寫在 CLAUDE.md' \"\$BK/CLAUDE.md\""
check "--backup-dir：index.md 列出兩個備份" "grep -q 'AGENTS.md' \"\$BK/index.md\" && grep -q 'CLAUDE.md' \"\$BK/index.md\""
check "--backup-dir：回報印出備份位置" "grep -q \"\$BK/AGENTS.md\" \"\$WORK/bkp1.out\""
printf 'v2\n' > "$P/AGENTS.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bkp2.out" 2>&1
check "--backup-dir 重跑：既有備份不被覆寫（仍是 v1）" "grep -qx 'v1' \"\$BK/AGENTS.md\""
check "--backup-dir 重跑：第二份備份是 <dir>/AGENTS.md.1（v2）" "grep -qx 'v2' \"\$BK/AGENTS.md.1\""
P="$WORK/bkdry"; BK="$WORK/backups/bkdry"; mkdir -p "$P"; printf 'v1\n' > "$P/AGENTS.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$BK" --dry-run > "$WORK/bkdry.out" 2>&1; RC=$?
check "--backup-dir 加 --dry-run：結束碼 0、不建備份目錄、專案只剩原檔" "[ $RC -eq 0 ] && [ ! -e \"\$BK\" ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
check "--backup-dir 加 --dry-run：回報印出會備份到哪" "grep -q \"\$BK/AGENTS.md\" \"\$WORK/bkdry.out\""
P="$WORK/bkin"; mkdir -p "$P"; printf 'v1\n' > "$P/AGENTS.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$P/backups" > "$WORK/bkin.out" 2>&1; RC=$?
check "--backup-dir 在專案內：結束碼 3，不寫任何東西" "[ $RC -eq 3 ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$P" > "$WORK/bkin2.out" 2>&1; RC=$?
check "--backup-dir 就是專案目錄：結束碼 3" "[ $RC -eq 3 ]"
P="$WORK/bkfile"; mkdir -p "$P"; printf 'x\n' > "$WORK/bk-is-file"
bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$WORK/bk-is-file/sub" > "$WORK/bkfile.out" 2>&1; RC=$?
check "--backup-dir 經過一般檔：結束碼 3，不寫任何東西" "[ $RC -eq 3 ] && [ -z \"\$(ls -A \"\$P\")\" ]"
P="$WORK/bklink"; mkdir -p "$P" "$WORK/bk-real"
if make_dir_link "$WORK/bk-link" "$WORK/bk-real"; then
  bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$WORK/bk-link/run" > "$WORK/bklink.out" 2>&1; RC=$?
  check "--backup-dir 經過 symlink 目錄：結束碼 3，不寫任何東西" "[ $RC -eq 3 ] && [ -z \"\$(ls -A \"\$P\")\" ] && [ -z \"\$(ls -A \"\$WORK/bk-real\")\" ]"
else
  echo "  skip  --backup-dir 經過 symlink 目錄（這個環境建不出 symlink 或 junction）"
fi
# 路徑含 ..：不存在的那一層之後不會被正規化，/不存在/../<專案>/bk 實際就是專案內
P="$WORK/bkdots"; mkdir -p "$P"; printf 'v1\n' > "$P/AGENTS.md"
bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$WORK/no-such-dir/../bkdots/bk" > "$WORK/bkdots.out" 2>&1; RC=$?
check "--backup-dir 含 ..（繞回專案內）：結束碼 3，專案原樣" "[ $RC -eq 3 ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "../bkdots-out/./x" > "$WORK/bkdots2.out" 2>&1; RC=$?
check "--backup-dir 含 . 或 ..（相對路徑）：結束碼 3" "[ $RC -eq 3 ]"
# Windows 寫法與大小寫（只在有 cygpath 時測；大小寫案例只在檔案系統不分大小寫時測）
if command -v cygpath >/dev/null 2>&1; then
  P="$WORK/bkwin"; BK="$WORK/backups/bkwin"; mkdir -p "$P"; printf 'v1\n' > "$P/AGENTS.md"
  bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$(cygpath -w "$BK")" > "$WORK/bkwin.out" 2>&1; RC=$?
  check "--backup-dir 給 Windows 路徑（D:\\…）：照 POSIX 路徑處理，備份在目錄裡" "[ $RC -eq 0 ] && grep -qx 'v1' \"\$BK/AGENTS.md\""
  P="$WORK/bkwin-in"; mkdir -p "$P"; printf 'v1\n' > "$P/AGENTS.md"
  bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$(cygpath -w "$P")\\backups" > "$WORK/bkwin2.out" 2>&1; RC=$?
  check "--backup-dir 給專案內的 Windows 路徑：結束碼 3，專案原樣" "[ $RC -eq 3 ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
fi
P="$WORK/bkcase"; mkdir -p "$P"; printf 'v1\n' > "$P/AGENTS.md"
if [ -d "$WORK/BKCASE" ]; then
  bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$WORK/BKCASE/backups" > "$WORK/bkcase.out" 2>&1; RC=$?
  check "--backup-dir 只差大小寫仍在專案內：結束碼 3，專案原樣" "[ $RC -eq 3 ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
else
  echo "  skip  --backup-dir 大小寫（這個檔案系統分大小寫）"
fi
# 已存在的備份目錄裡，index.md 與子目錄不得是連結或型別不對
P="$WORK/bkidx"; BK="$WORK/backups/bkidx"; mkdir -p "$P" "$BK"; printf 'v1\n' > "$P/AGENTS.md"
if make_file_link "$BK/index.md" "$EXT/new-target.txt"; then
  bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bkidx.out" 2>&1; RC=$?
  check "備份目錄的 index.md 是斷掉的 symlink：結束碼 3，連結另一端沒被建出來，專案原樣" "[ $RC -eq 3 ] && [ ! -e \"\$EXT/new-target.txt\" ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
  rm -f "$BK/index.md"
  make_file_link "$BK/index.md" "$EXT/target.txt"
  bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bkidx2.out" 2>&1; RC=$?
  check "備份目錄的 index.md 指向既有檔：結束碼 3，該檔原樣" "[ $RC -eq 3 ] && [ \"\$(cat \"\$EXT/target.txt\")\" = unrelated ]"
else
  echo "  skip  備份目錄的 index.md symlink（這個環境建不出檔案 symlink）"
fi
P="$WORK/bksub"; BK="$WORK/backups/bksub"; mkdir -p "$P" "$BK"; printf 'v1\n' > "$P/AGENTS.md"; printf 'x\n' > "$BK/.claude"
bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bksub.out" 2>&1; RC=$?
check "備份目錄裡的 .claude 是一般檔：結束碼 3，專案原樣（不是寫到一半才失敗）" "[ $RC -eq 3 ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
rm -f "$BK/.claude"; OUT="$WORK/out-bksub"; mkdir -p "$OUT"
if make_dir_link "$BK/git-hooks" "$OUT"; then
  bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bksub2.out" 2>&1; RC=$?
  check "備份目錄裡的 git-hooks 是 symlink 目錄：結束碼 3，連結另一端沒被寫、專案原樣" "[ $RC -eq 3 ] && [ -z \"\$(ls -A \"\$OUT\")\" ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
else
  echo "  skip  備份目錄的子目錄 symlink（這個環境建不出 symlink 或 junction）"
fi
if command -v python3 >/dev/null 2>&1; then
  P="$WORK/bkhooks"; BK="$WORK/backups/bkhooks"; mkdir -p "$P/.claude" "$P/.codex"; git -C "$P" init -q
  printf '{"permissions": {"allow": ["Bash(ls)"]}}\n' > "$P/.claude/settings.json"
  printf '{"note": "my-codex-config"}\n' > "$P/.codex/hooks.json"
  bash "$INSTALL" --layout root --project "$P" --with-hooks --backup-dir "$BK" > "$WORK/bkhooks.out" 2>&1; RC=$?
  check "--with-hooks 加 --backup-dir：結束碼 0、專案內沒有 .bak" "[ $RC -eq 0 ] && no_bak_in \"\$P\""
  check "--with-hooks 加 --backup-dir：舊 settings.json 備份在 <dir>/.claude/settings.json" "grep -q 'Bash(ls)' \"\$BK/.claude/settings.json\" && ! grep -q collab_hook \"\$BK/.claude/settings.json\""
  check "--with-hooks 加 --backup-dir：舊 .codex/hooks.json 備份在 <dir>/.codex/hooks.json" "grep -q 'my-codex-config' \"\$BK/.codex/hooks.json\" && ! grep -q collab_hook \"\$BK/.codex/hooks.json\""
  check "--with-hooks 加 --backup-dir：index.md 列出 settings.json 與 hooks.json" "grep -q '.claude/settings.json' \"\$BK/index.md\" && grep -q '.codex/hooks.json' \"\$BK/index.md\""
  check "--with-hooks：清單列 tools/hooks 的全部腳本，不列設定檔" "[ \"\$(grep -c '  tools/hooks/' \"\$P/.collab-kit-manifest\")\" = \"\$(ls \"\$ASSETS\"/hooks/*.py | grep -c .)\" ] && ! grep -q 'settings.json' \"\$P/.collab-kit-manifest\""
  sed -i '2a echo project check   # added by the project' "$P/.git/hooks/pre-commit"
  cp "$P/.git/hooks/pre-commit" "$WORK/added.hook"
  bash "$INSTALL" --layout root --project "$P" --with-hooks --backup-dir "$BK" > "$WORK/added.out" 2>&1; RC=$?
  check "重裝時保留專案在 pre-commit 另外加的行" "[ $RC -eq 0 ] && cmp -s \"\$P/.git/hooks/pre-commit\" \"\$WORK/added.hook\" && grep -q '保留專案另外加的行' \"\$WORK/added.out\" && [ ! -e \"\$BK/git-hooks/pre-commit\" ]"
  sed -i 's/^exec python3 .*/: # local edit/' "$P/.git/hooks/pre-commit"
  bash "$INSTALL" --layout root --project "$P" --with-hooks --backup-dir "$BK" > "$WORK/bkhooks2.out" 2>&1; RC=$?
  check "--with-hooks 重裝（pre-commit 被改過）：結束碼 0，舊 pre-commit 備份在 <dir>/git-hooks/pre-commit、index.md 有記、專案與 .git/hooks 內沒有 .bak" "[ $RC -eq 0 ] && grep -q 'local edit' \"\$BK/git-hooks/pre-commit\" && grep -q 'git-hooks/pre-commit' \"\$BK/index.md\" && no_bak_in \"\$P\" && no_bak_in \"\$P/.git/hooks\""
  bash "$INSTALL" --layout root --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bkhooks3.out" 2>&1; RC=$?
  check "加 --no-hooks 重裝：結束碼 0，清單仍保留全部 hook 腳本的條目" "[ $RC -eq 0 ] && [ \"\$(grep -c '  tools/hooks/' \"\$P/.collab-kit-manifest\")\" = \"\$(ls \"\$ASSETS\"/hooks/*.py | grep -c .)\" ]"
else
  echo "  skip  --with-hooks 加 --backup-dir（沒有 python3）"
fi

echo "== .collab-kit-manifest：記下 kit 擁有的檔，回報孤兒，不刪 =="
P="$WORK/man"; mkdir -p "$P"; git -C "$P" init -q
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/man1.out" 2>&1
M="$P/.collab-kit-manifest"
md5_of() { tr -d '\r' < "$1" | md5sum | cut -c1-32; }
check "清單存在" "[ -f \"\$M\" ]"
check "清單列 AGENTS.md 與其雜湊" "grep -qx \"\$(md5_of \"\$P/AGENTS.md\")  AGENTS.md\" \"\$M\""
for src in "$ASSETS"/procedures/*.md "$ASSETS"/agents/*.md; do
  n="docs/$(basename "$(dirname "$src")")/$(basename "$src")"
  check "清單列 $n" "grep -qx \"\$(md5_of \"\$P/$n\")  $n\" \"\$M\""
done
check "清單列 .collab-kit-version" "grep -q '  \\.collab-kit-version\$' \"\$M\""
check "清單不列專案擁有的檔（STATE.md、QUESTIONS.md、CLAUDE.md、docs/project-rules.md）" "! grep -qE '  (STATE\\.md|QUESTIONS\\.md|CLAUDE\\.md|docs/project-rules\\.md)\$' \"\$M\""
check "清單不列自己" "! grep -q 'collab-kit-manifest' \"\$M\""
SCRIPTS="$KIT/skills/collab-kit-init/scripts"
EXPECT_VER="$(cat "$RULES_SRC" "$ASSETS"/procedures/*.md "$ASSETS"/agents/*.md "$ASSETS"/hooks/*.py \
  "$ASSETS"/hooks/pre-commit "$ASSETS"/hooks/pre-push "$SCRIPTS/install.sh" "$SCRIPTS/merge_hooks.py" "$SCRIPTS/plan.py" \
  "$ASSETS"/quota-notice/.claude-plugin/plugin.json "$ASSETS"/quota-notice/.gitignore "$ASSETS"/quota-notice/hooks/hooks.json \
  "$ASSETS"/quota-notice/hooks/register.ts "$ASSETS"/quota-notice/types/index.d.ts | tr -d '\r' | md5sum | cut -c1-12)"
check "版本戳不含清單（只算規則、程序、hook 資產、install.sh、merge_hooks.py、plan.py）" "grep -qx \"\$EXPECT_VER\" \"\$P/.collab-kit-version\""
printf 'old\n' > "$P/docs/procedures/retired-same.md"
printf 'edited\n' > "$P/docs/procedures/retired-edited.md"
{ cat "$M"; printf '%s  docs/procedures/retired-same.md\n' "$(md5_of "$P/docs/procedures/retired-same.md")"
  printf '%s  docs/procedures/retired-edited.md\n' "$(printf 'old\n' | md5sum | cut -c1-32)"
  printf '%s  docs/procedures/retired-gone.md\n' "$(printf 'x\n' | md5sum | cut -c1-32)"
  printf '%s  tools/hooks/collab_hook.py\n' "$(printf 'x\n' | md5sum | cut -c1-32)"; } > "$WORK/man.edit"
cp "$WORK/man.edit" "$M"
bash "$INSTALL" --layout root --project "$P" --no-hooks --dry-run > "$WORK/man-dry.out" 2>&1
check "--dry-run 也回報孤兒，且不改清單" "grep -q 'retired-same.md' \"\$WORK/man-dry.out\" && cmp -s \"\$M\" \"\$WORK/man.edit\""
bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/man2.out" 2>&1
check "舊清單有、kit 已不出貨、內容未改：回報孤兒（未改）" "grep -E '孤兒' \"\$WORK/man2.out\" | grep -q 'retired-same.md.*未改'"
check "舊清單有、kit 已不出貨、內容已改：回報孤兒（已改）" "grep -E '孤兒' \"\$WORK/man2.out\" | grep -q 'retired-edited.md.*已改'"
check "孤兒檔不被刪除" "[ -f \"\$P/docs/procedures/retired-same.md\" ] && [ -f \"\$P/docs/procedures/retired-edited.md\" ]"
check "舊清單有但檔案已不在：不回報" "! grep -q 'retired-gone.md' \"\$WORK/man2.out\""
check "沒裝 hook 時，清單裡的 hook 檔不算孤兒" "! grep -E '孤兒' \"\$WORK/man2.out\" | grep -q 'collab_hook.py'"
check "新清單不再列孤兒檔" "! grep -q 'retired-' \"\$M\""
P="$WORK/mandry"; mkdir -p "$P"
bash "$INSTALL" --layout root --project "$P" --no-hooks --dry-run > "$WORK/mandry.out" 2>&1
check "--dry-run 不寫清單" "[ ! -e \"\$P/.collab-kit-manifest\" ]"
P="$WORK/manlink"; mkdir -p "$P"; git -C "$P" init -q
if make_file_link "$P/.collab-kit-manifest" "$EXT/target.txt"; then
  bash "$INSTALL" --layout root --project "$P" --no-hooks > "$WORK/manlink.out" 2>&1; RC=$?
  check ".collab-kit-manifest 是指向既有檔的 symlink 時結束碼 3，目標檔原樣" "[ $RC -eq 3 ] && [ \"\$(cat \"\$EXT/target.txt\")\" = unrelated ]"
else
  echo "  skip  .collab-kit-manifest symlink（這個環境建不出檔案 symlink）"
fi

echo "== --dry-run 對既有專案不寫任何東西 =="
P="$WORK/dryold"; mkdir -p "$P/docs/procedures"; git -C "$P" init -q
printf '舊規則\n' > "$P/AGENTS.md"; printf '規則在內文\n@docs/x.md\n' > "$P/CLAUDE.md"
printf '被改過\n' > "$P/docs/procedures/questions.md"; printf '000000000000\n' > "$P/.collab-kit-version"
before="$(cd "$P" && find . -path ./.git -prune -o -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum)"
bash "$INSTALL" --layout root --project "$P" --no-hooks --dry-run > "$WORK/dryold.out" 2>&1
after="$(cd "$P" && find . -path ./.git -prune -o -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum)"
check "既有專案 --dry-run 前後檔案雜湊相同" "[ \"\$before\" = \"\$after\" ]"

echo "== --dry-run =="
P="$WORK/dry"; mkdir -p "$P"
bash "$INSTALL" --layout root --project "$P" --no-hooks --dry-run > "$WORK/dry.out" 2>&1
check "--dry-run 不寫任何檔" "[ -z \"\$(ls -A \"\$P\")\" ]"

echo "== kit 本體不依賴外部工具與私人專案 =="
if git -C "$KIT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then REPO_FILES="$(git -C "$KIT" ls-files)"; else REPO_FILES="$(cd "$KIT" && find . -type f -not -path './.git/*' | sed 's|^\./||')"; fi
ext=""
while IFS= read -r f; do
  [ "$f" = "tests/test_install.sh" ] && continue
  [ "$f" = "tests/test_hooks.py" ] && continue
  case "$f" in
    # hook 要同時支援 Codex，這幾個檔必然出現 .codex／--agent codex；其餘仍禁止 codex。
    # README.md 與 SKILL.md 只允許在選用 hook 的章節提 Codex，由 tests/test_hooks.py 逐章節檢查。
    skills/collab-kit-init/assets/agents/*.md|skills/collab-kit-init/assets/hooks/*|skills/collab-kit-init/scripts/merge_hooks.py|skills/collab-kit-init/scripts/install.sh|skills/collab-kit-init/SKILL.md|README.md)
      # 開代理的把關規則要寫明模型級別，所以這幾檔可以出現 sonnet。
      pat='chatgpt' ;;
    # 規則檔、冷審查與模型選型表寫明用哪一級模型，可以出現 sonnet；仍禁止 codex。
    skills/collab-kit-init/assets/procedures/model-selection.md|skills/collab-kit-init/assets/agents-rules.md|skills/collab-kit-init/assets/cold-review.md)
      pat='chatgpt|codex' ;;
    *) pat='chatgpt|codex|sonnet' ;;
  esac
  if grep -qiE "$pat" "$KIT/$f" 2>/dev/null; then ext="$ext$f "; fi
done <<< "$REPO_FILES"
check "整個 repo 不提 chatgpt；sonnet 只允許出現在模型分工與 hook 相關檔；codex 只允許出現在 hook 相關檔（命中請見括號）（命中:${ext:- 無}）" "[ -z \"\$ext\" ]"
priv="$(grep -il 'HANDOFF' "$KIT/README.md" 2>/dev/null)"
check "README 不提已刪的 HANDOFF" "[ -z \"\$priv\" ]"
plat="$(grep -rilE --exclude-dir=quota-notice --exclude-dir=__pycache__ --exclude-dir=agents --exclude='agent_*.py' --exclude=collab_hook.py 'AskUserQuestion|subagent' "$ASSETS" "$KIT/skills/collab-kit-init/SKILL.md" 2>/dev/null | tr '\n' ' ')"
check "assets（hook 主程式與各家專屬檔除外）與 SKILL.md 不含單一平台專有詞（命中:${plat:- 無}）" "[ -z \"\$plat\" ]"
check "規則檔開頭就是先讀 STATE.md" "head -n 3 \"\$RULES_SRC\" | grep -q '^1\. 讀 \`STATE.md\`。'"
named="$(cd "$ASSETS" && grep -liE 'claude|codex|gemini|antigravity|gpt|haiku|sonnet|opus|fable|ultracode' agents-rules.md cold-review.md STATE.md procedures/*.md agents/generic.md 2>/dev/null | tr '\n' ' ')"
check "共用文件不寫任何一家工具或模型的名字，各家的內容放 agents/（命中:${named:- 無}）" "[ -z \"\$named\" ]"
# 文字契約：規則與程序裡會改變 agent 行為的條文。一列一條：has（要出現）／lacks（不得出現）、檔案代號、
# grep -E 模式、說明。檔案代號：RULES＝規則全文、SKILL、README、ASSETS（整個資產目錄，遞迴），其餘是 assets/ 底下的路徑。
contract_target() {
  case "$1" in
    RULES) printf '%s' "$RULES_SRC" ;;
    SKILL) printf '%s' "$KIT/skills/collab-kit-init/SKILL.md" ;;
    README) printf '%s' "$KIT/README.md" ;;
    ASSETS) printf '%s' "$ASSETS" ;;
    *) printf '%s' "$ASSETS/$1" ;;
  esac
}
contract() {  # $1=has|lacks  $2=檔案代號  $3=模式  $4=說明
  local target found=1
  target="$(contract_target "$2")"
  grep -rqE -- "$3" "$target" 2>/dev/null || found=0
  if [ "$1" = has ] && [ "$found" -eq 1 ]; then ok "$4"
  elif [ "$1" = lacks ] && [ "$found" -eq 0 ]; then ok "$4"
  else bad "$4"; fi
}
contract has   RULES  '開工先讀 `STATE.md`'                                   "規則檔開工先讀 STATE.md"
auto="$(grep -rlE '每次開工自動載入|只自動載入|已自動載入，照它做' "$ASSETS" "$KIT/README.md" 2>/dev/null | tr '\n' ' ')"
check "沒有文件假設 STATE.md 一定自動載入（命中:${auto:- 無}）" "[ -z \"\$auto\" ]"
contract has   cold-review.md  '未經獨立審查'                                "冷審查有不依賴外部工具的備援（未經獨立審查）"
contract lacks RULES  'push `?main`? *(永遠|一律)放行'                         "規則檔不含 push main 永遠／一律放行"
contract has   RULES  '授權只來自 user 明示'                                  "規則檔規定授權只來自 user 明示"
contract has   SKILL  '授權類內容.*一律不搬'                                  "SKILL.md 規定授權類內容不從 .bak 搬"
contract lacks ASSETS '不得 force push'                                       "force push 只有一種說法（不再寫「不得 force push」）"
contract has   RULES  '開新 session，或傳訊給其他現存 session'                "規則檔禁止未經 user 要求開新 session"
contract lacks cold-review.md  '或新 session'                                 "冷審查不再以新 session 當審查者"
contract has   SKILL  '專案改過：舊檔留成'                                    "SKILL.md 步驟 4 依備份找回專案改過的程序檔與 hook 檔"
contract lacks ASSETS '待 user 執行'                                          "close-round.md 不引用不存在的〈待 user 執行〉"
contract has   QUESTIONS.md  '沒有這類工具'                                   "QUESTIONS.md 範本有沒有問答工具時的退路"
contract has   procedures/delegation.md  '^觸發：.*另一個 agent 工具'          "delegation.md 觸發條件含另一個 agent 工具"
contract has   procedures/close-round.md  '照 `docs/cold-review.md`'           "close-round.md 的審查定義照 cold-review.md"
contract lacks procedures/close-round.md  '不帶先前上下文的審查者審查'         "close-round.md 不另立審查標準"
contract lacks README '其餘內容不動'                                          "README 不再說 CLAUDE.md『其餘內容不動』"
contract lacks SKILL  '其餘內容不動'                                          "SKILL.md 不再說 CLAUDE.md『其餘內容不動』"
contract has   RULES  '密鑰與環境變數'                                        "規則檔〈必須先問〉涵蓋密鑰與環境變數"
contract has   RULES  '對外發送'                                              "規則檔〈必須先問〉涵蓋對外發送"
contract has   RULES  '刪除或停用雲端資源'                                    "規則檔〈必須先問〉涵蓋刪除雲端資源"
contract lacks RULES  '明列授權後'                                            "規則檔回報第 5 項不把 project-rules.md 當開新 session 的授權"
contract has   cold-review.md  '最多送審 3 次'                                "冷審查有次數上限（最多送審 3 次）"
contract has   cold-review.md  '確認的缺陷.*驗證結果.*阻擋項'                   "冷審查回報保留確認結果與風險"
contract has   cold-review.md  '沒有剩餘阻擋意見時.*不等待 user 決定是否追加審查'  "冷審查收斂後不等待追加審查"
contract has   cold-review.md  '仍有未處理的阻擋意見時，不得 push'            "未解決的阻擋意見禁止 push"
contract has   cold-review.md  '尚未達次數上限且能自主修復、重審時，繼續依〈流程〉處理，不提前詢問 user'  "仍能自主修復及重審時不提前詢問"
contract has   cold-review.md  '仍有未處理的阻擋意見，且已達次數上限、主 session 自查後仍無法解決，或因授權、環境及其他限制無法繼續自主處理時，停止 push，詢問 user'  "仍有阻擋意見且無法繼續自主處理時停止 push 並詢問"
contract has   RULES  '本輪修改過檔案，進入任務收尾'                          "規則檔：任務收尾觸發 close-round"
contract has   procedures/close-round.md  '^觸發：本輪修改過檔案，進入任務收尾'  "close-round.md 觸發條件含任務收尾"
contract has   procedures/close-round.md  '只能看工作區.*先審整批再拆 commit'  "審查工具看不到提交時先審"
contract has   procedures/close-round.md  '能看提交歷史.*先提交已驗證'  "能審提交時不延遲提交"
contract has   procedures/close-round.md  '不 commit 就不提交.*不 push 或推送受阻.*仍提交'  "不 commit 與不 push 分開處理"
contract has   procedures/close-round.md  '再依〈commit〉及本程序開頭的條件決定是否 commit'  "冷審查修復後仍遵循 commit 例外條件"
contract has   procedures/close-round.md  '涵蓋本輪已提交及尚未提交的全部程式碼改動'  "冷審查涵蓋已提交及尚未提交的全部改動"
contract has   procedures/close-round.md  'user 這一輪有沒有叫你推到該分支；都沒有才問 user。.*force push 屬〈必須先問 user〉，未經同意不執行'  "push main 先問、force push 未經同意不執行"
contract has   procedures/close-round.md  '不得自行設 remote'                 "不得自行設 remote"
contract has   procedures/close-round.md  '不自行新增、替換或猜測推送目的地'  "不猜測推送目的地"
contract has   procedures/close-round.md  '必要驗證已通過，證據對應最終提交的原始碼狀態'  "push 前驗證最終原始碼"
contract has   procedures/close-round.md  '沒有尚未處理的阻擋意見'            "push 前沒有未處理阻擋意見"
contract has   procedures/close-round.md  '即將推送的所有程式碼 commit 均須有對應冷審查證據；先前未審查的 commit 納入本次審查'  "即將推送的程式 commit 都有冷審查證據，未審 commit 納入本次"
contract has   SKILL  '保留專案自行設定的審查工具、額度與授權，不整份覆寫'    "升級提示保留專案冷審查規則及授權"
contract has   RULES  '有跑冷審查照 `docs/cold-review.md`〈收尾〉，沒有就寫「未經獨立審查」'        "規則檔回報委由冷審查收尾規則定義"
contract has   STATE.md  '資料遺失、誤推送或誤對外發送'                       "STATE.md 停損訊號含資料遺失／誤推送／誤對外發送"
contract has   RULES  '<檔名>\.proposed\.md'                                  "規則檔：還沒同意時改寫成 .proposed.md 並開題"
contract has   RULES  '不為這件事停下來等 user'                               "規則檔：要改受保護檔時不在任務中途停下來等"
contract lacks RULES  '不再動任何文檔'                                        "規則檔不再要求一題沒答就停掉整輪的文件工作"
contract lacks ASSETS '中文自然語言'                                          "規則檔與程序檔語言規則一致（不寫死中文自然語言）"
contract has   RULES  '`docs/procedures/workflow\.md`'                        "規則檔〈程序〉表有重複性工作的 workflow 程序"
contract has   procedures/verification.md  'commit、push 本身不是跑全套的理由'  "驗證程序：commit、push 不是跑全套的理由"
contract lacks ASSETS '全綠'                                                  "規則與程序不再要求無條件的「全綠」"
contract has   procedures/chores.md  'collab-recipes'  "成功方法候選改在專項整理時處理"

echo "== --with-design（選用的介面設計文件）=="
D="$WORK/design"; mkdir -p "$D"; git -C "$D" init -q
check "預設安裝不建 DESIGN.md 與 docs/uiux-*.md" "[ ! -e \"\$P/DESIGN.md\" ] && [ ! -e \"\$P/docs/uiux-exploration.md\" ] && [ ! -e \"\$P/docs/uiux-resources.md\" ]"
bash "$INSTALL" --layout root --project "$D" --no-hooks --with-design --dry-run > "$WORK/design-dry.out" 2>&1; RC=$?
check "--with-design --dry-run 結束碼 0，列出三個待建立，沒寫任何檔" "[ $RC -eq 0 ] && grep -q '待建立.*DESIGN.md' \"\$WORK/design-dry.out\" && grep -q '待建立.*docs/uiux-exploration.md' \"\$WORK/design-dry.out\" && grep -q '待建立.*docs/uiux-resources.md' \"\$WORK/design-dry.out\" && [ ! -e \"\$D/DESIGN.md\" ]"
bash "$INSTALL" --layout root --project "$D" --no-hooks --with-design > "$WORK/design.out" 2>&1; RC=$?
check "--with-design 結束碼 0，三個檔與 assets/design 內容相同" "[ $RC -eq 0 ] && same \"\$ASSETS/design/DESIGN.md\" \"\$D/DESIGN.md\" && same \"\$ASSETS/design/uiux-exploration.md\" \"\$D/docs/uiux-exploration.md\" && same \"\$ASSETS/design/uiux-resources.md\" \"\$D/docs/uiux-resources.md\""
echo "專案自己改過" >> "$D/DESIGN.md"; BEFORE="$(md5sum < "$D/DESIGN.md")"
bash "$INSTALL" --layout root --project "$D" --no-hooks --with-design > "$WORK/design2.out" 2>&1; RC=$?
check "重跑不覆蓋專案已改的 DESIGN.md，回報已存在" "[ $RC -eq 0 ] && [ \"\$(md5sum < \"\$D/DESIGN.md\")\" = \"\$BEFORE\" ] && grep -q '已存在.*DESIGN.md' \"\$WORK/design2.out\""
check "三個檔不進 .collab-kit-manifest（專案擁有）" "! grep -q 'DESIGN.md\|uiux-' \"\$D/.collab-kit-manifest\""
check "模板不帶特定專案的內容" "! grep -rq '高中課程\|audit-course-browser' \"\$ASSETS/design\""
KC="$WORK/kit-copy"; mkdir -p "$KC"; cp -r "$KIT/skills" "$KC/skills"; rm "$KC/skills/collab-kit-init/assets/design/uiux-resources.md"
D2="$WORK/design-missing"; mkdir -p "$D2"; git -C "$D2" init -q
bash "$KC/skills/collab-kit-init/scripts/install.sh" --project "$D2" --no-hooks --with-design > "$WORK/design-missing.out" 2>&1; RC=$?
check "--with-design 的來源缺檔：預檢中止（結束碼 3），不寫任何東西" "[ $RC -eq 3 ] && grep -q 'uiux-resources.md' \"\$WORK/design-missing.out\" && [ -z \"\$(ls -A \"\$D2\" | grep -v '^.git\$')\" ]"
check "--help 說明 --with-design" "bash \"\$INSTALL\" --help | grep -q -- '--with-design'"

echo "== 安裝選項沿用、本地改過的 kit 檔先備份 =="
O="$WORK/options"; mkdir -p "$O"; git -C "$O" init -q
bash "$INSTALL" --layout root --project "$O" --no-hooks --with-design > "$WORK/opt1.out" 2>&1; RC=$?
check "第一次安裝把選項記進清單，報告標本次指定" "[ $RC -eq 0 ] && grep -qx '# option: hooks=0 design=1 allow-push-main=0 quota-notice=1 layout=root' \"\$O/.collab-kit-manifest\" && grep -q 'hook=0（本次指定）' \"\$WORK/opt1.out\""
rm "$O/docs/uiux-resources.md"
bash "$INSTALL" --layout root --project "$O" > "$WORK/opt2.out" 2>&1; RC=$?
check "重裝不帶參數：沿用 --no-hooks 與 --with-design（補回缺的 design 檔、不裝 hook）" "[ $RC -eq 0 ] && grep -q 'hook=0（沿用上次）' \"\$WORK/opt2.out\" && [ -f \"\$O/docs/uiux-resources.md\" ] && [ ! -e \"\$O/tools/hooks\" ]"
bash "$INSTALL" --layout root --project "$O" --no-design > "$WORK/opt3.out" 2>&1; RC=$?
check "--no-design 覆蓋上次的選項並記下" "[ $RC -eq 0 ] && grep -qx '# option: hooks=0 design=0 allow-push-main=0 quota-notice=1 layout=root' \"\$O/.collab-kit-manifest\""
echo "專案自己加的一行" >> "$O/docs/procedures/questions.md"
cp "$O/docs/procedures/questions.md" "$WORK/questions-local.md"
bash "$INSTALL" --layout root --project "$O" --dry-run > "$WORK/opt4.out" 2>&1; RC=$?
check "--dry-run 預告本地改過的程序檔會留備份，不寫檔" "[ $RC -eq 0 ] && grep -q '待覆寫.*docs/procedures/questions.md（專案改過：舊檔會留成 docs/procedures/questions.md.bak' \"\$WORK/opt4.out\" && [ ! -e \"\$O/docs/procedures/questions.md.bak\" ]"
bash "$INSTALL" --layout root --project "$O" > "$WORK/opt5.out" 2>&1; RC=$?
check "本地改過的程序檔：覆寫前留成 .bak，內容就是本地版本" "[ $RC -eq 0 ] && same \"\$O/docs/procedures/questions.md.bak\" \"\$WORK/questions-local.md\" && same \"\$O/docs/procedures/questions.md\" \"\$ASSETS/procedures/questions.md\" && grep -q '覆寫.*questions.md（專案改過' \"\$WORK/opt5.out\""
check "沒改過的程序檔不留備份" "[ -z \"\$(ls \"\$O/docs/procedures\" | grep -v '^questions.md.bak\$' | grep '\.bak')\" ]"
printf '# 舊規則\n' > "$O/AGENTS.md"
bash "$INSTALL" --layout root --project "$O" > "$WORK/opt6.out" 2>&1; RC=$?
check "規則檔換新時報告列出差幾行與完整差異指令" "[ $RC -eq 0 ] && grep -q '換新.*AGENTS.md（舊檔留成 AGENTS.md.bak；與新版差 +[0-9]*／-1 行，完整差異：diff -u AGENTS.md.bak AGENTS.md）' \"\$WORK/opt6.out\""
KS="$WORK/kit-stamp"; mkdir -p "$KS"; cp -r "$KIT/skills" "$KS/skills"
S="$WORK/stamp"; mkdir -p "$S"; git -C "$S" init -q
bash "$KS/skills/collab-kit-init/scripts/install.sh" --project "$S" --no-hooks > /dev/null 2>&1; V1="$(cat "$S/.collab-kit-version")"
echo "# 版本戳測試" >> "$KS/skills/collab-kit-init/scripts/merge_hooks.py"
bash "$KS/skills/collab-kit-init/scripts/install.sh" --project "$S" --no-hooks > /dev/null 2>&1; V2="$(cat "$S/.collab-kit-version")"
mkdir -p "$KS/skills/collab-kit-init/assets/hooks/__pycache__"
bash "$KS/skills/collab-kit-init/scripts/install.sh" --project "$S" --no-hooks > /dev/null 2>&1; RC=$?; V3="$(cat "$S/.collab-kit-version")"
check "改 merge_hooks.py 版本戳就變；hooks 底下多出 __pycache__ 不影響安裝與版本戳" "[ \"\$V1\" != \"\$V2\" ] && [ $RC -eq 0 ] && [ \"\$V2\" = \"\$V3\" ]"

echo "== 文件位置（layout）=="
L="$WORK/layout-new"; mkdir -p "$L"; git -C "$L" init -q
bash "$INSTALL" --project "$L" > "$WORK/layout1.out" 2>&1; RC=$?
check "全新專案預設 layout=docs：專案文件建在 docs/，根目錄只有 AGENTS.md、CLAUDE.md" "[ $RC -eq 0 ] && [ -f \"\$L/docs/STATE.md\" ] && [ -f \"\$L/docs/QUESTIONS.md\" ] && [ -f \"\$L/docs/DECISIONS.md\" ] && [ -f \"\$L/docs/ROADMAP.md\" ] && [ -f \"\$L/docs/ROADMAP/later.md\" ] && [ ! -e \"\$L/STATE.md\" ] && [ ! -e \"\$L/ROADMAP\" ] && grep -q 'layout=docs（全新專案預設）' \"\$WORK/layout1.out\""
check "layout=docs：CLAUDE.md 匯入 @docs/STATE.md，清單記下 layout=docs" "[ \"\$(tr -d '\r' < \"\$L/CLAUDE.md\")\" = \"\$(printf '@AGENTS.md\n@docs/STATE.md')\" ] && grep -q '^# option: .*layout=docs' \"\$L/.collab-kit-manifest\""
check "layout=docs：模板裡的專案文件路徑加上 docs/，規則檔逐字等於 assets" "grep -q '\`docs/DECISIONS.md\`' \"\$L/docs/STATE.md\" && ! grep -q '\`DECISIONS.md\`' \"\$L/docs/STATE.md\" && same \"\$L/AGENTS.md\" \"\$RULES_SRC\""
missing=""
while IFS= read -r ref; do
  [ -n "$ref" ] || continue
  [ -e "$L/$ref" ] || [ -e "$L/docs/$ref" ] || missing="$missing $ref"
done < <(cd "$L" && cat AGENTS.md docs/STATE.md docs/QUESTIONS.md docs/ROADMAP.md docs/procedures/*.md docs/cold-review.md \
         | tr -d '\r' | grep -oE '`[^` <>]+`' | tr -d '`' \
         | grep -E '(/|\.(md|json|jsonl|py)$)' | grep -vE '^(cd |-|git|npm|node|https?:)' \
         | grep -vE '[*$]|…|／' | sed -E 's/[#:].*$//' | grep -vE "$ALLOW" | sort -u)
check "layout=docs：文件引用的路徑都找得到（檔名在根目錄或 docs/）（缺:${missing:- 無}）" "[ -z \"\$missing\" ]"
git -C "$L" add -A >/dev/null 2>&1
git -C "$L" -c user.email=t@t -c user.name=t commit -qm init > "$WORK/layout-commit.out" 2>&1; RC=$?
check "layout=docs：pre-commit 通過且沒有斷路徑警告" "[ $RC -eq 0 ] && ! grep -q '不存在' \"\$WORK/layout-commit.out\""
bash "$INSTALL" --project "$L" > "$WORK/layout2.out" 2>&1; RC=$?
check "重裝沿用 layout=docs" "[ $RC -eq 0 ] && grep -q 'layout=docs（沿用上次）' \"\$WORK/layout2.out\" && [ ! -e \"\$L/STATE.md\" ]"
bash "$INSTALL" --project "$L" --layout root > "$WORK/layout3.out" 2>&1; RC=$?
check "裝過之後不能切換 layout：結束碼 3" "[ $RC -eq 3 ] && grep -q '不能切換' \"\$WORK/layout3.out\""
L2="$WORK/layout-old"; mkdir -p "$L2"; git -C "$L2" init -q; printf '# 現況\n' > "$L2/STATE.md"
bash "$INSTALL" --project "$L2" > "$WORK/layout4.out" 2>&1; RC=$?
check "根目錄已有 STATE.md 的舊專案：沒指定就用 root，既有檔不動" "[ $RC -eq 0 ] && grep -q 'layout=root（既有專案，沿用根目錄）' \"\$WORK/layout4.out\" && [ \"\$(cat \"\$L2/STATE.md\")\" = '# 現況' ] && [ ! -e \"\$L2/docs/STATE.md\" ]"
L3="$WORK/layout-clash"; mkdir -p "$L3"; git -C "$L3" init -q; printf '# 現況\n' > "$L3/STATE.md"
bash "$INSTALL" --project "$L3" --layout docs > "$WORK/layout5.out" 2>&1; RC=$?
check "根目錄已有專案文件卻指定 --layout docs：結束碼 3，不寫任何東西" "[ $RC -eq 3 ] && [ \"\$(ls -A \"\$L3\" | grep -v '^.git\$')\" = 'STATE.md' ]"

echo "== 升級計畫（plan.py、--plan）=="
PLAN="$KIT/skills/collab-kit-init/scripts/plan.py"
G="$WORK/plan"; mkdir -p "$G"; git -C "$G" init -q
bash "$INSTALL" --layout root --project "$G" > /dev/null 2>&1
python3 "$PLAN" --project "$G" > "$WORK/plan0.out" 2>&1; RC=$?
check "剛裝完：全部 same，沒有孤兒（版本戳不算）" "[ $RC -eq 0 ] && grep -q 'same [0-9]*、create 0、update 0、keep-local 0、conflict 0、orphan 0' \"\$WORK/plan0.out\""
echo "專案自己加的一行" >> "$G/docs/procedures/chores.md"
cp "$G/docs/procedures/chores.md" "$WORK/chores-local.md"
python3 "$PLAN" --project "$G" --json "$WORK/plan.json" > "$WORK/plan1.out" 2>&1; RC=$?
check "只有專案改過的檔判為 keep-local" "[ $RC -eq 0 ] && grep -q 'keep-local 1' \"\$WORK/plan1.out\" && grep -q 'docs/procedures/chores.md' \"\$WORK/plan1.out\""
bash "$INSTALL" --layout root --project "$G" --plan "$WORK/plan.json" > "$WORK/plan2.out" 2>&1; RC=$?
check "--plan：keep-local 的檔不覆寫，報告寫保留" "[ $RC -eq 0 ] && same \"\$G/docs/procedures/chores.md\" \"\$WORK/chores-local.md\" && grep -q '保留.*docs/procedures/chores.md' \"\$WORK/plan2.out\" && [ ! -e \"\$G/docs/procedures/chores.md.bak\" ]"
python3 "$PLAN" --project "$G" > "$WORK/plan3.out" 2>&1
check "保留之後再算一次仍是 keep-local（清單沿用上次的雜湊）" "grep -q 'keep-local 1' \"\$WORK/plan3.out\""
python3 "$PLAN" --project "$G" --json "$WORK/plan-b.json" > /dev/null 2>&1
echo "又改了一行" >> "$G/docs/procedures/questions.md"
bash "$INSTALL" --layout root --project "$G" --plan "$WORK/plan-b.json" > "$WORK/plan4.out" 2>&1; RC=$?
check "產生計畫後專案又變：--plan 結束碼 3，不寫任何東西" "[ $RC -eq 3 ] && grep -q '有變' \"\$WORK/plan4.out\" && grep -q '又改了一行' \"\$G/docs/procedures/questions.md\""
check "計畫記 kit 的 commit 與安裝腳本雜湊" "python3 -c 'import json,sys; k=json.load(open(sys.argv[1],encoding=\"utf-8\"))[\"kit\"]; sys.exit(not (k[\"commit\"]==sys.argv[2] and len(k[\"scripts\"])==32))' \"\$WORK/plan-b.json\" \"\$(git -C \"\$KIT\" rev-parse HEAD)\""
python3 "$PLAN" --project "$G" --json "$WORK/plan-c.json" > /dev/null 2>&1
bash "$INSTALL" --layout root --project "$G" --no-hooks --plan "$WORK/plan-c.json" > "$WORK/plan6.out" 2>&1; RC=$?
check "--plan 時本次選項和計畫不同（--no-hooks）：結束碼 3" "[ $RC -eq 3 ] && grep -q '安裝選項和產生計畫時不同.*hooks：計畫 1、本次 0' \"\$WORK/plan6.out\" && [ -f \"\$G/tools/hooks/collab_hook.py\" ]"
GL="$WORK/plan-legacy"; mkdir -p "$GL"; git -C "$GL" init -q
bash "$INSTALL" --layout root --project "$GL" > /dev/null 2>&1
sed -i '/^# option:/d' "$GL/.collab-kit-manifest"
python3 "$PLAN" --project "$GL" --json "$WORK/plan-legacy.json" > /dev/null 2>&1
bash "$INSTALL" --layout root --project "$GL" --no-hooks --plan "$WORK/plan-legacy.json" > "$WORK/plan-legacy.out" 2>&1; RC=$?
check "舊清單沒記選項：--plan 加 --no-hooks 以預設 hooks=1 比對，結束碼 3" "[ $RC -eq 3 ] && grep -q 'hooks：計畫 1、本次 0' \"\$WORK/plan-legacy.out\""
KS="$WORK/kit-script"; mkdir -p "$KS"; cp -r "$KIT/skills" "$KS/skills"
python3 "$KS/skills/collab-kit-init/scripts/plan.py" --project "$G" --json "$WORK/plan-d.json" > /dev/null 2>&1
echo "# 只改安裝腳本" >> "$KS/skills/collab-kit-init/scripts/install.sh"
bash "$KS/skills/collab-kit-init/scripts/install.sh" --layout root --project "$G" --plan "$WORK/plan-d.json" > "$WORK/plan7.out" 2>&1; RC=$?
check "產生計畫後只改了 kit 的安裝腳本：--plan 結束碼 3" "[ $RC -eq 3 ] && grep -q 'kit 換了版本' \"\$WORK/plan7.out\""
KP="$WORK/kit-plan"; mkdir -p "$KP"; cp -r "$KIT/skills" "$KP/skills"
echo "kit 新版加的一行" >> "$KP/skills/collab-kit-init/assets/procedures/questions.md"
python3 "$KP/skills/collab-kit-init/scripts/plan.py" --project "$G" > "$WORK/plan5.out" 2>&1
check "兩邊都改的檔判為 conflict，摘要附專案現況對新版的差異" "grep -q 'conflict 1' \"\$WORK/plan5.out\" && grep -q '+kit 新版加的一行' \"\$WORK/plan5.out\" && grep -q -- '-又改了一行' \"\$WORK/plan5.out\""

echo "== 移除 hook（--remove-hooks）=="
R="$WORK/remove"; mkdir -p "$R"; git -C "$R" init -q
bash "$INSTALL" --layout root --project "$R" > /dev/null 2>&1
printf '{\n  "permissions": {"allow": ["Bash(ls)"]}\n}\n' > "$WORK/perm.json"
python3 -c 'import json,sys; d=json.load(open(sys.argv[1],encoding="utf-8")); d["permissions"]={"allow":["Bash(ls)"]}; json.dump(d,open(sys.argv[1],"w",encoding="utf-8"))' "$R/.claude/settings.json"
bash "$INSTALL" --layout root --project "$R" --remove-hooks --with-hooks > "$WORK/rm0.out" 2>&1; RC=$?
check "--remove-hooks 加 --with-hooks：結束碼 2" "[ $RC -eq 2 ]"
bash "$INSTALL" --layout root --project "$R" --remove-hooks --dry-run > "$WORK/rm1.out" 2>&1; RC=$?
check "--remove-hooks --dry-run：只預告，不刪" "[ $RC -eq 0 ] && grep -q '待移除.*tools/hooks/collab_hook.py' \"\$WORK/rm1.out\" && [ -f \"\$R/tools/hooks/collab_hook.py\" ]"
bash "$INSTALL" --layout root --project "$R" --remove-hooks > "$WORK/rm2.out" 2>&1; RC=$?
check "--remove-hooks：刪 kit 的 hook 腳本、pre-commit 與設定裡的項目，其他設定保留" "[ $RC -eq 0 ] && [ ! -e \"\$R/tools/hooks\" ] && [ ! -e \"\$R/.git/hooks/pre-commit\" ] && ! grep -q collab_hook \"\$R/.claude/settings.json\" \"\$R/.codex/hooks.json\" && grep -q 'Bash(ls)' \"\$R/.claude/settings.json\""
check "--remove-hooks 之後清單記 hooks=0、不再列 hook 腳本" "grep -q '^# option: hooks=0' \"\$R/.collab-kit-manifest\" && ! grep -q 'tools/hooks/' \"\$R/.collab-kit-manifest\""
bash "$INSTALL" --layout root --project "$R" > "$WORK/rm3.out" 2>&1; RC=$?
R2="$WORK/remove-link"; mkdir -p "$R2" "$WORK/remove-outside"; git -C "$R2" init -q
bash "$INSTALL" --layout root --project "$R2" > /dev/null 2>&1
mv "$R2/tools/hooks" "$WORK/remove-outside/hooks"
if ln -s "$WORK/remove-outside/hooks" "$R2/tools/hooks" 2>/dev/null; then
  bash "$INSTALL" --layout root --project "$R2" --remove-hooks > "$WORK/rm-link.out" 2>&1; RC2=$?
  check "--remove-hooks：tools/hooks 是 symlink 目錄時中止（結束碼 3），連結另一端的檔不刪" "[ $RC2 -eq 3 ] && [ -f \"\$WORK/remove-outside/hooks/collab_hook.py\" ]"
else
  echo "  skip  這個環境建不出 symlink，略過 --remove-hooks 的 symlink 目錄檢查"
fi
R3="$WORK/remove-edited"; mkdir -p "$R3"; git -C "$R3" init -q
bash "$INSTALL" --layout root --project "$R3" > /dev/null 2>&1
echo "# 專案自己加的" >> "$R3/tools/hooks/doc_check.py"
bash "$INSTALL" --layout root --project "$R3" --remove-hooks > "$WORK/rm-edited.out" 2>&1; RC3=$?
check "--remove-hooks：專案改過的 hook 腳本先備份再刪" "[ $RC3 -eq 0 ] && grep -q '專案自己加的' \"\$R3/tools/hooks/doc_check.py.bak\" && [ ! -e \"\$R3/tools/hooks/doc_check.py\" ] && grep -q '移除.*doc_check.py（專案改過' \"\$WORK/rm-edited.out\""
R4="$WORK/remove-unlisted"; mkdir -p "$R4"; git -C "$R4" init -q
bash "$INSTALL" --layout root --project "$R4" --no-hooks > /dev/null 2>&1
mkdir -p "$R4/tools/hooks"; echo "# 專案自己的 doc_check" > "$R4/tools/hooks/doc_check.py"
bash "$INSTALL" --layout root --project "$R4" --remove-hooks > "$WORK/rm-unlisted.out" 2>&1; RC4=$?
check "--remove-hooks：不在安裝清單的同名 hook 檔不刪" "[ $RC4 -eq 0 ] && grep -q '專案自己的 doc_check' \"\$R4/tools/hooks/doc_check.py\" && grep -q '保留.*doc_check.py（不在安裝清單' \"\$WORK/rm-unlisted.out\""
check "移除後重裝沿用不裝" "[ $RC -eq 0 ] && grep -q 'hook=0（沿用上次）' \"\$WORK/rm3.out\" && [ ! -e \"\$R/tools/hooks\" ]"

echo
QN="$WORK/quota"; mkdir -p "$QN"; git -C "$QN" init -q
bash "$INSTALL" --layout root --project "$QN" > "$WORK/qn1.out" 2>&1; RC=$?
check "預設裝額度提醒 mod（不含測試檔），清單列入" "[ $RC -eq 0 ] && cmp -s \"\$KIT/skills/collab-kit-init/assets/quota-notice/hooks/register.ts\" \"\$QN/.claude/skills/quota-notice/hooks/register.ts\" && [ -f \"\$QN/.claude/skills/quota-notice/.claude-plugin/plugin.json\" ] && [ ! -e \"\$QN/.claude/skills/quota-notice/hooks/register.test.ts\" ] && grep -q '  .claude/skills/quota-notice/hooks/register.ts\$' \"\$QN/.collab-kit-manifest\""
echo "// 專案改的" >> "$QN/.claude/skills/quota-notice/hooks/register.ts"
bash "$INSTALL" --layout root --project "$QN" --no-quota-notice > "$WORK/qn2.out" 2>&1; RC=$?
check "--no-quota-notice：不覆寫已裝的 mod、清單沿用雜湊、記下 0" "[ $RC -eq 0 ] && grep -q '專案改的' \"\$QN/.claude/skills/quota-notice/hooks/register.ts\" && grep -q '  .claude/skills/quota-notice/hooks/register.ts\$' \"\$QN/.collab-kit-manifest\" && grep -q '^# option: .*quota-notice=0' \"\$QN/.collab-kit-manifest\" && ! grep -q '孤兒.*quota-notice' \"\$WORK/qn2.out\""
bash "$INSTALL" --layout root --project "$QN" > "$WORK/qn3.out" 2>&1; RC=$?
check "重裝沿用 quota-notice=0" "[ $RC -eq 0 ] && grep -q 'quota-notice=0（沿用上次）' \"\$WORK/qn3.out\" && grep -q '專案改的' \"\$QN/.claude/skills/quota-notice/hooks/register.ts\""
bash "$INSTALL" --layout root --project "$QN" --with-quota-notice > "$WORK/qn4.out" 2>&1; RC=$?
check "--with-quota-notice：覆寫改過的 mod 前先備份" "[ $RC -eq 0 ] && grep -q '專案改的' \"\$QN/.claude/skills/quota-notice/hooks/register.ts.bak\" && ! grep -q '專案改的' \"\$QN/.claude/skills/quota-notice/hooks/register.ts\""
sed -i '/^# option:/d' "$QN/.collab-kit-manifest"
python3 "$PLAN" --project "$QN" --json "$WORK/plan-qn.json" > /dev/null 2>&1
bash "$INSTALL" --layout root --project "$QN" --plan "$WORK/plan-qn.json" > "$WORK/qn5.out" 2>&1; RC=$?
check "舊清單沒記選項：不帶選項的 --plan 照預設通過" "[ $RC -eq 0 ]"

QK="$(sed -n 's/^# kit: //p' "$QN/.collab-kit-manifest")"
check "清單記 kit commit，git 目錄記本機 kit 路徑" "[ \"\${QK%% *}\" = \"\$(git -C \"\$KIT\" rev-parse HEAD)\" ] && [ -f \"\$QN/.git/collab-kit-source\" ]"
CR="$WORK/credkit"; mkdir -p "$CR"; git -C "$CR" init -q; cp -r "$KIT/skills" "$CR/skills"
git -C "$CR" add -A; git -C "$CR" -c user.name=t -c user.email=t@t commit -qm kit
git -C "$CR" remote add origin 'https://user:p@ss@example.com/x/kit.git'
CP="$WORK/credproj"; mkdir -p "$CP"; git -C "$CP" init -q
bash "$CR/skills/collab-kit-init/scripts/install.sh" --layout root --project "$CP" > "$WORK/cred.out" 2>&1; RC=$?
check "上游網址的帳密（含密碼裡的 @）不進清單" "[ $RC -eq 0 ] && grep -qx \"# kit: \$(git -C \"\$CR\" rev-parse HEAD) https://example.com/x/kit.git\" \"\$CP/.collab-kit-manifest\" && ! grep -q 'p@ss\|user:' \"\$CP/.collab-kit-manifest\""
git -C "$CR" remote remove origin
CQ="$WORK/credproj2"; mkdir -p "$CQ"; git -C "$CQ" init -q
bash "$CR/skills/collab-kit-init/scripts/install.sh" --layout root --project "$CQ" > "$WORK/cred2.out" 2>&1; RC=$?
check "kit 沒有 origin：清單不記 kit 行，也不寫本機路徑" "[ $RC -eq 0 ] && ! grep -q '^# kit:' \"\$CQ/.collab-kit-manifest\" && [ ! -e \"\$CQ/.git/collab-kit-source\" ]"
NH="$WORK/nohook-quota"; mkdir -p "$NH"; git -C "$NH" init -q
bash "$INSTALL" --layout root --project "$NH" --no-hooks > "$WORK/nohook-quota.out" 2>&1; RC=$?
check "單獨 --no-hooks：不寫 hook 設定與腳本，額度提醒 mod 照裝" "[ $RC -eq 0 ] && [ ! -e \"\$NH/.claude/settings.json\" ] && [ ! -e \"\$NH/.codex\" ] && [ ! -e \"\$NH/tools/hooks\" ] && [ -f \"\$NH/.claude/skills/quota-notice/hooks/register.ts\" ]"

echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
