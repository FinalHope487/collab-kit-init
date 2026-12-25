#!/usr/bin/env python3
"""collab-kit 升級計畫：三方比對 kit 擁有的檔，只讀不寫。

用法：
    plan.py --project DIR [--json OUT]     印出人讀摘要；給 --json 時另把計畫寫成 JSON
    plan.py --project DIR --verify PLAN [--options "hooks=1 design=0 ..."]
                                           重算後與 PLAN 比對：一致就印「動作<TAB>路徑」各一行（結束碼 0），
                                           不一致印原因、結束碼 3。不一致包括：kit 的 commit 或安裝腳本變了、
                                           任一檔的內容或動作變了、--options 給的本次安裝選項和計畫記的不同

三個版本：
    B ＝ 上次安裝時 kit 寫入的內容（.collab-kit-manifest 記的雜湊）
    L ＝ 專案現況
    N ＝ 這份 kit 要寫入的內容
雜湊一律是去掉 CR 之後的 md5，和 install.sh 相同。

動作：
    same        L＝N，不用動
    create      專案沒有這個檔，會新建
    update      只有 kit 改了（L＝B）：安全更新
    keep-local  只有專案改了（N＝B）：保留專案版本，不覆寫
    conflict    兩邊都改了，或沒有安裝紀錄又內容不同：不動，交給 user 決定；摘要附 L 對 N 的差異
    orphan      清單裡有、kit 已不再出貨，專案裡還在：不刪，交給 user 決定
manifest 只存 B 的雜湊、不存內容，所以衝突只能附 L 對 N 的差異，不做三方合併。

計畫的 "kit" 記 kit 所在 git 的 commit（不在 git 裡時是 null）與安裝腳本（install.sh、merge_hooks.py、
plan.py、pre-commit）的雜湊；"fingerprint" 涵蓋 kit、選項與每個檔，任一項變了計畫就作廢。
"""
import difflib
import hashlib
import json
import os
import subprocess
import sys

sys.dont_write_bytecode = True

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(SKILL, "assets")
HOOK_FILES = tuple(sorted(n for n in os.listdir(os.path.join(ASSETS, "hooks")) if n.endswith(".py")))
ACTIONS = ("same", "create", "update", "keep-local", "conflict", "orphan")
VERSION_FILES = (".collab-kit-version",)  # 版本戳每次都由 install.sh 重寫，不比對
SCRIPTS = (os.path.join(SKILL, "scripts", "install.sh"), os.path.join(SKILL, "scripts", "merge_hooks.py"),
           os.path.abspath(__file__), os.path.join(ASSETS, "hooks", "pre-commit"), os.path.join(ASSETS, "hooks", "pre-push"))
DIFF_LINES = 200


def read_text(path):
    with open(path, "rb") as handle:
        return handle.read().replace(b"\r", b"")


def text_hash(path):
    return hashlib.md5(read_text(path)).hexdigest()


def read_manifest(project):
    """回傳（{路徑: 雜湊}, {選項: 值}）；沒有清單回傳兩個空 dict。"""
    hashes, options = {}, {}
    path = os.path.join(project, ".collab-kit-manifest")
    if not os.path.isfile(path):
        return hashes, options
    for line in read_text(path).decode("utf-8", "replace").splitlines():
        if line.startswith("# option:"):
            for token in line[len("# option:"):].split():
                key, _, value = token.partition("=")
                options[key] = value
        elif line.strip() and not line.startswith("#"):
            parts = line.split(None, 1)
            if len(parts) == 2:
                hashes[parts[1].strip()] = parts[0]
    return hashes, options


QUOTA_DIR = ".claude/skills/quota-notice/"
QUOTA_NAMES = (".claude-plugin/plugin.json", ".gitignore", "hooks/hooks.json", "hooks/register.ts", "types/index.d.ts")


