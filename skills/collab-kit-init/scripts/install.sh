#!/usr/bin/env bash
# collab-kit-init 的安裝腳本：把 assets/ 的規則與模板寫進專案。
# kit 擁有、每次整份覆寫：規則檔（內容不同時舊檔留成 .bak，或備份到 --backup-dir）、docs/procedures/、.collab-kit-version、.collab-kit-manifest。
# 專案擁有、缺才建、已存在不覆蓋：其餘檔案。
# 偵測驗證指令、搬移舊內容不在這裡做，由 agent 執行（見 SKILL.md）。
set -euo pipefail

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ASSETS="$SKILL_DIR/assets"
RULES_SRC="$ASSETS/agents-rules.md"
MERGE_HOOKS="$SKILL_DIR/scripts/merge_hooks.py"
PLAN_PY="$SKILL_DIR/scripts/plan.py"

PROJECT="$PWD"
DRY=0
# 安裝選項：空字串＝本次沒指定，依序沿用 .collab-kit-manifest 記的上次選項、再退回預設（hook 裝、design 不裝、不放行 push main）
WITH_HOOKS=""
WITH_DESIGN=""
WITH_QUOTA=""
ALLOW_PUSH_MAIN=""
LAYOUT=""
REMOVE_HOOKS=0
PLAN_FILE=""
BACKUP_DIR=""

usage() {
  cat <<'USAGE'
用法: install.sh [--project DIR] [--dry-run] [--backup-dir DIR] [--no-hooks | --with-hooks | --remove-hooks]
                  [--allow-push-main | --no-allow-push-main] [--with-design | --no-design] [--with-quota-notice | --no-quota-notice] [--layout root|docs] [--plan FILE]

  安裝選項（hook、design、quota-notice、allow-push-main、layout）記在 .collab-kit-manifest；重裝時沒指定的選項沿用上次，第一次安裝用預設。
  報告開頭會列出每個選項的值與來源（本次指定／沿用上次／預設）。

  --project DIR   專案根目錄（預設：目前工作目錄）
  --dry-run       只印出會做什麼，不寫檔
  --backup-dir DIR  所有舊檔備份改寫到 DIR/<專案相對路徑>（不在專案內留 .bak；名稱已佔用就用 .1、.2），
                  並在 DIR/index.md 記一行。DIR 不可在專案內、不可含 . 或 .. 路徑段、不可經過 symlink 或一般檔
                  （已存在的 DIR 裡，.claude、.codex、git-hooks、index.md 也不可是 symlink）。--dry-run 時不建 DIR
  預設會安裝 agent hook 與 git pre-commit（--project 必須是 git 專案的頂層目錄、要有 python3）：
                    tools/hooks/、.claude/settings.json 與 .codex/hooks.json 的 hooks 區塊（冪等合併，舊檔留 .bak）、
                    git 的 pre-commit（已有別人的 hook 就不覆蓋）。裝了哪些 hook 會列在報告〈安裝的 hook〉
  --no-hooks      不裝 hook 與 pre-commit（非 git 專案、或 user 不要 hook 時用）。已裝的 hook 不移除，報告會列出
  --remove-hooks  移除先前裝的 hook：兩份設定裡命令含 tools/hooks/collab_hook.py 的項目、安裝清單列過的 tools/hooks/ kit 腳本
                  （專案改過的先備份；不在清單的同名檔不是 kit 裝的，不刪）、kit 裝的 git pre-commit（內容和 kit 版不同時先備份）。之後的重裝沿用「不裝」。
                  只在 user 明說要移除 hook 時用；不能和 --with-hooks、--allow-push-main 併用
  --with-hooks    裝 hook（第一次安裝的預設；上次用 --no-hooks 時要裝就加這個）
  --allow-push-main  專案已明寫放行 push main / master 時，hook 不擋 push main / master（force push 與密鑰檔仍擋）；
                    不能和 --no-hooks 併用
  --no-allow-push-main  取消上次的 --allow-push-main
  --with-design   第一次安裝的預設：建 DESIGN.md（介面設計規範）、docs/uiux-exploration.md（上限探索流程）、
                  docs/uiux-resources.md（外部資源索引）。專案擁有：缺才建、已存在不覆蓋
  --no-design     不建這三個檔，也用來取消上次的 design 選項（已建的檔不動）
  --with-quota-notice  第一次安裝的預設：裝 Claude Code 的額度提醒 mod 到 .claude/skills/quota-notice/（kit 擁有，每次覆寫）。
                  5 小時額度用到 50／75／90／97%、每週用到 99% 時把做法交給模型，75% 起擋下新子代理。Codex 不適用
  --no-quota-notice  不裝，也用來取消上次的選項（已裝的檔不動；要停用就刪掉該資料夾）
  --layout root|docs  專案文件（STATE.md、DECISIONS.md、QUESTIONS.md、ROADMAP.md、ROADMAP/、DESIGN.md）放在根目錄或 docs/。
                  沒指定時：清單記過就沿用；專案根目錄已有這些檔或已裝過 kit 就用 root；全新專案用 docs。
                  裝過之後不能切換（腳本不搬既有檔）
  --plan FILE     照 plan.py 產生的計畫安裝：先重算，kit 的 commit 或安裝腳本、本次安裝選項、任一檔的內容
                  和產生計畫時不同就中止（結束碼 3）；
                  計畫判為 keep-local（只有專案改過）與 conflict（兩邊都改）的 kit 檔不覆寫，留給 user 決定

規則檔：一律寫進 AGENTS.md（內容不同時舊檔留成 AGENTS.md.bak；.bak 已存在就依序用 .bak.1、.bak.2，不覆蓋）。
預檢：CLAUDE.md 或 AGENTS.md 是 symlink、兩者是同一個檔、任何要寫的檔是目錄或斷掉的 symlink、
任何要寫的路徑經過 symlink 目錄（docs、tools/hooks、.claude 等，寫入會落到專案外）、
docs/procedures/ 的檔案、.collab-kit-version 或 .collab-kit-manifest 是 symlink（整份覆寫會改到連結的另一端）時，中止（結束碼 3），不寫任何東西（含 --dry-run）。
CLAUDE.md：不存在就新建成 `@AGENTS.md` 與 `@STATE.md` 兩行；已有 `@` 匯入就保留原內容，只補缺的那幾行；
沒有任何 `@` 匯入（規則直接寫在裡面）就換成兩行匯入，舊檔留成 CLAUDE.md.bak。
docs/procedures/ 每次整份覆寫。
.collab-kit-manifest：列出 kit 擁有的檔與內容雜湊（md5，去 CR）。舊清單裡有、kit 已不再出貨的檔回報成「孤兒」
（分內容未改／已改），腳本不刪；清單本身不算進版本戳。
其餘檔案缺就建，已存在不覆蓋（layout=docs 時前兩行的檔放在 docs/ 底下，模板裡提到它們的反引號路徑也加上 docs/）：
  QUESTIONS.md / STATE.md / DECISIONS.md / ROADMAP.md / ROADMAP/later.md / ROADMAP/parked.md /
  docs/spec.md / docs/plans/README.md /
  docs/project-rules.md / docs/testing.md / docs/cold-review.md /
  tools/outline.py；docs/procedures/ 每次整份覆寫，並寫 .collab-kit-version
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
    --project) PROJECT="${2:?--project 需要路徑}"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --with-hooks) WITH_HOOKS=1; shift ;;
    --no-hooks) WITH_HOOKS=0; shift ;;
    --with-design) WITH_DESIGN=1; shift ;;
    --no-design) WITH_DESIGN=0; shift ;;
    --with-quota-notice) WITH_QUOTA=1; shift ;;
    --no-quota-notice) WITH_QUOTA=0; shift ;;
    --remove-hooks) REMOVE_HOOKS=1; shift ;;
    --layout)
      LAYOUT="${2:?--layout 需要 root 或 docs}"; shift 2
      case "$LAYOUT" in root|docs) ;; *) echo "--layout 只接受 root 或 docs" >&2; exit 2 ;; esac ;;
    --plan) PLAN_FILE="${2:?--plan 需要計畫檔路徑}"; shift 2 ;;
    --allow-push-main) ALLOW_PUSH_MAIN=1; shift ;;
    --no-allow-push-main) ALLOW_PUSH_MAIN=0; shift ;;
    --backup-dir) BACKUP_DIR="${2:?--backup-dir 需要路徑}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知參數: $1" >&2; usage >&2; exit 2 ;;
  esac
