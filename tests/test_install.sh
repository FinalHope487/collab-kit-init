#!/usr/bin/env bash
# install.sh 的驗收：對暫存目錄真跑腳本，斷言建出的檔案與內容。
# 用法: bash tests/test_install.sh
set -uo pipefail
# Git Bash 的 ln -s 預設會改成複製檔案；要求建真 symlink，建不出來就讓 ln 失敗，而不是悄悄測到複本。
export MSYS="${MSYS:+$MSYS }winsymlinks:nativestrict"

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INSTALL="$KIT/skills/collab-kit-init/scripts/install.sh"
ASSETS="$KIT/skills/collab-kit-init/assets"
RULES_SRC="$ASSETS/claude-md-rules.md"

PASS=0; FAIL=0
ok()   { PASS=$((PASS + 1)); echo "  ok    $1"; }
bad()  { FAIL=$((FAIL + 1)); echo "  FAIL  $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
same() { cmp -s <(tr -d '\r' < "$1") <(tr -d '\r' < "$2"); }
TWO_IMPORTS="$(printf '@AGENTS.md\n@STATE.md')"
claude_is_two_imports() { [ "$(tr -d '\r' < "$1/CLAUDE.md")" = "$TWO_IMPORTS" ]; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# 安裝後要存在的檔
FILES=(
  CLAUDE.md AGENTS.md STATE.md DECISIONS.md QUESTIONS.md
  ROADMAP.md ROADMAP/later.md ROADMAP/parked.md
  docs/spec.md docs/plans/README.md
  docs/project-rules.md docs/testing.md docs/cold-review.md
  tools/outline.py .collab-kit-version
)

echo "== 全新專案 =="
P="$WORK/fresh"; mkdir -p "$P"; git -C "$P" init -q
bash "$INSTALL" --project "$P" > "$WORK/fresh.out" 2>&1; RC=$?
check "腳本結束碼 0" "[ $RC -eq 0 ]"
check "預設安裝 hook：tools/hooks、兩份設定檔、pre-commit 都在" "[ -f \"\$P/tools/hooks/collab_hook.py\" ] && [ -f \"\$P/.claude/settings.json\" ] && [ -f \"\$P/.codex/hooks.json\" ] && [ -f \"\$P/.git/hooks/pre-commit\" ]"
check "報告有〈安裝的 hook〉並逐項列出事件與設定檔" "grep -q '== 安裝的 hook' \"\$WORK/fresh.out\" && grep -q '.claude/settings.json（claude）' \"\$WORK/fresh.out\" && grep -q '.codex/hooks.json（codex）' \"\$WORK/fresh.out\" && grep -qF -- '- PreToolUse（matcher: ^(?:Bash|PowerShell|Edit|Write|MultiEdit|Read|mcp__.*(?:browser|playwright|devtools|cua_repl).*)\$）：' \"\$WORK/fresh.out\" && grep -q -- '- Stop：' \"\$WORK/fresh.out\""
P2="$WORK/fresh-nohooks"; mkdir -p "$P2"; git -C "$P2" init -q
bash "$INSTALL" --project "$P2" --no-hooks > "$WORK/nohooks.out" 2>&1; RC=$?
check "--no-hooks：結束碼 0，報告寫『未安裝 hook』" "[ $RC -eq 0 ] && grep -q '未安裝 hook' \"\$WORK/nohooks.out\""
check "--no-hooks：沒有 tools/hooks、.claude、.codex、pre-commit" "[ ! -e \"\$P2/tools/hooks\" ] && [ ! -e \"\$P2/.claude\" ] && [ ! -e \"\$P2/.codex\" ] && [ ! -e \"\$P2/.git/hooks/pre-commit\" ]"
P2="$WORK/nogit-default"; mkdir -p "$P2"
bash "$INSTALL" --project "$P2" > "$WORK/nogit.out" 2>&1; RC=$?
check "非 git 專案不加參數：結束碼 3、提示 --no-hooks、不寫任何東西" "[ $RC -eq 3 ] && grep -q -- '--no-hooks' \"\$WORK/nogit.out\" && [ -z \"\$(ls -A \"\$P2\")\" ]"
bash "$INSTALL" --project "$P2" --no-hooks --allow-push-main > "$WORK/nohooks-allow.out" 2>&1; RC=$?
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
# 例外：用到才建的檔，與規則裡當作檔名家族提到的字。
ALLOW='^(docs/troubleshooting\.md|docs/environment\.md|docs/spec\.proposed\.md|docs/specs/.*|docs/plans/.+|\.github/.*|archive/)$'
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
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/old.out" 2>&1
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
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/rerun.out" 2>&1
check "規則檔已是新版時不產生 .bak" "[ ! -e \"\$P/AGENTS.md.bak\" ]"
check "重跑不再往 CLAUDE.md 加行" "cmp -s \"\$P/CLAUDE.md\" \"\$WORK/claude.after\""
check "重跑回報版本未變" "grep -q '未變' \"\$WORK/rerun.out\""

echo "== 既有 CLAUDE.md 沒有 @ 匯入（規則直接寫在裡面） =="
P="$WORK/inline"; mkdir -p "$P"; git -C "$P" init -q
printf '# 我的規則\n\n直接寫在 CLAUDE.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/inline.out" 2>&1
check "舊 CLAUDE.md 留在 CLAUDE.md.bak" "grep -q '直接寫在 CLAUDE.md' \"\$P/CLAUDE.md.bak\""
check "CLAUDE.md 換成兩行匯入" "claude_is_two_imports \"\$P\""
check "規則寫進 AGENTS.md" "same \"\$P/AGENTS.md\" \"\$RULES_SRC\""

echo "== CLAUDE.md 另外匯入其他檔（團隊規則、個人檔） =="
P="$WORK/other"; mkdir -p "$P/docs"; git -C "$P" init -q
printf '# 團隊規則\n\n團隊自己的內容\n' > "$P/docs/team-rules.md"
printf '前言\n@docs/team-rules.md\n@~/personal.md\n' > "$P/CLAUDE.md"
cp "$P/docs/team-rules.md" "$WORK/team.orig"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/other.out" 2>&1
check "規則一律寫進 AGENTS.md" "same \"\$P/AGENTS.md\" \"\$RULES_SRC\""
check "被匯入的團隊規則檔原封不動" "cmp -s \"\$P/docs/team-rules.md\" \"\$WORK/team.orig\""
check "CLAUDE.md 保留原有匯入" "grep -qx '@docs/team-rules.md' \"\$P/CLAUDE.md\" && grep -qx '@~/personal.md' \"\$P/CLAUDE.md\""
check "CLAUDE.md 補上 @AGENTS.md 與 @STATE.md" "grep -qx '@AGENTS.md' \"\$P/CLAUDE.md\" && grep -qx '@STATE.md' \"\$P/CLAUDE.md\""
check "CLAUDE.md 不產生 .bak（內容沒被取代）" "[ ! -e \"\$P/CLAUDE.md.bak\" ]"
check "回報提醒另外匯入的檔" "grep -q 'docs/team-rules.md' \"\$WORK/other.out\" && grep -q '手動移除' \"\$WORK/other.out\""
cp "$P/CLAUDE.md" "$WORK/other.claude"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/other2.out" 2>&1
check "重跑不再往 CLAUDE.md 加行" "cmp -s \"\$P/CLAUDE.md\" \"\$WORK/other.claude\""

echo "== 匯入判斷：fence、註解、行尾空白、./ 前綴 =="
P="$WORK/fence"; mkdir -p "$P"; git -C "$P" init -q
printf '```\n@AGENTS.md\n@STATE.md\n```\n@docs/x.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/fence.out" 2>&1
check "fence 裡的匯入不算數：補上 @AGENTS.md 與 @STATE.md" "[ \"\$(tail -n 2 \"\$P/CLAUDE.md\")\" = \"\$TWO_IMPORTS\" ]"
P="$WORK/cmt"; mkdir -p "$P"; git -C "$P" init -q
printf '<!--\n@AGENTS.md\n-->\n@docs/x.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/cmt.out" 2>&1
check "HTML 註解裡的匯入不算數" "[ \"\$(tail -n 2 \"\$P/CLAUDE.md\")\" = \"\$TWO_IMPORTS\" ]"
P="$WORK/trail"; mkdir -p "$P"; git -C "$P" init -q
printf '@AGENTS.md  \n@docs/x.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/trail.out" 2>&1
check "行尾空白的 @AGENTS.md 不重複加行" "[ \"\$(grep -c '^@AGENTS\\.md' \"\$P/CLAUDE.md\")\" = 1 ]"
P="$WORK/dot"; mkdir -p "$P"; git -C "$P" init -q
printf '@./AGENTS.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/dot.out" 2>&1
check "@./AGENTS.md 視為 @AGENTS.md，不重複加行" "[ \"\$(grep -c 'AGENTS\\.md' \"\$P/CLAUDE.md\")\" = 1 ]"
check "@./AGENTS.md 不被當成『另外匯入』提醒" "! grep -q '另外匯入' \"\$WORK/dot.out\""

echo "== symlink 與既有 .bak：不得遺失使用者檔案 =="
P="$WORK/sym"; mkdir -p "$P"; git -C "$P" init -q
printf '# my rules\nkeep me\n' > "$P/AGENTS.md"
ln -s AGENTS.md "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/sym.out" 2>&1; RC=$?
check "CLAUDE.md 是 symlink 時結束碼 3" "[ $RC -eq 3 ]"
check "symlink 情況不寫入任何東西（AGENTS.md 原樣、無 STATE.md）" "grep -q 'keep me' \"\$P/AGENTS.md\" && [ ! -e \"\$P/STATE.md\" ] && [ ! -e \"\$P/AGENTS.md.bak\" ]"
bash "$INSTALL" --project "$P" --no-hooks --dry-run > "$WORK/sym2.out" 2>&1; RC=$?
check "symlink 情況 --dry-run 也中止" "[ $RC -eq 3 ]"
P="$WORK/bak"; mkdir -p "$P"; git -C "$P" init -q
printf 'v1\n' > "$P/AGENTS.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/bak1.out" 2>&1
printf 'v2\n' > "$P/AGENTS.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/bak2.out" 2>&1
check "既有 AGENTS.md.bak 不被覆寫（仍是 v1）" "grep -qx 'v1' \"\$P/AGENTS.md.bak\""
check "第二份舊檔留成 AGENTS.md.bak.1（v2）" "grep -qx 'v2' \"\$P/AGENTS.md.bak.1\""
P="$WORK/bakdangle"; mkdir -p "$P"; git -C "$P" init -q
printf 'v1\n' > "$P/AGENTS.md"
if ln -s "$WORK/bakdangle-gone.txt" "$P/AGENTS.md.bak" 2>/dev/null && [ -L "$P/AGENTS.md.bak" ]; then
  bash "$INSTALL" --project "$P" --no-hooks > "$WORK/bakdangle.out" 2>&1
  check "斷掉的 symlink 佔著 .bak 名稱：不寫穿，舊檔改留成 .bak.1" "[ ! -e \"$WORK/bakdangle-gone.txt\" ] && grep -qx 'v1' \"\$P/AGENTS.md.bak.1\""
else
  echo "  skip  斷掉的 .bak symlink（這個環境建不出檔案 symlink）"
fi
P="$WORK/dry2"; mkdir -p "$P"
bash "$INSTALL" --project "$P" --no-hooks --dry-run > "$WORK/dry2.out" 2>&1
check "CLAUDE.md 不存在時 --dry-run 印『待建立』" "grep -q '待建立 CLAUDE.md' \"\$WORK/dry2.out\""

echo "== 匯入判斷（續）：~~~ fence、四反引號、BOM、句中註解、重複匯入 =="
P="$WORK/tilde"; mkdir -p "$P"; git -C "$P" init -q
printf '~~~\n@AGENTS.md\n@STATE.md\n~~~\n@docs/x.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/tilde.out" 2>&1
check "~~~ fence 裡的匯入不算數" "[ \"\$(tail -n 2 \"\$P/CLAUDE.md\")\" = \"\$TWO_IMPORTS\" ]"
P="$WORK/fence4"; mkdir -p "$P"; git -C "$P" init -q
printf '````\n```\n````\n@AGENTS.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/fence4.out" 2>&1
check "四反引號 fence 內夾三反引號不翻轉狀態：fence 外的匯入仍算數，不整份換掉" "[ ! -e \"\$P/CLAUDE.md.bak\" ] && grep -qx '@STATE.md' \"\$P/CLAUDE.md\" && [ \"\$(grep -c '^@AGENTS.md\$' \"\$P/CLAUDE.md\")\" = 1 ]"
P="$WORK/bom"; mkdir -p "$P"; git -C "$P" init -q
printf '\xef\xbb\xbf@AGENTS.md\n@STATE.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/bom.out" 2>&1
check "BOM 開頭的 @AGENTS.md 不重複加行" "[ \"\$(grep -c 'AGENTS\\.md' \"\$P/CLAUDE.md\")\" = 1 ]"
P="$WORK/inc"; mkdir -p "$P"; git -C "$P" init -q
printf 'text <!-- start\n@AGENTS.md\n-->\n@docs/x.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/inc.out" 2>&1
check "句中開始的 HTML 註解裡的匯入不算數" "[ \"\$(tail -n 2 \"\$P/CLAUDE.md\")\" = \"\$TWO_IMPORTS\" ]"
P="$WORK/dupimp"; mkdir -p "$P"; git -C "$P" init -q
printf '@docs/x.md\n@docs/x.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/dupimp.out" 2>&1
check "同一個匯入寫兩次，提醒只列一次且沒有多餘空白" "grep -q '另外匯入：docs/x.md。' \"\$WORK/dupimp.out\""

echo "== 預檢：硬連結、目錄、斷掉的 symlink、AGENTS.md 是 symlink =="
P="$WORK/hard"; mkdir -p "$P"; git -C "$P" init -q
printf '# rules\nkeep\n' > "$P/CLAUDE.md"; ln "$P/CLAUDE.md" "$P/AGENTS.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/hard.out" 2>&1; RC=$?
check "CLAUDE.md 與 AGENTS.md 是硬連結時結束碼 3" "[ $RC -eq 3 ]"
check "硬連結情況不寫入任何東西" "grep -q 'keep' \"\$P/CLAUDE.md\" && [ ! -e \"\$P/STATE.md\" ] && [ ! -e \"\$P/AGENTS.md.bak\" ]"
P="$WORK/cdir"; mkdir -p "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/cdir.out" 2>&1; RC=$?
check "CLAUDE.md 是目錄時結束碼 3，且沒有裝一半（無 AGENTS.md）" "[ $RC -eq 3 ] && [ ! -e \"\$P/AGENTS.md\" ]"
P="$WORK/adir"; mkdir -p "$P/AGENTS.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/adir.out" 2>&1; RC=$?
check "AGENTS.md 是目錄時結束碼 3，規則沒被複製進目錄" "[ $RC -eq 3 ] && [ -z \"\$(ls -A \"\$P/AGENTS.md\")\" ]"
P="$WORK/dangle"; mkdir -p "$P"; ln -s "$WORK/nowhere.md" "$P/STATE.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/dangle.out" 2>&1; RC=$?
check "STATE.md 是斷掉的 symlink 時結束碼 3，且沒有裝一半" "[ $RC -eq 3 ] && [ ! -e \"\$P/AGENTS.md\" ]"
bash "$INSTALL" --project "$P" --no-hooks --dry-run > "$WORK/dangle2.out" 2>&1; RC=$?
check "斷掉的 symlink 情況 --dry-run 也中止（乾跑與實跑一致）" "[ $RC -eq 3 ]"
P="$WORK/asym"; mkdir -p "$P"; git -C "$P" init -q
printf 'real\n' > "$P/CLAUDE.md"; ln -s CLAUDE.md "$P/AGENTS.md"
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/asym.out" 2>&1; RC=$?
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
    bash "$INSTALL" --project "$P" --no-hooks > "$WORK/dirlink.out" 2>&1; RC=$?
    check "$D 是 symlink 目錄時結束碼 3" "[ $RC -eq 3 ]"
    check "$D 是 symlink 目錄時訊息指名 $D" "grep -q \"$D 是 symlink\" \"\$WORK/dirlink.out\""
    check "$D 是 symlink 目錄時沒有任何東西寫到連結另一端" "[ -z \"\$(ls -A \"\$OUT\")\" ] && [ \"\$before\" = \"\$(tree_hash \"\$OUT\")\" ]"
    check "$D 是 symlink 目錄時沒有裝一半（無 AGENTS.md）" "[ ! -e \"\$P/AGENTS.md\" ]"
    bash "$INSTALL" --project "$P" --no-hooks --dry-run > "$WORK/dirlink2.out" 2>&1; RC=$?
    check "$D 是 symlink 目錄時 --dry-run 也中止" "[ $RC -eq 3 ]"
  else
    echo "  skip  $D symlink 目錄（這個環境建不出 symlink 或 junction）"
  fi
done
for D in .claude .codex tools/hooks; do
  OUT="$WORK/out-hk-$(echo "$D" | tr / _)"; P="$WORK/hooklink-$(echo "$D" | tr / _)"; mkdir -p "$OUT" "$P"; git -C "$P" init -q
  [ "$D" != tools/hooks ] || mkdir -p "$P/tools"
  if make_dir_link "$P/$D" "$OUT"; then
    bash "$INSTALL" --project "$P" --with-hooks > "$WORK/hooklink.out" 2>&1; RC=$?
    check "--with-hooks：$D 是 symlink 目錄時結束碼 3" "[ $RC -eq 3 ]"
    check "--with-hooks：$D 是 symlink 目錄時沒有任何東西寫到連結另一端" "[ -z \"\$(ls -A \"\$OUT\")\" ]"
    check "--with-hooks：$D 是 symlink 目錄時沒有裝一半（無 AGENTS.md、無 pre-commit）" "[ ! -e \"\$P/AGENTS.md\" ] && [ ! -e \"\$P/.git/hooks/pre-commit\" ]"
  else
    echo "  skip  $D symlink 目錄（這個環境建不出 symlink 或 junction）"
  fi
done
P="$WORK/okdirs"; mkdir -p "$P/docs"; git -C "$P" init -q
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/okdirs.out" 2>&1; RC=$?
check "docs 是一般目錄時照常安裝（預檢沒有誤擋）" "[ $RC -eq 0 ] && [ -f \"\$P/docs/procedures/questions.md\" ]"
EXT="$WORK/ext-files"; mkdir -p "$EXT"; printf 'unrelated\n' > "$EXT/target.txt"
P="$WORK/verlink"; mkdir -p "$P"; git -C "$P" init -q
if make_file_link "$P/.collab-kit-version" "$EXT/target.txt"; then
  bash "$INSTALL" --project "$P" --no-hooks > "$WORK/verlink.out" 2>&1; RC=$?
  check ".collab-kit-version 是指向既有檔的 symlink 時結束碼 3，目標檔原樣" "[ $RC -eq 3 ] && [ \"\$(cat \"\$EXT/target.txt\")\" = unrelated ]"
  check ".collab-kit-version 是 symlink 時沒有裝一半" "[ ! -e \"\$P/AGENTS.md\" ]"
else
  echo "  skip  .collab-kit-version symlink（這個環境建不出檔案 symlink）"
fi
P="$WORK/proclink"; mkdir -p "$P/docs/procedures"; git -C "$P" init -q
if make_file_link "$P/docs/procedures/questions.md" "$EXT/target.txt"; then
  bash "$INSTALL" --project "$P" --no-hooks > "$WORK/proclink.out" 2>&1; RC=$?
  check "程序檔是指向既有檔的 symlink 時結束碼 3，目標檔原樣" "[ $RC -eq 3 ] && [ \"\$(cat \"\$EXT/target.txt\")\" = unrelated ]"
else
  echo "  skip  程序檔 symlink（這個環境建不出檔案 symlink）"
fi

echo "== --backup-dir：備份寫到專案外，專案內不留 .bak =="
no_bak_in() { [ -z "$(cd "$1" && find . -path ./.git -prune -o -name '*.bak*' -print)" ]; }
P="$WORK/bkp"; BK="$WORK/backups/bkp/run1"; mkdir -p "$P"; git -C "$P" init -q
printf 'v1\n' > "$P/AGENTS.md"; printf '# 我的規則\n直接寫在 CLAUDE.md\n' > "$P/CLAUDE.md"
bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bkp1.out" 2>&1; RC=$?
check "--backup-dir 結束碼 0" "[ $RC -eq 0 ]"
check "--backup-dir：專案內沒有任何 .bak" "no_bak_in \"\$P\""
check "--backup-dir：舊 AGENTS.md 備份在 <dir>/AGENTS.md" "grep -qx 'v1' \"\$BK/AGENTS.md\""
check "--backup-dir：舊 CLAUDE.md 備份在 <dir>/CLAUDE.md" "grep -q '直接寫在 CLAUDE.md' \"\$BK/CLAUDE.md\""
check "--backup-dir：index.md 列出兩個備份" "grep -q 'AGENTS.md' \"\$BK/index.md\" && grep -q 'CLAUDE.md' \"\$BK/index.md\""
check "--backup-dir：回報印出備份位置" "grep -q \"\$BK/AGENTS.md\" \"\$WORK/bkp1.out\""
printf 'v2\n' > "$P/AGENTS.md"
bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bkp2.out" 2>&1
check "--backup-dir 重跑：既有備份不被覆寫（仍是 v1）" "grep -qx 'v1' \"\$BK/AGENTS.md\""
check "--backup-dir 重跑：第二份備份是 <dir>/AGENTS.md.1（v2）" "grep -qx 'v2' \"\$BK/AGENTS.md.1\""
P="$WORK/bkdry"; BK="$WORK/backups/bkdry"; mkdir -p "$P"; printf 'v1\n' > "$P/AGENTS.md"
bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$BK" --dry-run > "$WORK/bkdry.out" 2>&1; RC=$?
check "--backup-dir 加 --dry-run：結束碼 0、不建備份目錄、專案只剩原檔" "[ $RC -eq 0 ] && [ ! -e \"\$BK\" ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
check "--backup-dir 加 --dry-run：回報印出會備份到哪" "grep -q \"\$BK/AGENTS.md\" \"\$WORK/bkdry.out\""
P="$WORK/bkin"; mkdir -p "$P"; printf 'v1\n' > "$P/AGENTS.md"
bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$P/backups" > "$WORK/bkin.out" 2>&1; RC=$?
check "--backup-dir 在專案內：結束碼 3，不寫任何東西" "[ $RC -eq 3 ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$P" > "$WORK/bkin2.out" 2>&1; RC=$?
check "--backup-dir 就是專案目錄：結束碼 3" "[ $RC -eq 3 ]"
P="$WORK/bkfile"; mkdir -p "$P"; printf 'x\n' > "$WORK/bk-is-file"
bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$WORK/bk-is-file/sub" > "$WORK/bkfile.out" 2>&1; RC=$?
check "--backup-dir 經過一般檔：結束碼 3，不寫任何東西" "[ $RC -eq 3 ] && [ -z \"\$(ls -A \"\$P\")\" ]"
P="$WORK/bklink"; mkdir -p "$P" "$WORK/bk-real"
if make_dir_link "$WORK/bk-link" "$WORK/bk-real"; then
  bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$WORK/bk-link/run" > "$WORK/bklink.out" 2>&1; RC=$?
  check "--backup-dir 經過 symlink 目錄：結束碼 3，不寫任何東西" "[ $RC -eq 3 ] && [ -z \"\$(ls -A \"\$P\")\" ] && [ -z \"\$(ls -A \"\$WORK/bk-real\")\" ]"
else
  echo "  skip  --backup-dir 經過 symlink 目錄（這個環境建不出 symlink 或 junction）"
fi
# 路徑含 ..：不存在的那一層之後不會被正規化，/不存在/../<專案>/bk 實際就是專案內
P="$WORK/bkdots"; mkdir -p "$P"; printf 'v1\n' > "$P/AGENTS.md"
bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$WORK/no-such-dir/../bkdots/bk" > "$WORK/bkdots.out" 2>&1; RC=$?
check "--backup-dir 含 ..（繞回專案內）：結束碼 3，專案原樣" "[ $RC -eq 3 ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
bash "$INSTALL" --project "$P" --no-hooks --backup-dir "../bkdots-out/./x" > "$WORK/bkdots2.out" 2>&1; RC=$?
check "--backup-dir 含 . 或 ..（相對路徑）：結束碼 3" "[ $RC -eq 3 ]"
# Windows 寫法與大小寫（只在有 cygpath 時測；大小寫案例只在檔案系統不分大小寫時測）
if command -v cygpath >/dev/null 2>&1; then
  P="$WORK/bkwin"; BK="$WORK/backups/bkwin"; mkdir -p "$P"; printf 'v1\n' > "$P/AGENTS.md"
  bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$(cygpath -w "$BK")" > "$WORK/bkwin.out" 2>&1; RC=$?
  check "--backup-dir 給 Windows 路徑（D:\\…）：照 POSIX 路徑處理，備份在目錄裡" "[ $RC -eq 0 ] && grep -qx 'v1' \"\$BK/AGENTS.md\""
  P="$WORK/bkwin-in"; mkdir -p "$P"; printf 'v1\n' > "$P/AGENTS.md"
  bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$(cygpath -w "$P")\\backups" > "$WORK/bkwin2.out" 2>&1; RC=$?
  check "--backup-dir 給專案內的 Windows 路徑：結束碼 3，專案原樣" "[ $RC -eq 3 ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
fi
P="$WORK/bkcase"; mkdir -p "$P"; printf 'v1\n' > "$P/AGENTS.md"
if [ -d "$WORK/BKCASE" ]; then
  bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$WORK/BKCASE/backups" > "$WORK/bkcase.out" 2>&1; RC=$?
  check "--backup-dir 只差大小寫仍在專案內：結束碼 3，專案原樣" "[ $RC -eq 3 ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
else
  echo "  skip  --backup-dir 大小寫（這個檔案系統分大小寫）"
fi
# 已存在的備份目錄裡，index.md 與子目錄不得是連結或型別不對
P="$WORK/bkidx"; BK="$WORK/backups/bkidx"; mkdir -p "$P" "$BK"; printf 'v1\n' > "$P/AGENTS.md"
if make_file_link "$BK/index.md" "$EXT/new-target.txt"; then
  bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bkidx.out" 2>&1; RC=$?
  check "備份目錄的 index.md 是斷掉的 symlink：結束碼 3，連結另一端沒被建出來，專案原樣" "[ $RC -eq 3 ] && [ ! -e \"\$EXT/new-target.txt\" ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
  rm -f "$BK/index.md"
  make_file_link "$BK/index.md" "$EXT/target.txt"
  bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bkidx2.out" 2>&1; RC=$?
  check "備份目錄的 index.md 指向既有檔：結束碼 3，該檔原樣" "[ $RC -eq 3 ] && [ \"\$(cat \"\$EXT/target.txt\")\" = unrelated ]"
else
  echo "  skip  備份目錄的 index.md symlink（這個環境建不出檔案 symlink）"
fi
P="$WORK/bksub"; BK="$WORK/backups/bksub"; mkdir -p "$P" "$BK"; printf 'v1\n' > "$P/AGENTS.md"; printf 'x\n' > "$BK/.claude"
bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bksub.out" 2>&1; RC=$?
check "備份目錄裡的 .claude 是一般檔：結束碼 3，專案原樣（不是寫到一半才失敗）" "[ $RC -eq 3 ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
rm -f "$BK/.claude"; OUT="$WORK/out-bksub"; mkdir -p "$OUT"
if make_dir_link "$BK/git-hooks" "$OUT"; then
  bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bksub2.out" 2>&1; RC=$?
  check "備份目錄裡的 git-hooks 是 symlink 目錄：結束碼 3，連結另一端沒被寫、專案原樣" "[ $RC -eq 3 ] && [ -z \"\$(ls -A \"\$OUT\")\" ] && [ \"\$(ls -A \"\$P\")\" = AGENTS.md ]"
else
  echo "  skip  備份目錄的子目錄 symlink（這個環境建不出 symlink 或 junction）"
fi
if command -v python3 >/dev/null 2>&1; then
  P="$WORK/bkhooks"; BK="$WORK/backups/bkhooks"; mkdir -p "$P/.claude" "$P/.codex"; git -C "$P" init -q
  printf '{"permissions": {"allow": ["Bash(ls)"]}}\n' > "$P/.claude/settings.json"
  printf '{"note": "my-codex-config"}\n' > "$P/.codex/hooks.json"
  bash "$INSTALL" --project "$P" --with-hooks --backup-dir "$BK" > "$WORK/bkhooks.out" 2>&1; RC=$?
  check "--with-hooks 加 --backup-dir：結束碼 0、專案內沒有 .bak" "[ $RC -eq 0 ] && no_bak_in \"\$P\""
  check "--with-hooks 加 --backup-dir：舊 settings.json 備份在 <dir>/.claude/settings.json" "grep -q 'Bash(ls)' \"\$BK/.claude/settings.json\" && ! grep -q collab_hook \"\$BK/.claude/settings.json\""
  check "--with-hooks 加 --backup-dir：舊 .codex/hooks.json 備份在 <dir>/.codex/hooks.json" "grep -q 'my-codex-config' \"\$BK/.codex/hooks.json\" && ! grep -q collab_hook \"\$BK/.codex/hooks.json\""
  check "--with-hooks 加 --backup-dir：index.md 列出 settings.json 與 hooks.json" "grep -q '.claude/settings.json' \"\$BK/index.md\" && grep -q '.codex/hooks.json' \"\$BK/index.md\""
  check "--with-hooks：清單列 tools/hooks 的三個腳本，不列設定檔" "[ \"\$(grep -c '  tools/hooks/' \"\$P/.collab-kit-manifest\")\" = 3 ] && ! grep -q 'settings.json' \"\$P/.collab-kit-manifest\""
  printf '# local edit\n' >> "$P/.git/hooks/pre-commit"
  bash "$INSTALL" --project "$P" --with-hooks --backup-dir "$BK" > "$WORK/bkhooks2.out" 2>&1; RC=$?
  check "--with-hooks 重裝（pre-commit 被改過）：結束碼 0，舊 pre-commit 備份在 <dir>/git-hooks/pre-commit、index.md 有記、專案與 .git/hooks 內沒有 .bak" "[ $RC -eq 0 ] && grep -q 'local edit' \"\$BK/git-hooks/pre-commit\" && grep -q 'git-hooks/pre-commit' \"\$BK/index.md\" && no_bak_in \"\$P\" && no_bak_in \"\$P/.git/hooks\""
  bash "$INSTALL" --project "$P" --no-hooks --backup-dir "$BK" > "$WORK/bkhooks3.out" 2>&1; RC=$?
  check "加 --no-hooks 重裝：結束碼 0，清單仍保留三個 hook 腳本的條目" "[ $RC -eq 0 ] && [ \"\$(grep -c '  tools/hooks/' \"\$P/.collab-kit-manifest\")\" = 3 ]"
else
  echo "  skip  --with-hooks 加 --backup-dir（沒有 python3）"
fi

echo "== .collab-kit-manifest：記下 kit 擁有的檔，回報孤兒，不刪 =="
P="$WORK/man"; mkdir -p "$P"; git -C "$P" init -q
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/man1.out" 2>&1
M="$P/.collab-kit-manifest"
md5_of() { tr -d '\r' < "$1" | md5sum | cut -c1-32; }
check "清單存在" "[ -f \"\$M\" ]"
check "清單列 AGENTS.md 與其雜湊" "grep -qx \"\$(md5_of \"\$P/AGENTS.md\")  AGENTS.md\" \"\$M\""
for src in "$ASSETS"/procedures/*.md; do
  n="docs/procedures/$(basename "$src")"
  check "清單列 $n" "grep -qx \"\$(md5_of \"\$P/$n\")  $n\" \"\$M\""
done
check "清單列 .collab-kit-version" "grep -q '  \\.collab-kit-version\$' \"\$M\""
check "清單不列專案擁有的檔（STATE.md、QUESTIONS.md、CLAUDE.md、docs/project-rules.md）" "! grep -qE '  (STATE\\.md|QUESTIONS\\.md|CLAUDE\\.md|docs/project-rules\\.md)\$' \"\$M\""
check "清單不列自己" "! grep -q 'collab-kit-manifest' \"\$M\""
EXPECT_VER="$(cat "$RULES_SRC" "$ASSETS"/procedures/*.md "$ASSETS"/hooks/* | tr -d '\r' | md5sum | cut -c1-12)"
check "版本戳不含清單（仍只算規則、程序、hook 資產）" "grep -qx \"\$EXPECT_VER\" \"\$P/.collab-kit-version\""
printf 'old\n' > "$P/docs/procedures/retired-same.md"
printf 'edited\n' > "$P/docs/procedures/retired-edited.md"
{ cat "$M"; printf '%s  docs/procedures/retired-same.md\n' "$(md5_of "$P/docs/procedures/retired-same.md")"
  printf '%s  docs/procedures/retired-edited.md\n' "$(printf 'old\n' | md5sum | cut -c1-32)"
  printf '%s  docs/procedures/retired-gone.md\n' "$(printf 'x\n' | md5sum | cut -c1-32)"
  printf '%s  tools/hooks/collab_hook.py\n' "$(printf 'x\n' | md5sum | cut -c1-32)"; } > "$WORK/man.edit"
cp "$WORK/man.edit" "$M"
bash "$INSTALL" --project "$P" --no-hooks --dry-run > "$WORK/man-dry.out" 2>&1
check "--dry-run 也回報孤兒，且不改清單" "grep -q 'retired-same.md' \"\$WORK/man-dry.out\" && cmp -s \"\$M\" \"\$WORK/man.edit\""
bash "$INSTALL" --project "$P" --no-hooks > "$WORK/man2.out" 2>&1
check "舊清單有、kit 已不出貨、內容未改：回報孤兒（未改）" "grep -E '孤兒' \"\$WORK/man2.out\" | grep -q 'retired-same.md.*未改'"
check "舊清單有、kit 已不出貨、內容已改：回報孤兒（已改）" "grep -E '孤兒' \"\$WORK/man2.out\" | grep -q 'retired-edited.md.*已改'"
check "孤兒檔不被刪除" "[ -f \"\$P/docs/procedures/retired-same.md\" ] && [ -f \"\$P/docs/procedures/retired-edited.md\" ]"
check "舊清單有但檔案已不在：不回報" "! grep -q 'retired-gone.md' \"\$WORK/man2.out\""
check "沒裝 hook 時，清單裡的 hook 檔不算孤兒" "! grep -E '孤兒' \"\$WORK/man2.out\" | grep -q 'collab_hook.py'"
check "新清單不再列孤兒檔" "! grep -q 'retired-' \"\$M\""
P="$WORK/mandry"; mkdir -p "$P"
bash "$INSTALL" --project "$P" --no-hooks --dry-run > "$WORK/mandry.out" 2>&1
check "--dry-run 不寫清單" "[ ! -e \"\$P/.collab-kit-manifest\" ]"
P="$WORK/manlink"; mkdir -p "$P"; git -C "$P" init -q
if make_file_link "$P/.collab-kit-manifest" "$EXT/target.txt"; then
  bash "$INSTALL" --project "$P" --no-hooks > "$WORK/manlink.out" 2>&1; RC=$?
  check ".collab-kit-manifest 是指向既有檔的 symlink 時結束碼 3，目標檔原樣" "[ $RC -eq 3 ] && [ \"\$(cat \"\$EXT/target.txt\")\" = unrelated ]"
else
  echo "  skip  .collab-kit-manifest symlink（這個環境建不出檔案 symlink）"
fi

echo "== --dry-run 對既有專案不寫任何東西 =="
P="$WORK/dryold"; mkdir -p "$P/docs/procedures"; git -C "$P" init -q
printf '舊規則\n' > "$P/AGENTS.md"; printf '規則在內文\n@docs/x.md\n' > "$P/CLAUDE.md"
printf '被改過\n' > "$P/docs/procedures/questions.md"; printf '000000000000\n' > "$P/.collab-kit-version"
before="$(cd "$P" && find . -path ./.git -prune -o -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum)"
bash "$INSTALL" --project "$P" --no-hooks --dry-run > "$WORK/dryold.out" 2>&1
after="$(cd "$P" && find . -path ./.git -prune -o -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum)"
check "既有專案 --dry-run 前後檔案雜湊相同" "[ \"\$before\" = \"\$after\" ]"

echo "== --dry-run =="
P="$WORK/dry"; mkdir -p "$P"
bash "$INSTALL" --project "$P" --no-hooks --dry-run > "$WORK/dry.out" 2>&1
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
    skills/collab-kit-init/assets/hooks/*|skills/collab-kit-init/scripts/merge_hooks.py|skills/collab-kit-init/scripts/install.sh|skills/collab-kit-init/SKILL.md|README.md)
      pat='chatgpt|sonnet' ;;
    *) pat='chatgpt|codex|sonnet' ;;
  esac
  if grep -qiE "$pat" "$KIT/$f" 2>/dev/null; then ext="$ext$f "; fi
done <<< "$REPO_FILES"
check "整個 repo 不提 chatgpt／sonnet；codex 只允許出現在 hook 相關檔（命中請見括號）（命中:${ext:- 無}）" "[ -z \"\$ext\" ]"
priv="$(grep -il 'HANDOFF' "$KIT/README.md" 2>/dev/null)"
check "README 不提已刪的 HANDOFF" "[ -z \"\$priv\" ]"
plat="$(grep -rilE 'AskUserQuestion|subagent' "$ASSETS" "$KIT/skills/collab-kit-init/SKILL.md" 2>/dev/null | tr '\n' ' ')"
check "assets 與 SKILL.md 不含單一平台專有詞（命中:${plat:- 無}）" "[ -z \"\$plat\" ]"
check "規則檔第一行就是先讀 STATE.md" "[ \"\$(head -n 1 \"\$RULES_SRC\")\" = '開工第一件事：先讀 \`STATE.md\`。' ]"
check "規則檔開工先讀 STATE.md" "grep -q '開工先讀 \`STATE.md\`' \"\$RULES_SRC\""
auto="$(grep -rlE '每次開工自動載入|只自動載入|已自動載入，照它做' "$ASSETS" "$KIT/README.md" 2>/dev/null | tr '\n' ' ')"
check "沒有文件假設 STATE.md 一定自動載入（命中:${auto:- 無}）" "[ -z \"\$auto\" ]"
check "冷審查有不依賴外部工具的備援（未經獨立審查）" "grep -q '未經獨立審查' \"\$ASSETS/cold-review.md\""
check "規則檔不含 push main 永遠／一律放行" "! grep -qE 'push \`?main\`? *(永遠|一律)放行' \"\$RULES_SRC\""
check "規則檔規定授權只來自 user 明示" "grep -q '授權只來自 user 明示' \"\$RULES_SRC\""
check "SKILL.md 規定授權類內容不從 .bak 搬" "grep -q '授權類內容.*一律不搬' \"\$KIT/skills/collab-kit-init/SKILL.md\""
check "force push 只有一種說法（不再寫「不得 force push」）" "! grep -rq '不得 force push' \"\$ASSETS\""
check "規則檔禁止未經 user 要求開新 session" "grep -q '開新 session，或傳訊給其他現存 session' \"\$RULES_SRC\""
check "冷審查不再以新 session 當審查者" "! grep -q '或新 session' \"\$ASSETS/cold-review.md\""
check "SKILL.md 步驟 4 含 git diff docs/procedures/ 找回步驟" "grep -q 'git diff docs/procedures/' \"\$KIT/skills/collab-kit-init/SKILL.md\""
check "close-round.md 不引用不存在的〈待 user 執行〉" "! grep -rq '待 user 執行' \"\$ASSETS\""
check "QUESTIONS.md 範本有沒有問答工具時的退路" "grep -q '沒有這類工具' \"\$ASSETS/QUESTIONS.md\""
check "delegation.md 觸發條件含另一個 agent 工具" "grep -q '^觸發：.*另一個 agent 工具' \"\$ASSETS/procedures/delegation.md\""
check "close-round.md 的審查定義照 cold-review.md，不另立標準" "grep -q '照 \`docs/cold-review.md\`' \"\$ASSETS/procedures/close-round.md\" && ! grep -q '不帶先前上下文的審查者審查' \"\$ASSETS/procedures/close-round.md\""
check "README 與 SKILL.md 不再說 CLAUDE.md『其餘內容不動』" "! grep -q '其餘內容不動' \"\$KIT/README.md\" \"\$KIT/skills/collab-kit-init/SKILL.md\""
check "規則檔〈必須先問〉涵蓋密鑰與環境變數、對外發送、刪除雲端資源" "grep -q '密鑰與環境變數' \"\$RULES_SRC\" && grep -q '對外發送' \"\$RULES_SRC\" && grep -q '刪除或停用雲端資源' \"\$RULES_SRC\""
check "規則檔回報第 5 項不把 project-rules.md 當開新 session 的授權" "! grep -q '明列授權後' \"\$RULES_SRC\""
check "冷審查有次數上限（最多送審 3 次）與收尾回報" "grep -q '最多送審 3 次' \"\$ASSETS/cold-review.md\" && grep -q '意見的全文' \"\$ASSETS/cold-review.md\""
check "冷審查收斂後不等待追加審查" "grep -q '沒有剩餘阻擋意見時.*不等待 user 決定是否追加審查' \"\$ASSETS/cold-review.md\""
check "未解決的阻擋意見禁止 push" "grep -Fq '仍有未處理的阻擋意見時，不得 push' \"\$ASSETS/cold-review.md\""
check "仍能自主修復及重審時不提前詢問" "grep -Fq '尚未達次數上限且能自主修復、重審時，繼續依〈流程〉處理，不提前詢問 user' \"\$ASSETS/cold-review.md\""
check "仍有阻擋意見且無法繼續自主處理時停止 push 並詢問" "grep -Fq '仍有未處理的阻擋意見，且已達次數上限、主 session 自查後仍無法解決，或因授權、環境及其他限制無法繼續自主處理時，停止 push，詢問 user' \"\$ASSETS/cold-review.md\""
check "任務收尾自動觸發 close-round" "grep -q '本輪修改過檔案，進入任務收尾' \"\$RULES_SRC\" && grep -q '^觸發：本輪修改過檔案，進入任務收尾' \"\$ASSETS/procedures/close-round.md\""
check "驗證通過的 commit 不等待 push 授權或冷審查" "grep -q '驗證條件後立即 commit，不等待冷審查、push 授權' \"\$ASSETS/procedures/close-round.md\""
check "不 commit 與不 push 的要求獨立判斷" "grep -Fq '完成改動後先驗證。user 明確要求不 commit 時不 commit；否則符合驗證條件就 commit。push 獨立依下方冷審查與推送條件判斷；user 明確要求不 push 時不 push。只要求不 push 不影響符合條件的本地 commit；push 受阻也不影響符合條件的本地 commit。' \"\$ASSETS/procedures/close-round.md\""
check "冷審查修復後仍遵循 commit 例外條件" "grep -Fq '再依〈commit〉及本程序開頭的條件決定是否 commit' \"\$ASSETS/procedures/close-round.md\""
check "冷審查涵蓋已提交及尚未提交的全部改動" "grep -q '涵蓋本輪已提交及尚未提交的全部程式碼改動' \"\$ASSETS/procedures/close-round.md\""
check "push 保留受保護分支、force push 與 remote 的限制" "grep -q '沒有就先問 user。force push 屬〈必須先問 user〉，未經同意不執行' \"\$ASSETS/procedures/close-round.md\" && grep -q '不得自行設 remote' \"\$ASSETS/procedures/close-round.md\" && grep -q '不自行新增、替換或猜測推送目的地' \"\$ASSETS/procedures/close-round.md\""
check "push 前驗證最終原始碼且沒有未處理阻擋意見" "grep -q '必要驗證已通過，證據對應最終提交的原始碼狀態' \"\$ASSETS/procedures/close-round.md\" && grep -q '沒有尚未處理的阻擋意見' \"\$ASSETS/procedures/close-round.md\""
check "即將推送的程式 commit 都有冷審查證據，未審 commit 納入本次" "grep -Fq '即將推送的所有程式碼 commit 均須有對應冷審查證據；先前未審查的 commit 納入本次審查' \"\$ASSETS/procedures/close-round.md\""
check "升級提示保留專案冷審查規則及授權" "grep -q '保留專案自行設定的審查工具、額度與授權，不整份覆寫' \"\$KIT/skills/collab-kit-init/SKILL.md\""
check "規則檔回報委由冷審查收尾規則定義" "grep -q '有跑冷審查時，照 \`docs/cold-review.md\`〈收尾〉' \"\$RULES_SRC\""
check "STATE.md 停損訊號含資料遺失／誤推送／誤對外發送" "grep -q '資料遺失、誤推送或誤對外發送' \"\$ASSETS/STATE.md\""
check "規則檔規定改規格寫 docs/spec.proposed.md，由 user 自己套用" "grep -q 'docs/spec.proposed.md' \"\$RULES_SRC\" && grep -q '由 user 自己套用' \"\$RULES_SRC\""
check "規則檔與程序檔語言規則一致（不寫死中文自然語言）" "! grep -rq '中文自然語言' \"\$ASSETS\""

echo "== --with-design（選用的介面設計文件）=="
D="$WORK/design"; mkdir -p "$D"; git -C "$D" init -q
check "預設安裝不建 DESIGN.md 與 docs/uiux-*.md" "[ ! -e \"\$P/DESIGN.md\" ] && [ ! -e \"\$P/docs/uiux-exploration.md\" ] && [ ! -e \"\$P/docs/uiux-resources.md\" ]"
bash "$INSTALL" --project "$D" --no-hooks --with-design --dry-run > "$WORK/design-dry.out" 2>&1; RC=$?
check "--with-design --dry-run 結束碼 0，列出三個待建立，沒寫任何檔" "[ $RC -eq 0 ] && grep -q '待建立.*DESIGN.md' \"\$WORK/design-dry.out\" && grep -q '待建立.*docs/uiux-exploration.md' \"\$WORK/design-dry.out\" && grep -q '待建立.*docs/uiux-resources.md' \"\$WORK/design-dry.out\" && [ ! -e \"\$D/DESIGN.md\" ]"
bash "$INSTALL" --project "$D" --no-hooks --with-design > "$WORK/design.out" 2>&1; RC=$?
check "--with-design 結束碼 0，三個檔與 assets/design 內容相同" "[ $RC -eq 0 ] && same \"\$ASSETS/design/DESIGN.md\" \"\$D/DESIGN.md\" && same \"\$ASSETS/design/uiux-exploration.md\" \"\$D/docs/uiux-exploration.md\" && same \"\$ASSETS/design/uiux-resources.md\" \"\$D/docs/uiux-resources.md\""
echo "專案自己改過" >> "$D/DESIGN.md"; BEFORE="$(md5sum < "$D/DESIGN.md")"
bash "$INSTALL" --project "$D" --no-hooks --with-design > "$WORK/design2.out" 2>&1; RC=$?
check "重跑不覆蓋專案已改的 DESIGN.md，回報已存在" "[ $RC -eq 0 ] && [ \"\$(md5sum < \"\$D/DESIGN.md\")\" = \"\$BEFORE\" ] && grep -q '已存在.*DESIGN.md' \"\$WORK/design2.out\""
check "三個檔不進 .collab-kit-manifest（專案擁有）" "! grep -q 'DESIGN.md\|uiux-' \"\$D/.collab-kit-manifest\""
check "模板不帶特定專案的內容" "! grep -rq '高中課程\|audit-course-browser' \"\$ASSETS/design\""
KC="$WORK/kit-copy"; mkdir -p "$KC"; cp -r "$KIT/skills" "$KC/skills"; rm "$KC/skills/collab-kit-init/assets/design/uiux-resources.md"
D2="$WORK/design-missing"; mkdir -p "$D2"; git -C "$D2" init -q
bash "$KC/skills/collab-kit-init/scripts/install.sh" --project "$D2" --no-hooks --with-design > "$WORK/design-missing.out" 2>&1; RC=$?
check "--with-design 的來源缺檔：預檢中止（結束碼 3），不寫任何東西" "[ $RC -eq 3 ] && grep -q 'uiux-resources.md' \"\$WORK/design-missing.out\" && [ -z \"\$(ls -A \"\$D2\" | grep -v '^.git\$')\" ]"
check "--help 說明 --with-design" "bash \"\$INSTALL\" --help | grep -q -- '--with-design'"

echo "== hook、pre-commit 與 --with-hooks（tests/test_hooks.py）=="
python3 "$KIT/tests/test_hooks.py" > "$WORK/hooks.out" 2>&1; RC=$?
if [ $RC -ne 0 ]; then tail -n 30 "$WORK/hooks.out"; fi
check "tests/test_hooks.py 全過（$(grep -E '^Ran ' "$WORK/hooks.out" | tail -1)）" "[ $RC -eq 0 ]"
echo
echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