def shipped(options):
    """kit 這版會寫入的 kit 擁有檔：[(專案相對路徑, 來源)]。上次選了不裝 hook 就不列 hook 檔。"""
    files = [("AGENTS.md", os.path.join(ASSETS, "agents-rules.md"))]
    for folder in ("procedures", "agents"):
        source = os.path.join(ASSETS, folder)
        files += [("docs/%s/%s" % (folder, name), os.path.join(source, name)) for name in sorted(os.listdir(source)) if name.endswith(".md")]
    if options.get("hooks", "1") != "0":
        files += [("tools/hooks/" + name, os.path.join(ASSETS, "hooks", name)) for name in HOOK_FILES]
    if options.get("quota-notice", "1") != "0":
        files += [(QUOTA_DIR + name, os.path.join(ASSETS, "quota-notice", *name.split("/"))) for name in QUOTA_NAMES]
    return files


def classify(base, local, new):
    if local is None:
        return "create"
    if local == new:
        return "same"
    if base is None:
        return "conflict"
    if local == base:
        return "update"
    if new == base:
        return "keep-local"
    return "conflict"


def diff_text(local_path, new_path, rel):
    old = read_text(local_path).decode("utf-8", "replace").splitlines()
    new = read_text(new_path).decode("utf-8", "replace").splitlines()
    lines = list(difflib.unified_diff(old, new, "專案現況/" + rel, "新版 kit/" + rel, lineterm=""))
    if len(lines) > DIFF_LINES:
        lines = lines[:DIFF_LINES] + ["……差異共 %d 行，其餘省略" % len(lines)]
    return "\n".join(lines)


def kit_version():
    """kit 的 commit 與安裝腳本雜湊。commit 只在 kit 自己是 git repo 的根（<根>/skills/collab-kit-init）時記；
    kit 被複製進別的專案、不在 git 裡或沒裝 git 時是 None，免得把那個專案的 commit 當成 kit 版本。"""
    commit = None
    try:
        done = subprocess.run(["git", "-C", SKILL, "rev-parse", "--show-toplevel", "HEAD"], capture_output=True, timeout=20)
        lines = done.stdout.decode("utf-8", "replace").splitlines()
        if done.returncode == 0 and len(lines) == 2 and os.path.normcase(os.path.realpath(
                os.path.join(lines[0], "skills", "collab-kit-init"))) == os.path.normcase(os.path.realpath(SKILL)):
            commit = lines[1]
    except (OSError, subprocess.SubprocessError):
        commit = None
    scripts = hashlib.md5()
    for path in SCRIPTS:
        scripts.update(read_text(path) if os.path.isfile(path) else b"<missing>")
    return {"commit": commit or None, "scripts": scripts.hexdigest()}


OPTION_DEFAULTS = {"hooks": "1", "design": "1", "allow-push-main": "0", "quota-notice": "1"}  # 與 install.sh 的預設相同


def option_mismatch(saved, given):
    """--options 給的本次選項與計畫的選項不同之處；相同回傳空字串。
    舊清單沒記的選項以預設值比對（計畫也照預設算）；layout 沒記時不比（install.sh 會依專案現況決定）。"""
    saved = dict(OPTION_DEFAULTS, **saved)
    now = dict(token.partition("=")[::2] for token in given.split())
    diffs = ["%s：計畫 %s、本次 %s" % (k, v, now[k]) for k, v in sorted(saved.items()) if k in now and now[k] != v]
    return "、".join(diffs)


def build(project):
    hashes, options = read_manifest(project)
    files = []
    names = set()
    for rel, src in shipped(options):
        names.add(rel)
        dest = os.path.join(project, rel)
        local = text_hash(dest) if os.path.isfile(dest) else None
        new = text_hash(src)
        item = {"path": rel, "action": classify(hashes.get(rel), local, new),
                "base_hash": hashes.get(rel), "local_hash": local, "new_hash": new}
        if item["action"] == "conflict":
            item["diff"] = diff_text(dest, src, rel)
        files.append(item)
    for rel in sorted(hashes):
        dest = os.path.join(project, rel)
        if rel in names or rel in VERSION_FILES or rel.startswith("/") or ".." in rel.split("/") or not os.path.isfile(dest):
            continue
        if rel.startswith("tools/hooks/") and options.get("hooks") == "0":
            continue  # 這次不裝 hook：install.sh 照樣沿用清單裡的 hook 腳本，不算孤兒
        if rel.startswith(QUOTA_DIR) and options.get("quota-notice") == "0":
            continue
        files.append({"path": rel, "action": "orphan", "base_hash": hashes[rel],
                      "local_hash": text_hash(dest), "new_hash": None})
    kit = kit_version()
    key = json.dumps([kit, sorted(options.items()),
                      [[f["path"], f["action"], f["local_hash"], f["new_hash"]] for f in files]])
    return {"project": os.path.normcase(os.path.realpath(project)), "kit": kit, "options": options, "files": files,
            "fingerprint": hashlib.sha1(key.encode("utf-8")).hexdigest()}