done

[ "$ALLOW_PUSH_MAIN" != 1 ] || [ "$WITH_HOOKS" != 0 ] || { echo "--allow-push-main 不能和 --no-hooks 一起用" >&2; exit 2; }
if [ "$REMOVE_HOOKS" -eq 1 ]; then
  [ "$WITH_HOOKS" != 1 ] && [ "$ALLOW_PUSH_MAIN" != 1 ] || { echo "--remove-hooks 不能和 --with-hooks、--allow-push-main 一起用" >&2; exit 2; }
  WITH_HOOKS=0
fi
[ -d "$PROJECT" ] || { echo "專案目錄不存在: $PROJECT" >&2; exit 2; }
[ -f "$RULES_SRC" ] || { echo "找不到規則全文: $RULES_SRC" >&2; exit 2; }
PROJECT="$(cd "$PROJECT" && pwd)"
# ---- 舊安裝清單：kit 上次寫入的檔與雜湊（覆寫前判斷本地有沒有改過）、上次的安裝選項 ----
MANIFEST="$PROJECT/.collab-kit-manifest"
OLD_MAN=""; OLD_OPTS=""
if [ -f "$MANIFEST" ]; then
  OLD_MAN="$(tr -d '\r' < "$MANIFEST" | grep -vE '^(#|[[:space:]]*$)' || true)"
  OLD_OPTS="$(tr -d '\r' < "$MANIFEST" | sed -n 's/^# option: //p' | head -n 1)"
fi
old_opt() { printf '%s\n' "$OLD_OPTS" | tr ' ' '\n' | sed -n "s/^$1=\([01]\)\$/\1/p" | head -n 1; }
pick_opt() {  # $1=本次值（空＝沒指定）$2=選項名 $3=預設；印出「值 來源」
  local prev
  if [ -n "$1" ]; then printf '%s 本次指定' "$1"; return; fi
  prev="$(old_opt "$2")"
  if [ -n "$prev" ]; then printf '%s 沿用上次' "$prev"; else printf '%s 預設' "$3"; fi
}
read -r WITH_HOOKS HOOKS_FROM <<< "$(pick_opt "$WITH_HOOKS" hooks 1)"
read -r WITH_DESIGN DESIGN_FROM <<< "$(pick_opt "$WITH_DESIGN" design 1)"
read -r WITH_QUOTA QUOTA_FROM <<< "$(pick_opt "$WITH_QUOTA" quota-notice 1)"
read -r ALLOW_PUSH_MAIN ALLOW_FROM <<< "$(pick_opt "$ALLOW_PUSH_MAIN" allow-push-main 0)"
# 文件位置：清單記過就沿用；沒記過時，根目錄已有專案文件或已裝過 kit 就是舊專案（root），否則是全新專案（docs）
OLD_LAYOUT="$(printf '%s\n' "$OLD_OPTS" | tr ' ' '\n' | sed -nE 's/^layout=(root|docs)$/\1/p' | head -n 1)"
ROOT_DOCS_FOUND=""
for f in STATE.md DECISIONS.md QUESTIONS.md ROADMAP.md; do
  if [ -e "$PROJECT/$f" ]; then ROOT_DOCS_FOUND="${ROOT_DOCS_FOUND:+$ROOT_DOCS_FOUND、}$f"; fi
done
if [ -n "$LAYOUT" ]; then LAYOUT_FROM="本次指定"
elif [ -n "$OLD_LAYOUT" ]; then LAYOUT="$OLD_LAYOUT"; LAYOUT_FROM="沿用上次"
elif [ -n "$ROOT_DOCS_FOUND" ] || [ -f "$MANIFEST" ]; then LAYOUT=root; LAYOUT_FROM="既有專案，沿用根目錄"
else LAYOUT=docs; LAYOUT_FROM="全新專案預設"; fi
DOC=""; [ "$LAYOUT" = docs ] && DOC="docs/"
if [ "$WITH_HOOKS" -eq 0 ] && [ "$ALLOW_PUSH_MAIN" -eq 1 ]; then
  ALLOW_PUSH_MAIN=0; ALLOW_FROM="不裝 hook 時不適用"  # 只會是沿用上次的值：本次同時指定兩者在上面已擋下