def summary(plan):
    out = ["計畫：%s（kit %s）" % (plan["project"], (plan["kit"]["commit"] or "不在 git 裡")[:12])]
    counts = {a: 0 for a in ACTIONS}
    for f in plan["files"]:
        counts[f["action"]] += 1
    out.append("  " + "、".join("%s %d" % (a, counts[a]) for a in ACTIONS))
    labels = (("update", "只有 kit 改（安全更新）"), ("create", "新建"),
              ("keep-local", "只有專案改（保留，不覆寫；專案專屬內容建議改放 docs/project-rules.md）"),
              ("orphan", "kit 已不再出貨（不刪，交給 user）"))
    for action, label in labels:
        paths = [f["path"] for f in plan["files"] if f["action"] == action]
        if paths:
            out.append("%s：%s" % (label, "、".join(paths)))
    for f in plan["files"]:
        if f["action"] == "conflict":
            out.append("衝突（兩邊都改，或沒有安裝紀錄）：%s" % f["path"])
            out.append(f["diff"])
    return "\n".join(out)


def main(argv):
    for stream in (sys.stdout, sys.stderr):  # Windows 主控台預設不是 UTF-8，中文摘要會變成例外
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = {"--project": None, "--json": None, "--verify": None, "--options": None}
    i = 0
    while i < len(argv):
        if argv[i] in args and i + 1 < len(argv):
            args[argv[i]] = argv[i + 1]
            i += 2
        else:
            sys.stderr.write("plan.py：未知參數 %s\n" % argv[i])
            return 2
    project, json_out, verify = args["--project"], args["--json"], args["--verify"]
    if args["--options"] is not None and not verify:
        sys.stderr.write("plan.py：--options 只和 --verify 一起用\n")
        return 2
    if not project or not os.path.isdir(project):
        sys.stderr.write("plan.py：--project 要給存在的專案目錄\n")
        return 2
    plan = build(project)
    if verify:
        try:
            with open(verify, encoding="utf-8") as handle:
                saved = json.load(handle)
        except (OSError, ValueError) as exc:
            sys.stderr.write("計畫檔讀不了：%s\n" % exc)
            return 3
        if saved.get("project") != plan["project"]:
            sys.stderr.write("計畫是給 %s 的，不是這個專案\n" % saved.get("project"))
            return 3
        if saved.get("kit") != plan["kit"]:
            sys.stderr.write("產生計畫之後 kit 換了版本（commit 或安裝腳本變了）：重跑 plan.py 產生新計畫，再照新計畫安裝\n")
            return 3
        mismatch = option_mismatch(saved.get("options") or {}, args["--options"] or "")
        if mismatch:
            sys.stderr.write("本次安裝選項和產生計畫時不同（%s）：計畫是照上次的選項算的，請不帶這些選項安裝，"
                             "或先用新選項重裝一次再產生計畫\n" % mismatch)
            return 3
        if saved.get("fingerprint") != plan["fingerprint"]:
            sys.stderr.write("產生計畫之後，專案或 kit 的檔有變：重跑 plan.py 產生新計畫，再照新計畫安裝\n")
            return 3
        for f in plan["files"]:
            sys.stdout.write("%s\t%s\n" % (f["action"], f["path"]))
        return 0
    if json_out:
        with open(json_out, "w", encoding="utf-8") as handle:
            json.dump(plan, handle, ensure_ascii=False, indent=1)
            handle.write("\n")
    sys.stdout.write(summary(plan) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