fi
# kit 擁有的 hook 腳本與各家設定檔：看 assets/hooks/ 有哪些檔，不在這裡列名字
HOOK_FILES=""
for hf in "$ASSETS"/hooks/*.py; do HOOK_FILES="$HOOK_FILES tools/hooks/$(basename "$hf")"; done
HOOK_SPECS="$(python3 "$MERGE_HOOKS" --list 2>/dev/null | tr -d '\r' || true)"
HOOK_CONFIGS=""; HOOK_DIRS="tools/hooks"
for spec in $HOOK_SPECS; do HOOK_CONFIGS="$HOOK_CONFIGS ${spec%%:*}"; HOOK_DIRS="$HOOK_DIRS $(dirname "${spec%%:*}")"; done
KIT_DOCS=""  # kit 擁有、每次整份覆寫的說明檔
for p in "$ASSETS"/procedures/*.md "$ASSETS"/agents/*.md; do KIT_DOCS="$KIT_DOCS docs/$(basename "$(dirname "$p")")/$(basename "$p")"; done
QUOTA_NAMES=".claude-plugin/plugin.json .gitignore hooks/hooks.json hooks/register.ts types/index.d.ts"
QUOTA_DIR=".claude/skills/quota-notice"
QUOTA_FILES=""
for n in $QUOTA_NAMES; do QUOTA_FILES="$QUOTA_FILES $QUOTA_DIR/$n"; done
# ---- 預檢：任何東西寫下去之前先確認沒有會讓寫入損壞或中途失敗的狀態 ----
PROBLEMS=""
problem() { PROBLEMS="${PROBLEMS}  $1
"; }
for f in CLAUDE.md AGENTS.md; do
  if [ -L "$PROJECT/$f" ]; then problem "$f 是 symlink（→ $(readlink "$PROJECT/$f")）：寫入會改到連結的另一端，使用者原檔可能遺失"; fi
done
if [ -e "$PROJECT/CLAUDE.md" ] && [ -e "$PROJECT/AGENTS.md" ] && [ "$PROJECT/CLAUDE.md" -ef "$PROJECT/AGENTS.md" ]; then
  problem "CLAUDE.md 與 AGENTS.md 是同一個檔（硬連結或指向同一檔）：寫其中一個會改到另一個"
fi
if [ -n "$OLD_LAYOUT" ] && [ "$OLD_LAYOUT" != "$LAYOUT" ]; then
  problem "--layout $LAYOUT 與上次安裝的 layout=$OLD_LAYOUT 不同：腳本不搬既有檔，裝過之後不能切換"
elif [ "$LAYOUT" = docs ] && [ -n "$ROOT_DOCS_FOUND" ]; then
  problem "--layout docs，但根目錄已有 $ROOT_DOCS_FOUND：腳本不搬既有檔，會變成兩份。舊專案請用 --layout root"
fi
for d in docs docs/plans docs/procedures docs/agents ${DOC}ROADMAP tools; do
  if { [ -e "$PROJECT/$d" ] && [ ! -d "$PROJECT/$d" ]; } || { [ -L "$PROJECT/$d" ] && [ ! -e "$PROJECT/$d" ]; }; then
    problem "$d 不是目錄（或是斷掉的 symlink）：無法在底下建檔"
  fi
done
PREFLIGHT_FILES="CLAUDE.md AGENTS.md ${DOC}QUESTIONS.md ${DOC}ROADMAP.md ${DOC}ROADMAP/later.md ${DOC}ROADMAP/parked.md ${DOC}DECISIONS.md ${DOC}STATE.md docs/spec.md docs/plans/README.md docs/project-rules.md docs/testing.md docs/cold-review.md tools/outline.py .collab-kit-version .collab-kit-manifest"
PREFLIGHT_FILES="$PREFLIGHT_FILES$KIT_DOCS"
if [ "$WITH_DESIGN" -eq 1 ]; then
  PREFLIGHT_FILES="$PREFLIGHT_FILES ${DOC}DESIGN.md docs/uiux-exploration.md docs/uiux-resources.md"
  for df in DESIGN.md uiux-exploration.md uiux-resources.md; do
    [ -f "$ASSETS/design/$df" ] || problem "--with-design 需要的來源不存在：$ASSETS/design/$df（kit 不完整，不寫任何東西）"
  done
fi
for f in $PREFLIGHT_FILES; do
  if [ -L "$PROJECT/$f" ] && [ ! -e "$PROJECT/$f" ]; then problem "$f 是斷掉的 symlink"
  elif [ -e "$PROJECT/$f" ] && [ ! -f "$PROJECT/$f" ]; then problem "$f 存在但不是一般檔案（可能是目錄）"; fi
done
# core.hooksPath 設在 user 的全域設定時，git 會指到所有專案共用的資料夾；這個專案的 hook 不能裝進那裡，放回專案自己的 hooks 目錄
hooks_path_is_shared() {
  case "$(git -C "$PROJECT" config --show-scope --get core.hooksPath)" in
    global*|system*) git -C "$PROJECT" rev-parse --git-common-dir >/dev/null 2>&1 ;;
    *) false ;;
  esac
}
repo_hooks_dir() {
  if hooks_path_is_shared; then printf '%s/hooks\n' "$(git -C "$PROJECT" rev-parse --git-common-dir)"
  else git -C "$PROJECT" rev-parse --git-path hooks; fi
}
# 路徑上任何一層父目錄是 symlink，檔案就會寫到連結的另一端（可能在專案外）。每個要寫的路徑都逐層檢查，同一層只報一次。
SYMLINK_DIRS_SEEN=" "
check_parent_chain() {  # $1=專案相對路徑
  local dir rest part cum=""
  dir="$(dirname "$1")"
  [ "$dir" != "." ] || return 0
  rest="$dir"
  while [ -n "$rest" ]; do
    part="${rest%%/*}"
    if [ "$rest" = "$part" ]; then rest=""; else rest="${rest#*/}"; fi
    cum="${cum:+$cum/}$part"
    if [ -L "$PROJECT/$cum" ]; then
      case "$SYMLINK_DIRS_SEEN" in
        *" $cum "*) ;;
        *) SYMLINK_DIRS_SEEN="$SYMLINK_DIRS_SEEN$cum "
           problem "$cum 是 symlink（→ $(readlink "$PROJECT/$cum")）：底下的檔案會寫到連結的另一端，可能在專案外" ;;
      esac
    fi
  done
}
for f in $PREFLIGHT_FILES; do check_parent_chain "$f"; done
# 整份覆寫的檔（程序檔、版本戳）若是指向既有檔的 symlink，覆寫會改到連結的另一端。斷掉的 symlink 上面已報過。
for f in $PREFLIGHT_FILES; do
  case "$f" in
    docs/procedures/*|docs/agents/*|.collab-kit-version|.collab-kit-manifest)
      if [ -L "$PROJECT/$f" ] && [ -e "$PROJECT/$f" ]; then
        problem "$f 是 symlink（→ $(readlink "$PROJECT/$f")）：整份覆寫會改到連結的另一端"
      fi ;;
  esac
done
# 備份目錄：不接受 . 與 .. 路徑段（不存在的那一層之後，字串串接不會被正規化，.. 能繞出專案內的檢查）；
# 逐層檢查已存在的部分（不可是 symlink 或一般檔），確認實體路徑不落在專案內（大小寫不分：Git Bash 的 pwd -P 保留輸入的大小寫）；
# 目錄已存在時，底下會用到的子目錄與 index.md 也逐一檢查。--dry-run 也檢查，但不建目錄。
lower() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }
if [ -n "$BACKUP_DIR" ]; then
  case "$BACKUP_DIR" in
    [A-Za-z]:|[A-Za-z]:[/\\]*)  # Windows 寫法（D:\x、D:/x）：先轉成 POSIX 路徑，否則會被當成相對路徑
      if command -v cygpath >/dev/null 2>&1; then BACKUP_DIR="$(cygpath -u "$BACKUP_DIR")"
      else problem "--backup-dir 是 Windows 路徑（$BACKUP_DIR），這個環境沒有 cygpath 可轉換：請改給 /d/... 形式或相對路徑"; BACKUP_DIR=""; fi ;;
  esac
fi
if [ -n "$BACKUP_DIR" ]; then
  case "$BACKUP_DIR" in /*) ;; *) BACKUP_DIR="$PWD/$BACKUP_DIR" ;; esac
  while [ "${BACKUP_DIR%/}" != "$BACKUP_DIR" ] && [ "$BACKUP_DIR" != / ]; do BACKUP_DIR="${BACKUP_DIR%/}"; done
  bk_last="/"; bk_rest=""; bk_cum=""; bk_bad=0
  case "$BACKUP_DIR/" in
    */../*|*/./*|*//*) problem "--backup-dir 含 . 或 .. 或空的路徑段（$BACKUP_DIR）：請給不含這些的路徑"; bk_bad=1 ;;
  esac
  if [ "$bk_bad" -eq 0 ]; then
    IFS=/ read -r -a bk_parts <<< "${BACKUP_DIR#/}"
    for part in "${bk_parts[@]}"; do
      [ -n "$part" ] || continue
      bk_cum="$bk_cum/$part"
      if [ -n "$bk_rest" ]; then bk_rest="$bk_rest/$part"; continue; fi
      if [ -L "$bk_cum" ]; then problem "--backup-dir 經過 symlink $bk_cum（→ $(readlink "$bk_cum")）：備份會寫到連結的另一端"; bk_bad=1; break
      elif [ -d "$bk_cum" ]; then bk_last="$bk_cum"
      elif [ -e "$bk_cum" ]; then problem "--backup-dir 經過 $bk_cum，但它不是目錄"; bk_bad=1; break
      else bk_rest="$part"; fi
    done
  fi
  if [ "$bk_bad" -eq 0 ]; then
    bk_phys="$(cd "$bk_last" && pwd -P)"; bk_phys="${bk_phys%/}${bk_rest:+/$bk_rest}"
    proj_phys="$(cd "$PROJECT" && pwd -P)"
    case "$(lower "$bk_phys")/" in "$(lower "$proj_phys")"/*) problem "--backup-dir 在專案內（$bk_phys）：備份要放在專案外" ;; esac
  fi
  # 目錄已存在時，底下會寫的位置也不能是連結或型別不對的東西（否則寫穿到專案外，或安裝寫到一半才失敗）
  if [ "$bk_bad" -eq 0 ] && [ -z "$bk_rest" ]; then
    for sub in $HOOK_DIRS git-hooks; do
      if [ -L "$BACKUP_DIR/$sub" ]; then problem "備份目錄裡的 $sub 是 symlink（→ $(readlink "$BACKUP_DIR/$sub")）：備份會寫到連結的另一端"
      elif [ -e "$BACKUP_DIR/$sub" ] && [ ! -d "$BACKUP_DIR/$sub" ]; then problem "備份目錄裡的 $sub 存在但不是目錄：無法在底下放備份"; fi
    done
    if [ -L "$BACKUP_DIR/index.md" ]; then problem "備份目錄裡的 index.md 是 symlink（→ $(readlink "$BACKUP_DIR/index.md")）：記錄會寫到連結的另一端"
    elif [ -e "$BACKUP_DIR/index.md" ] && [ ! -f "$BACKUP_DIR/index.md" ]; then problem "備份目錄裡的 index.md 存在但不是一般檔案"; fi
  fi
fi
if [ "$WITH_QUOTA" -eq 1 ]; then
  for f in $QUOTA_FILES; do
    if [ -L "$PROJECT/$f" ]; then problem "$f 是 symlink：腳本不寫入 mod 檔的連結"
    elif [ -e "$PROJECT/$f" ] && [ ! -f "$PROJECT/$f" ]; then problem "$f 存在但不是一般檔案"; fi
    check_parent_chain "$f"
  done
fi
if [ "$WITH_HOOKS" -eq 1 ]; then
  if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 7) else 1)' 2>/dev/null; then
    problem "安裝 hook 需要 python3（3.7 以上）：用來合併設定檔與執行 hook。不裝 hook 請加 --no-hooks"
  elif [ -z "$HOOK_SPECS" ]; then
    problem "讀不到各家工具的 hook 設定清單：$(python3 "$MERGE_HOOKS" --list 2>&1 | tail -n 1)"
  fi
  for d in $HOOK_DIRS; do
    if { [ -e "$PROJECT/$d" ] && [ ! -d "$PROJECT/$d" ]; } || { [ -L "$PROJECT/$d" ] && [ ! -e "$PROJECT/$d" ]; }; then
      problem "$d 不是目錄（或是斷掉的 symlink）：無法在底下建檔"
    fi
  done
  for f in $HOOK_FILES $HOOK_CONFIGS; do
    if [ -L "$PROJECT/$f" ]; then problem "$f 是 symlink：腳本不寫入設定檔或 hook 腳本的連結"
    elif [ -e "$PROJECT/$f" ] && [ ! -f "$PROJECT/$f" ]; then problem "$f 存在但不是一般檔案"; fi
    check_parent_chain "$f"
  done
  GIT_TOP="$(git -C "$PROJECT" rev-parse --show-toplevel 2>/dev/null || true)"
  if [ -z "$GIT_TOP" ]; then
    problem "安裝 hook 需要 git 專案：hook 與 pre-commit 都以 git 根目錄定位腳本（先 git init，或加 --no-hooks 不裝 hook）"
  elif [ "$(cd "$GIT_TOP" && pwd -P)" != "$(cd "$PROJECT" && pwd -P)" ]; then
    problem "--project 不是 git 專案的頂層目錄（頂層是 $GIT_TOP）：hook 以 git 根目錄找腳本，裝在子目錄會全部失效。請對頂層目錄安裝，或加 --no-hooks 不裝 hook"
  else
    GIT_HOOKS_DIR="$(repo_hooks_dir)"
    case "$GIT_HOOKS_DIR" in /*) ;; *) GIT_HOOKS_DIR="$PROJECT/$GIT_HOOKS_DIR" ;; esac
    if { [ -e "$GIT_HOOKS_DIR" ] && [ ! -d "$GIT_HOOKS_DIR" ]; } || { [ -L "$GIT_HOOKS_DIR" ] && [ ! -e "$GIT_HOOKS_DIR" ]; }; then
      problem "git hooks 目錄 $GIT_HOOKS_DIR 不是目錄（或是斷掉的 symlink）：無法安裝 pre-commit"
    fi
  fi
  if [ -z "$PROBLEMS" ]; then
    for spec in $HOOK_SPECS; do
      if ! out="$(python3 "$MERGE_HOOKS" --target "$PROJECT/${spec%%:*}" --agent "${spec##*:}" --check 2>&1)"; then
        problem "$out"
      fi
    done
  fi
fi
if [ "$REMOVE_HOOKS" -eq 1 ] || [ -n "$PLAN_FILE" ]; then
  if ! command -v python3 >/dev/null 2>&1; then problem "--remove-hooks 與 --plan 需要 python3"
  elif [ -z "$HOOK_SPECS" ]; then problem "讀不到各家工具的 hook 設定清單：$(python3 "$MERGE_HOOKS" --list 2>&1 | tail -n 1)"; fi
fi
if [ "$REMOVE_HOOKS" -eq 1 ] && [ -z "$PROBLEMS" ]; then
  for spec in $HOOK_SPECS; do
    if [ -L "$PROJECT/${spec%%:*}" ]; then problem "${spec%%:*} 是 symlink：腳本不寫入設定檔的連結"
    elif ! out="$(python3 "$MERGE_HOOKS" --target "$PROJECT/${spec%%:*}" --agent "${spec##*:}" --remove --check 2>&1)"; then problem "$out"; fi
  done
  for f in $HOOK_FILES $HOOK_CONFIGS; do
    if [ -L "$PROJECT/$f" ]; then problem "$f 是 symlink：腳本不刪也不寫連結"; fi
    check_parent_chain "$f"  # 這些目錄是 symlink 時，刪除與寫入會落到專案外
  done
fi
PLAN_LINES=""
if [ -n "$PLAN_FILE" ] && [ -z "$PROBLEMS" ]; then
  if ! PLAN_LINES="$(python3 "$PLAN_PY" --project "$PROJECT" --verify "$PLAN_FILE" \
      --options "hooks=$WITH_HOOKS design=$WITH_DESIGN allow-push-main=$ALLOW_PUSH_MAIN quota-notice=$WITH_QUOTA layout=$LAYOUT" 2>&1)"; then
    problem "--plan：$PLAN_LINES"; PLAN_LINES=""
  fi
  PLAN_LINES="$(printf '%s\n' "$PLAN_LINES" | tr -d '\r')"
fi
if [ -n "$PROBLEMS" ]; then
  echo "預檢失敗，腳本不寫入任何東西（含 --dry-run）。請先處理下列狀態再重跑：" >&2
  printf '%s' "$PROBLEMS" >&2
  exit 3
fi

# ---- 規則檔：一律寫 AGENTS.md ----
# 只認整行只有 `@<路徑>` 的一層匯入；略過 HTML 註解（含句中開始）、``` 與 ~~~ code fence（同字元、不短於開頭才算關閉）裡的行，並去掉開頭的 UTF-8 BOM。
CLAUDE_MD="$PROJECT/CLAUDE.md"
IMPORTS=""
if [ -f "$CLAUDE_MD" ]; then
  IMPORTS="$(awk '
    function fence_close(s, ch, len,    t, rest) {
      if (!match(s, /^[ \t]*(```+|~~~+)/)) return 0
      t = substr(s, RSTART, RLENGTH); rest = substr(s, RSTART + RLENGTH); sub(/^[ \t]+/, "", t)
      return substr(t, 1, 1) == ch && length(t) >= len && rest ~ /^[ \t]*$/
    }
    { sub(/\r$/, "") }
    NR == 1 && index($0, "\357\273\277") == 1 { $0 = substr($0, 4) }
    fch != "" { if (fence_close($0, fch, flen)) fch = ""; next }
    {
      line = $0; out = ""
      for (;;) {
        if (incomment) {
          i = index(line, "-->")
          if (i == 0) { line = ""; break }
          line = substr(line, i + 3); incomment = 0
        } else {
          i = index(line, "<!--")
          if (i == 0) break
          out = out substr(line, 1, i - 1)
          rest = substr(line, i + 4); j = index(rest, "-->")
          if (j == 0) { line = ""; incomment = 1; break }
          line = substr(rest, j + 3)
        }
      }
      line = out line
      if (match(line, /^[ \t]*(```+|~~~+)/)) {
        t = substr(line, RSTART, RLENGTH); sub(/^[ \t]+/, "", t)
        fch = substr(t, 1, 1); flen = length(t); next
      }
      if (line ~ /^@[^[:space:]]+[[:space:]]*$/) {
        sub(/^@/, "", line); sub(/[[:space:]]+$/, "", line); sub(/^(\.\/)+/, "", line); print line
      }
    }
  ' "$CLAUDE_MD")"
fi
OTHER_IMPORTS="$(printf '%s\n' "$IMPORTS" | grep -vxE 'AGENTS\.md|(docs/)?STATE\.md|' | awk '!seen[$0]++' | paste -sd' ' - || true)"
RULES_REL="AGENTS.md"
if [ ! -f "$CLAUDE_MD" ]; then RULES_WHY="CLAUDE.md 不存在，新建成匯入檔"
elif [ -z "$IMPORTS" ]; then RULES_WHY="CLAUDE.md 沒有 @ 匯入；CLAUDE.md 換成匯入檔，舊檔留成 CLAUDE.md.bak"
else RULES_WHY="CLAUDE.md 已有 @ 匯入；保留原內容，只補缺的 @AGENTS.md／@${DOC}STATE.md"; fi
RULES_FILE="$PROJECT/$RULES_REL"

REPORT=""
TOUCHED=""
report() { REPORT="${REPORT}$(printf '  %-8s %s' "$1" "$2")
"; }
mark_touched() { TOUCHED="${TOUCHED}$1
"; }
same_text() { cmp -s <(tr -d '\r' < "$1") <(tr -d '\r' < "$2"); }
only_added() {  # $1=現有檔  $2=kit 版：kit 的每一行都依序在裡面，只是另外多了行
  awk '{ sub(/\r$/, "") } FNR == NR { want[++n] = $0; next } i < n && $0 == want[i + 1] { i++ } END { exit i != n }' "$2" "$1"
}
# 已存在的 .bak 不覆蓋：它可能是使用者還沒搬走內容的舊檔。依序用 .bak、.bak.1、.bak.2……
# 斷掉的 symlink 也算已佔用（-e 對它是 false，cp 會寫穿到連結的另一端）
next_free() {
  local base="$1" n=1
  if [ ! -e "$base" ] && [ ! -L "$base" ]; then printf '%s' "$base"; return; fi
  while [ -e "$base.$n" ] || [ -L "$base.$n" ]; do n=$((n + 1)); done
  printf '%s' "$base.$n"
}
next_bak() { next_free "$1.bak"; }
# 舊檔要備份到哪：有 --backup-dir 就是 DIR/<相對路徑>，否則是原檔旁的 .bak
backup_dest() {  # $1=備份用的相對路徑  $2=原檔絕對路徑
  if [ -n "$BACKUP_DIR" ]; then next_free "$BACKUP_DIR/$1"; else next_bak "$2"; fi
}
shown() { case "$1" in "$PROJECT"/*) printf '%s' "${1#"$PROJECT"/}" ;; *) printf '%s' "$1" ;; esac; }
hash_of() { tr -d '\r' < "$1" | md5sum | cut -c1-32; }
index_add() {  # $1=專案相對路徑  $2=備份檔  $3=原因；只在 --backup-dir 時記
  [ -n "$BACKUP_DIR" ] || return 0
  local idx="$BACKUP_DIR/index.md"
  if [ ! -e "$idx" ]; then
    printf '# collab-kit-init 備份\n\n專案：%s\n\n| 時間（UTC） | 專案路徑 | 備份 | 原因 | md5（去 CR） |\n|---|---|---|---|---|\n' "$PROJECT" > "$idx"
  fi
  printf '| %s | `%s` | `%s` | %s | `%s` |\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "${2#"$BACKUP_DIR"/}" "$3" "$(hash_of "$2")" >> "$idx"
}
make_backup() {  # $1=原檔  $2=備份檔  $3=專案相對路徑  $4=原因
  mkdir -p "$(dirname "$2")"
  cp "$1" "$2"
  index_add "$3" "$2" "$4"
  case "$2" in "$PROJECT"/*) mark_touched "${2#"$PROJECT"/}" ;; esac
}
# 新舊內容差幾行（去 CR）：給 user 判斷換新動了多少
diff_counts() {  # $1=舊檔  $2=新檔
  local out
  out="$(diff <(tr -d '\r' < "$1") <(tr -d '\r' < "$2") || true)"
  printf '+%s／-%s 行' "$(printf '%s\n' "$out" | grep -c '^>' || true)" "$(printf '%s\n' "$out" | grep -c '^<' || true)"
}
# kit 擁有的檔在專案裡被改過：內容和新版不同，且不等於舊清單記的「kit 上次寫入」雜湊（舊清單沒記就當成改過）
locally_changed() {  # $1=專案相對路徑  $2=新版來源
  local dest="$PROJECT/$1" recorded
  [ -f "$dest" ] || return 1
  if same_text "$dest" "$2"; then return 1; fi
  recorded="$(printf '%s\n' "$OLD_MAN" | awk -v p="$1" '$2 == p { print $1; exit }')"
  [ -z "$recorded" ] || [ "$(hash_of "$dest")" != "$recorded" ]
}
# --plan 時，計畫判給這個檔的動作（沒有計畫回傳空字串）
plan_action() { printf '%s\n' "$PLAN_LINES" | awk -F '\t' -v p="$1" '$2 == p { print $1; exit }'; }
# 計畫判為保留或衝突的檔不動；回傳 0 表示已處理（呼叫端跳過）
plan_holds() {  # $1=專案相對路徑
  case "$(plan_action "$1")" in
    keep-local) report "保留" "$1（計畫：只有專案改過，kit 這版沒改；不覆寫）"; return 0 ;;
    conflict) report "衝突" "$1（計畫：專案與 kit 都改了，未動；差異見 plan.py 摘要，由 user 決定）"; return 0 ;;
  esac
  return 1
}
# 覆寫 kit 擁有的檔（程序檔、hook 腳本）；本地改過的先備份，不靠「改動曾經提交過」才找得回
overwrite_kit_file() {  # $1=來源  $2=專案相對路徑
  local src="$1" rel="$2" dest="$PROJECT/$2" bak note=""
  if [ -f "$dest" ] && same_text "$dest" "$src"; then report "已是新版" "$rel"; return; fi
  if plan_holds "$rel"; then return; fi
  if locally_changed "$rel" "$src"; then
    bak="$(backup_dest "$rel" "$dest")"
    note="（專案改過：舊檔留成 $(shown "$bak")，$(diff_counts "$dest" "$src")）"
  fi
  if [ "$DRY" -eq 1 ]; then
    if [ -f "$dest" ]; then report "待覆寫" "$rel${note/留成/會留成}"; else report "待建立" "$rel"; fi
    return
  fi
  mkdir -p "$(dirname "$dest")"
  if [ -n "$note" ]; then make_backup "$dest" "$bak" "$rel" "覆寫專案改過的 kit 檔"; fi
  if [ -f "$dest" ]; then report "覆寫" "$rel$note"; else report "建立" "$rel"; fi
  cp "$src" "$dest"
  mark_touched "$rel"
}

# ---- 規則檔：整份換成規則全文 ----
if [ -f "$RULES_FILE" ] && same_text "$RULES_FILE" "$RULES_SRC"; then
  report "已是新版" "$RULES_REL"
elif plan_holds "$RULES_REL"; then
  :
elif [ "$DRY" -eq 1 ]; then
  if [ -f "$RULES_FILE" ]; then report "待換新" "$RULES_REL（舊檔留成 $(shown "$(backup_dest "$RULES_REL" "$RULES_FILE")")；與新版差 $(diff_counts "$RULES_FILE" "$RULES_SRC")）"
  else report "待建立" "$RULES_REL"; fi
else
  mkdir -p "$(dirname "$RULES_FILE")"
  if [ -f "$RULES_FILE" ]; then
    BAK="$(backup_dest "$RULES_REL" "$RULES_FILE")"
    make_backup "$RULES_FILE" "$BAK" "$RULES_REL" "規則檔換新"
    report "換新" "$RULES_REL（舊檔留成 $(shown "$BAK")；與新版差 $(diff_counts "$BAK" "$RULES_SRC")，完整差異：diff -u $(shown "$BAK") $RULES_REL）"
  else
    report "建立" "$RULES_REL"
  fi
  cp "$RULES_SRC" "$RULES_FILE"
  mark_touched "$RULES_REL"
fi

# ---- CLAUDE.md：要匯入規則檔與 STATE.md，兩者才會在開工時自動載入 ----
has_import() { printf '%s\n' "$IMPORTS" | grep -qxF -- "$1"; }
if [ -z "$IMPORTS" ]; then
  WANT="$(printf '@AGENTS.md\n@%sSTATE.md' "$DOC")"
  if [ "$DRY" -eq 1 ]; then
    if [ -f "$CLAUDE_MD" ]; then report "待換新" "CLAUDE.md（改成匯入 @AGENTS.md 與 @${DOC}STATE.md；舊檔留成 $(shown "$(backup_dest CLAUDE.md "$CLAUDE_MD")")）"
    else report "待建立" "CLAUDE.md（匯入 @AGENTS.md 與 @${DOC}STATE.md）"; fi
  else
    if [ -f "$CLAUDE_MD" ]; then
      BAK="$(backup_dest CLAUDE.md "$CLAUDE_MD")"
      make_backup "$CLAUDE_MD" "$BAK" CLAUDE.md "CLAUDE.md 換成匯入檔"
      report "換新" "CLAUDE.md（舊檔留成 $(shown "$BAK")）"
    else
      report "建立" "CLAUDE.md"
    fi
    printf '%s\n' "$WANT" > "$CLAUDE_MD"
    mark_touched "CLAUDE.md"
  fi
else
  for target in AGENTS.md "${DOC}STATE.md"; do
    if has_import "$target"; then
      report "已匯入" "CLAUDE.md 已有 @$target"
    elif [ "$DRY" -eq 1 ]; then
      report "待加一行" "CLAUDE.md（加 @$target）"
    else
      if [ -n "$(tail -c1 "$CLAUDE_MD")" ]; then printf '\n' >> "$CLAUDE_MD"; fi
      printf '@%s\n' "$target" >> "$CLAUDE_MD"
      report "加一行" "CLAUDE.md（加 @$target）"
      mark_touched "CLAUDE.md"
    fi
  done
  if [ -n "$OTHER_IMPORTS" ]; then
    report "注意" "CLAUDE.md 另外匯入：${OTHER_IMPORTS}。其中若有舊版規則全文，請手動移除，以免與 AGENTS.md 重複"
  fi
fi

# ---- 其餘檔案：缺就建 ----
# layout=docs：模板裡用反引號寫的專案文件路徑加上 docs/（只改專案擁有、缺才建的模板；kit 擁有的規則檔不改）
DOCS_PATHS='s#`(STATE\.md|DECISIONS\.md|QUESTIONS\.md|ROADMAP\.md|ROADMAP/[^`]*|DESIGN\.md|DESIGN\.proposed\.md)`#`docs/\1`#g'
install_file() {  # $1=asset 檔名  $2=專案相對路徑
  local src="$ASSETS/$1" dest="$PROJECT/$2"
  if [ ! -f "$src" ]; then
    report "缺來源" "$2（找不到 $src）"
    return
  fi
  if [ -f "$dest" ]; then
    report "已存在" "$2"
    return
  fi
  if [ "$DRY" -eq 1 ]; then
    report "待建立" "$2"
  else
    mkdir -p "$(dirname "$dest")"
    if [ "$LAYOUT" = docs ] && [ "${dest%.md}" != "$dest" ]; then sed -E "$DOCS_PATHS" "$src" > "$dest"; else cp "$src" "$dest"; fi
    report "建立" "$2"
  fi
  mark_touched "$2"
}

install_file "QUESTIONS.md"          "${DOC}QUESTIONS.md"
install_file "ROADMAP.md"            "${DOC}ROADMAP.md"
install_file "ROADMAP-later.md"      "${DOC}ROADMAP/later.md"
install_file "ROADMAP-parked.md"     "${DOC}ROADMAP/parked.md"
install_file "DECISIONS.md"         "${DOC}DECISIONS.md"
install_file "STATE.md"             "${DOC}STATE.md"
install_file "spec.md"              "docs/spec.md"
install_file "plans-README.md"      "docs/plans/README.md"
install_file "project-rules.md"      "docs/project-rules.md"
install_file "testing.md"            "docs/testing.md"
install_file "cold-review.md"         "docs/cold-review.md"
install_file "outline.py"            "tools/outline.py"
if [ "$WITH_DESIGN" -eq 1 ]; then
  install_file "design/DESIGN.md"            "${DOC}DESIGN.md"
  install_file "design/uiux-exploration.md"  "docs/uiux-exploration.md"
  install_file "design/uiux-resources.md"    "docs/uiux-resources.md"
fi

# ---- kit 擁有的程序檔：每次整份覆寫，並寫版本戳 ----
for rel in $KIT_DOCS; do overwrite_kit_file "$ASSETS/${rel#docs/}" "$rel"; done
# ---- Claude Code 的額度提醒 mod（預設安裝；--no-quota-notice 時略過）----
if [ "$WITH_QUOTA" -eq 1 ]; then
  for n in $QUOTA_NAMES; do overwrite_kit_file "$ASSETS/quota-notice/$n" "$QUOTA_DIR/$n"; done
fi
# ---- agent hook 與 git pre-commit（預設安裝；--no-hooks 時略過）----
if [ "$WITH_HOOKS" -eq 1 ]; then
  for rel in $HOOK_FILES; do overwrite_kit_file "$ASSETS/hooks/$(basename "$rel")" "$rel"; done
  for spec in $HOOK_SPECS; do
    hrel="${spec%%:*}"; hagent="${spec##*:}"
    margs=(--target "$PROJECT/$hrel" --agent "$hagent")
    if [ "$ALLOW_PUSH_MAIN" -eq 1 ]; then margs+=(--allow-push-main); fi
    if [ "$DRY" -eq 1 ]; then margs+=(--dry-run); else margs+=(--apply); fi
    mdest="$(backup_dest "$hrel" "$PROJECT/$hrel")"
    if [ -n "$BACKUP_DIR" ] && [ "$DRY" -eq 0 ]; then margs+=(--backup "$mdest"); fi
    mout="$(python3 "$MERGE_HOOKS" "${margs[@]}")"
    mstatus="${mout%%$'\t'*}"
    mbak=""; case "$mout" in *$'\t'*) mbak="${mout#*$'\t'}" ;; esac
    case "$mstatus" in
      unchanged) report "已是新版" "$hrel 的 hooks" ;;
      created) if [ "$DRY" -eq 1 ]; then report "待建立" "$hrel"; else report "建立" "$hrel"; mark_touched "$hrel"; fi ;;
      updated)
        if [ "$DRY" -eq 1 ]; then report "待合併" "$hrel（舊檔會留成 $(shown "$mdest")）"
        else
          report "合併" "$hrel 的 hooks（舊檔留成 $(shown "$mbak")）"; mark_touched "$hrel"
          index_add "$hrel" "$mbak" "合併 hooks 區塊"
          case "$mbak" in "$PROJECT"/*) mark_touched "${mbak#"$PROJECT"/}" ;; esac
        fi ;;
      *) echo "merge_hooks.py 回傳了無法辨識的結果：$mout" >&2; exit 1 ;;
    esac
  done
  # git 的 pre-commit 與 pre-push：只覆寫自己裝的（檔內有標記）；內容不同時舊檔先留成 .bak.N；已有別人的 hook 就不動
  for gh in pre-commit pre-push; do
  HOOK_SRC="$ASSETS/hooks/$gh"
  HOOK_DEST="$GIT_HOOKS_DIR/$gh"
  case "$gh" in pre-commit) GH_LINE='python3 tools/hooks/git_guard.py commit && python3 tools/hooks/doc_check.py || exit 1' ;; *) GH_LINE='python3 tools/hooks/git_guard.py push "$@" || exit 1（放在會讀標準輸入的指令之前，例如 git lfs；那個指令之後要再收到同一份輸入）' ;; esac
  if [ -e "$HOOK_DEST" ] || [ -L "$HOOK_DEST" ]; then
    if [ -f "$HOOK_DEST" ] && [ ! -L "$HOOK_DEST" ] && grep -q "collab-kit-init $gh" "$HOOK_DEST"; then
      if same_text "$HOOK_DEST" "$HOOK_SRC"; then report "已是新版" "git $gh"
      elif only_added "$HOOK_DEST" "$HOOK_SRC"; then report "已是新版" "git $gh（保留專案另外加的行）"
      elif [ "$DRY" -eq 1 ]; then report "待覆寫" "git $gh（舊檔留成 $(shown "$(backup_dest git-hooks/$gh "$HOOK_DEST")")）"
      else
        HBAK="$(backup_dest git-hooks/$gh "$HOOK_DEST")"
        make_backup "$HOOK_DEST" "$HBAK" git-hooks/$gh "覆寫自己裝的 $gh"
        cp "$HOOK_SRC" "$HOOK_DEST"; chmod +x "$HOOK_DEST"
        report "覆寫" "git $gh（舊檔留成 $(shown "$HBAK")；專案在裡面加過的行沒有帶過來，要自己補回）"
      fi
    else
      report "略過" "git $gh：已有別的 hook，不覆蓋。請在它裡面加一行 $GH_LINE"
    fi
  elif [ "$DRY" -eq 1 ]; then
    report "待建立" "git $gh"
  else
    mkdir -p "$GIT_HOOKS_DIR"; cp "$HOOK_SRC" "$HOOK_DEST"; chmod +x "$HOOK_DEST"; report "建立" "git $gh"
  fi
  done
  if hooks_path_is_shared; then report "注意" "全域設了 core.hooksPath：$(git -C "$PROJECT" config --get core.hooksPath) 裡的同名 hook 要再執行 $GIT_HOOKS_DIR 的，這裡裝的才有作用"; fi
fi
# ---- --remove-hooks：移除先前裝的 hook（只動 kit 裝的東西；專案改過的先備份）----
remove_kit_file() {  # $1=專案相對路徑  $2=kit 版來源。只刪安裝清單（manifest）列過的檔
  local rel="$1" dest="$PROJECT/$1" bak note=""
  [ -f "$dest" ] || return 0
  if ! printf '%s\n' "$OLD_MAN" | awk -v p="$rel" '{ sub(/^[^ ]+  /, "") } $0 == p { found = 1 } END { exit !found }'; then
    report "保留" "$rel（不在安裝清單，不是 kit 裝的，不刪）"; return 0
  fi
  if locally_changed "$rel" "$2"; then bak="$(backup_dest "$rel" "$dest")"; note="（專案改過：舊檔留成 $(shown "$bak")）"; fi
  if [ "$DRY" -eq 1 ]; then report "待移除" "$rel${note/留成/會留成}"; return; fi
  if [ -n "$note" ]; then make_backup "$dest" "$bak" "$rel" "移除 hook 前備份專案改過的檔"; fi
  rm -f "$dest"; report "移除" "$rel$note"; mark_touched "$rel"
}
if [ "$REMOVE_HOOKS" -eq 1 ]; then
  for spec in $HOOK_SPECS; do
    hrel="${spec%%:*}"
    margs=(--target "$PROJECT/$hrel" --agent "${spec##*:}" --remove)
    if [ "$DRY" -eq 1 ]; then margs+=(--dry-run); else margs+=(--apply); fi
    mdest="$(backup_dest "$hrel" "$PROJECT/$hrel")"
    if [ -n "$BACKUP_DIR" ] && [ "$DRY" -eq 0 ]; then margs+=(--backup "$mdest"); fi
    mout="$(python3 "$MERGE_HOOKS" "${margs[@]}")"
    mstatus="${mout%%$'\t'*}"; mbak=""; case "$mout" in *$'\t'*) mbak="${mout#*$'\t'}" ;; esac
    case "$mstatus" in
      unchanged) report "無 hook" "$hrel 沒有 collab 的 hook" ;;
      updated)
        if [ "$DRY" -eq 1 ]; then report "待移除" "$hrel 的 collab hook（舊檔會留成 $(shown "$mdest")）"
        else report "移除" "$hrel 的 collab hook（舊檔留成 $(shown "$mbak")）"; mark_touched "$hrel"; index_add "$hrel" "$mbak" "移除 hooks 區塊"
          case "$mbak" in "$PROJECT"/*) mark_touched "${mbak#"$PROJECT"/}" ;; esac
        fi ;;
      *) echo "merge_hooks.py 回傳了無法辨識的結果：$mout" >&2; exit 1 ;;
    esac
  done
  for rel in $HOOK_FILES; do remove_kit_file "$rel" "$ASSETS/hooks/$(basename "$rel")"; done
  if [ "$DRY" -eq 0 ]; then rmdir "$PROJECT/tools/hooks" 2>/dev/null || true; fi  # 只刪空目錄；專案自己放的檔留著
  RM_HOOKS_DIR="$(repo_hooks_dir 2>/dev/null || true)"
  if [ -n "$RM_HOOKS_DIR" ]; then
    case "$RM_HOOKS_DIR" in /*) ;; *) RM_HOOKS_DIR="$PROJECT/$RM_HOOKS_DIR" ;; esac
    for gh in pre-commit pre-push; do
    RM_DEST="$RM_HOOKS_DIR/$gh"
    if [ -f "$RM_DEST" ] && [ ! -L "$RM_DEST" ] && grep -q "collab-kit-init $gh" "$RM_DEST"; then
      if [ "$DRY" -eq 1 ]; then report "待移除" "git $gh"
      else
        if ! same_text "$RM_DEST" "$ASSETS/hooks/$gh"; then
          RM_BAK="$(backup_dest git-hooks/$gh "$RM_DEST")"; make_backup "$RM_DEST" "$RM_BAK" git-hooks/$gh "移除前備份改過的 $gh"
        fi
        rm -f "$RM_DEST"; report "移除" "git $gh"
      fi
    fi
    done
  fi
fi
# 版本戳＝kit 擁有的檔（規則全文＋程序檔＋各家說明檔＋hook 檔）的內容雜湊；hook 檔有改，所有專案的版本戳都會變。不用 git 短碼：skill 被複製進專案後，git 會回報專案自己的 commit。
# 安裝腳本與 merge_hooks.py 也算進來：它們決定裝出什麼。hook 檔用 hooks/*.py，不用 hooks/*（會吃到 __pycache__ 之類的目錄）
KIT_VER="$(cat "$RULES_SRC" "$ASSETS"/procedures/*.md "$ASSETS"/agents/*.md "$ASSETS"/hooks/*.py \
  "$ASSETS"/hooks/pre-commit "$ASSETS"/hooks/pre-push "$SKILL_DIR/scripts/install.sh" "$MERGE_HOOKS" "$PLAN_PY" \
  "$ASSETS"/quota-notice/.claude-plugin/plugin.json "$ASSETS"/quota-notice/.gitignore "$ASSETS"/quota-notice/hooks/hooks.json \
  "$ASSETS"/quota-notice/hooks/register.ts "$ASSETS"/quota-notice/types/index.d.ts | tr -d '\r' | md5sum | cut -c1-12)"
VER_FILE="$PROJECT/.collab-kit-version"
OLD_VER=""
if [ -f "$VER_FILE" ]; then OLD_VER="$(tr -d '\r\n' < "$VER_FILE")"; fi
if [ "$OLD_VER" = "$KIT_VER" ]; then
  report "版本" ".collab-kit-version = $KIT_VER（未變）"
elif [ "$DRY" -eq 1 ]; then
  report "待寫版本" ".collab-kit-version：${OLD_VER:-無} → $KIT_VER"
else
  printf '%s\n' "$KIT_VER" > "$VER_FILE"
  report "版本" ".collab-kit-version：${OLD_VER:-無} → $KIT_VER"
  mark_touched ".collab-kit-version"
fi

# ---- 安裝清單：kit 擁有的檔與雜湊；舊清單裡有、kit 已不出貨的檔回報成孤兒（不刪）----
# 清單不算進版本戳。加 --no-hooks 時，舊清單裡的 hook 腳本原樣沿用（它們仍是 kit 出貨的檔，只是這次沒裝）。
# 安裝選項也記在清單（`# option:` 一行），下次重裝沒指定時沿用。MANIFEST、OLD_MAN、OLD_OPTS 在開頭已讀好。
SHIPPED=" $RULES_REL .collab-kit-version $HOOK_FILES $QUOTA_FILES $KIT_DOCS "
# kit 自己是 git repo 根（<根>/skills/collab-kit-init）且有 origin 時，記下版本供開工 hook 比對上游
KIT_LINE=""; KIT_ROOT=""
if [ "$(git -C "$SKILL_DIR" rev-parse --show-prefix 2>/dev/null)" = "skills/collab-kit-init/" ]; then
  KIT_URL="$(git -C "$SKILL_DIR" remote get-url origin 2>/dev/null | sed -E 's#^(https?://)[^/]*@#\1#' || true)"
  KIT_COMMIT="$(git -C "$SKILL_DIR" rev-parse HEAD 2>/dev/null || true)"
  if [ -n "$KIT_URL" ] && [ -n "$KIT_COMMIT" ]; then
    KIT_LINE="# kit: $KIT_COMMIT $KIT_URL"
    KIT_ROOT="$(git -C "$SKILL_DIR" rev-parse --show-toplevel)"
  fi
fi
OLD_KIT_LINE=""
if [ -f "$MANIFEST" ]; then OLD_KIT_LINE="$(tr -d '\r' < "$MANIFEST" | grep -m 1 '^# kit: ' || true)"; fi
NEW_OPTS="hooks=$WITH_HOOKS design=$WITH_DESIGN allow-push-main=$ALLOW_PUSH_MAIN quota-notice=$WITH_QUOTA layout=$LAYOUT"
CARRY=""
while read -r mh mp; do
  [ -n "${mp:-}" ] || continue
  case "$mp" in /*|*..*) continue ;; esac
  case "$SHIPPED" in
    *" $mp "*)
      case " $HOOK_FILES " in *" $mp "*) if [ "$WITH_HOOKS" -eq 0 ] && [ "$REMOVE_HOOKS" -eq 0 ]; then CARRY="${CARRY}$mh  $mp
"; fi ;; esac
      case " $QUOTA_FILES " in *" $mp "*) if [ "$WITH_QUOTA" -eq 0 ]; then CARRY="${CARRY}$mh  $mp
"; fi ;; esac ;;
    *)
      if [ -f "$PROJECT/$mp" ] && [ ! -L "$PROJECT/$mp" ]; then
        if [ "$(hash_of "$PROJECT/$mp")" = "$mh" ]; then report "孤兒" "$mp（kit 已不再出貨，內容未改；搬移要 user 逐案確認，腳本不刪）"
        else report "孤兒" "$mp（kit 已不再出貨，專案已改；先把內容搬走，腳本不刪）"; fi
      fi ;;
  esac
done <<< "$OLD_MAN"
if [ "$DRY" -eq 1 ]; then
  report "待寫清單" ".collab-kit-manifest"
else
  NEW_MAN="$CARRY"
  for mp in $SHIPPED; do
    case " $HOOK_FILES " in *" $mp "*) [ "$WITH_HOOKS" -eq 1 ] || continue ;; esac
    case " $QUOTA_FILES " in *" $mp "*) [ "$WITH_QUOTA" -eq 1 ] || continue ;; esac
    # 計畫判為保留或衝突的檔沒寫入：沿用上次記的雜湊，下次比對才看得出專案改過
    case "$(plan_action "$mp")" in
      keep-local|conflict)
        mh="$(printf '%s\n' "$OLD_MAN" | awk -v p="$mp" '$2 == p { print $1; exit }')"
        if [ -n "$mh" ]; then NEW_MAN="${NEW_MAN}$mh  $mp
"; fi
        continue ;;
    esac
    if [ -f "$PROJECT/$mp" ]; then NEW_MAN="${NEW_MAN}$(hash_of "$PROJECT/$mp")  $mp
"; fi
  done
  NEW_MAN="$(printf '%s' "$NEW_MAN" | LC_ALL=C sort -k2 -u)"
  if [ "$NEW_MAN" = "$OLD_MAN" ] && [ "$NEW_OPTS" = "$OLD_OPTS" ] && [ "$KIT_LINE" = "$OLD_KIT_LINE" ]; then
    report "清單" ".collab-kit-manifest（未變）"
  else
    { echo "# collab-kit-init 安裝清單：kit 擁有、每次整份覆寫的檔（md5，去 CR）。專案不要改這個檔"
      echo "# option: $NEW_OPTS"; if [ -n "$KIT_LINE" ]; then echo "$KIT_LINE"; fi; printf '%s\n' "$NEW_MAN"; } > "$MANIFEST"
    report "清單" ".collab-kit-manifest（$(printf '%s\n' "$NEW_MAN" | grep -c .) 個檔）"
    mark_touched ".collab-kit-manifest"
  fi
fi

# 本機 kit 路徑只屬於這台電腦，放 git 目錄不進工作樹
if [ "$DRY" -eq 0 ] && [ -n "$KIT_ROOT" ] && SRC_FILE="$(git -C "$PROJECT" rev-parse --git-path collab-kit-source 2>/dev/null)"; then
  case "$SRC_FILE" in /*|[A-Za-z]:*) ;; *) SRC_FILE="$PROJECT/$SRC_FILE" ;; esac
  printf '%s\n' "$KIT_ROOT" > "$SRC_FILE"
fi

# ---- 回報 ----
echo "專案: $PROJECT"
echo "規則檔: $RULES_REL（$RULES_WHY）"
echo "安裝選項: hook=$WITH_HOOKS（$HOOKS_FROM）、design=$WITH_DESIGN（$DESIGN_FROM）、quota-notice=$WITH_QUOTA（$QUOTA_FROM）、allow-push-main=$ALLOW_PUSH_MAIN（$ALLOW_FROM）、layout=$LAYOUT（$LAYOUT_FROM）"
if [ -n "$PLAN_FILE" ]; then echo "照計畫安裝: $PLAN_FILE（已重算確認專案與 kit 沒變）"; fi
if [ "$DRY" -eq 1 ]; then echo "（--dry-run：沒有寫入任何東西）"; fi
echo
echo "== 檔案 =="
printf '%s' "$REPORT"
echo
echo "== 命中 .gitignore =="
if git -C "$PROJECT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  hit=0
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    if out="$(git -C "$PROJECT" check-ignore -v -- "$f" 2>/dev/null)"; then
      echo "  $out"
      hit=1
    fi
  done <<< "$TOUCHED"
  if [ "$hit" -eq 0 ]; then echo "  無"; fi
else
  echo "  不是 git repo，跳過"
fi
echo
echo "== 腳本不做、接下來由你做的 =="
echo "  步驟 2：${DOC}STATE.md 還是模板時，照已知事實填目標、契約、下一步、測試指令"
echo "  步驟 3：偵測本專案的驗證指令、服務埠等，寫進 docs/project-rules.md"
if [ -n "$BACKUP_DIR" ]; then echo "  備份：舊檔都在 $BACKUP_DIR（清單見 index.md），專案內沒有 .bak"; fi
echo "  步驟 4：留了 .bak（或 --backup-dir 裡的備份）時依 SKILL.md 步驟 4 分流搬（專案規則→docs/project-rules.md、目標與約束→${DOC}STATE.md、其他 @ 匯入→CLAUDE.md、授權類不搬）；上方〈檔案〉寫「專案改過：舊檔留成」的程序檔與 hook 檔，照備份把專案專屬的部分搬進 docs/project-rules.md"
echo
echo "== 安裝的 hook（安裝的 agent 要把這一段原樣列給 user）=="
if [ "$WITH_HOOKS" -eq 1 ]; then
  if [ "$DRY" -eq 1 ]; then echo "  （--dry-run：以下是會裝的 hook，還沒寫入）"; fi
  for spec in $HOOK_SPECS; do
    echo "  ${spec%%:*}（${spec##*:}）："
    while IFS="$(printf '\t')" read -r ev mt why; do
      [ -n "$ev" ] || continue
      if [ "$ev" = "-" ]; then echo "    還要你做：${why%$'\r'}"; continue; fi
      why="${why%$'\r'}"  # Windows 的 python3 print 會帶 CR
      if [ "$mt" = "-" ]; then mt=""; fi
      echo "    - $ev${mt:+（matcher: $mt）}：$why"
    done < <(python3 "$MERGE_HOOKS" --agent "${spec##*:}" --describe)
  done
  if [ "$ALLOW_PUSH_MAIN" -eq 1 ]; then echo "  --allow-push-main：PreToolUse 不擋 push main / master／預設分支（force push 仍擋）"; fi
  echo "  git pre-commit：新增金鑰檔或金鑰內容、Markdown 超過 32 KiB、STATE.md 超過 6 KiB、入口檔沒匯入規則檔、產生區塊（<!-- generated: 名稱 -->）和 tools/gen/<名稱>.py 的輸出不同時擋 commit；文件引用的路徑不存在只警告"
  echo "  git pre-push：推 main／master／預設分支（--allow-push-main 時不擋）、force push 前要 user 同意；人在終端機會問一次，agent 直接擋下。對任何工具都有效，也會問到 user 自己（已有別人的 git hook 時見上方〈檔案〉的「略過」）"
  echo "  hook 腳本：$HOOK_FILES"
elif [ "$REMOVE_HOOKS" -eq 1 ]; then
  echo "  已移除 collab 的 hook（--remove-hooks）：見上方〈檔案〉的「移除」各列；之後的重裝沿用「不裝」"
else
  echo "  未安裝 hook（--no-hooks）"
  if [ -f "$PROJECT/tools/hooks/collab_hook.py" ]; then
    echo "  注意：專案裡還有先前裝的 hook，--no-hooks 不移除。user 要停用時重跑並加 --remove-hooks"
  fi
fi
if [ "$WITH_HOOKS" -eq 1 ]; then
  echo
  echo "== hook 還需要你做 =="
  echo "  各家要做的事見上一段每家最後的「還要你做」"
  echo "  hook 只是護欄：逾時或出錯時工具都會照常執行"
  echo "  確認有沒有生效：各開一次 session 後跑 python3 tools/hooks/collab_hook.py --health，看每家的最後觸發時間"
  if [ "$DRY" -eq 0 ] && [ -f "$PROJECT/tools/hooks/collab_hook.py" ]; then
    python3 "$PROJECT/tools/hooks/collab_hook.py" --health --project "$PROJECT" 2>&1 | tr -d '\r' | sed 's/^/    目前：/'
  fi
fi
