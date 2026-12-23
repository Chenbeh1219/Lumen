"""Opens websites, apps, files, folders and Windows settings when the user asks.

The AI never runs anything itself. It can only give the *name* of a thing, and this
file decides, with fixed rules, what that name means:

* one clear match  -> open it
* several matches  -> ask which one
* no match         -> say so, and offer a web search

Programs and scripts found as files are never started. Their folder is shown instead.
"""
import difflib
import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
import winreg
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from .places import APP_NICKNAMES, GROUPS, SETTINGS, SITES

# Opening one of these would run a program, so Lumen shows where it is instead.
RUNNABLE = {
    ".exe", ".msi", ".msix", ".appx", ".bat", ".cmd", ".com", ".scr", ".pif", ".ps1", ".psm1", ".vbs",
    ".vbe", ".js", ".jse", ".mjs", ".wsf", ".wsh", ".hta", ".reg", ".jar", ".cpl", ".msc", ".inf", ".sct",
    ".lnk", ".url", ".application", ".appref-ms", ".py", ".pyw", ".pyz", ".sh", ".chm", ".iso", ".img",
    ".vhd", ".vhdx", ".dll", ".sys", ".xll", ".rdp", ".settingcontent-ms",
}
FILE_TYPES = {
    "pdf", "doc", "docx", "txt", "rtf", "md", "ppt", "pptx", "xls", "xlsx", "csv", "jpg", "jpeg", "png",
    "gif", "webp", "svg", "mp3", "wav", "m4a", "flac", "mp4", "mkv", "mov", "avi", "zip", "rar", "7z", "json",
    "html", "css", "js", "py", "ipynb", "java", "c", "cpp", "cs", "exe", "msi", "bat",
}
SKIP_FOLDERS = {"node_modules", "venv", "env", "site-packages", "__pycache__", "appdata", "$recycle.bin"}
SMALL_WORDS = {"my", "the", "a", "an", "file", "files", "document", "folder", "called", "named", "about", "for",
               "of", "from", "on", "in", "pc", "computer", "please"}

POLITE_START = re.compile(
    r"^(?:(?:hey|hi|hello|ok|okay|yes|so|and|then)[, ]+)*(?:lumen[,.! ]+)?(?:(?:please|pls|can you|could you|"
    r"would you|will you|help me(?: to)?|i want (?:you )?to|i wanna|i need (?:you )?to|"
    r"i(?:'d| would) like (?:you )?to|let'?s|just|now)[, ]+)*", re.I)
POLITE_END = re.compile(r"(?:[, ]+(?:please|pls|for me|right now|now|thanks|thank you|again|then))*[\s.!?。？！]*$", re.I)
OPEN = re.compile(r"^(?:(open up|open|launch|go to|goto|visit|start up|start|run|take me to|bring up|show me|show|buka)"
                  r"\s+|(打开)\s*)(.+)$", re.I)
INBOX = re.compile(r"^(?:check|read|see|look at)\s+(?:my\s+)?(?:new\s+)?(e-?mails?|inbox|mail|gmail|outlook)$", re.I)
# "Write something in Word" means open Word. "Write an email in Word" says more, so the AI looks at that.
WORK_IN = re.compile(r"^(?:write|type|draw|make|create|edit|do)\s+(?:something|(?:some|a|my)\s+(?:new\s+)?(?:work|text|document|file|note|notes|slides|"
                     r"presentation|spreadsheet|table|picture|drawing))\s+(?:in|on|with|using)\s+(?:the\s+)?(.+)$", re.I)
SWITCH = re.compile(r"^(?:turn|switch) (?:on|off|up|down)(?: the| my)? (.+)$|"
                    r"^(?:turn|switch)(?: the| my)? (.+?) (?:on|off|up|down)$|"
                    r"^(?:increase|decrease|raise|lower|change|adjust|set|mute|unmute|connect to|connect)(?: the| my)? (.+)$", re.I)
WEB_SEARCH = re.compile(r"^(?:google\s+(?!is\b|was\b|has\b|are\b|can\b|does\b|did\b|will\b|and\b)|"
                        r"search(?:\s+(?:the\s+)?(?:web|internet|online))?\s+for\s+)(.+)$", re.I)
ADDRESS = re.compile(r"^(?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,24}(?::\d{2,5})?(?:[/?#]\S*)?$|"
                     r"^https?://(?:localhost|\d{1,3}(?:\.\d{1,3}){3})(?::\d{2,5})?(?:[/?#]\S*)?$", re.I)
IN_BROWSER = re.compile(r"\s+(?:in|on|with|using)\s+(?:my |the |a )?(?:new tab|browser|chrome|google chrome|edge|microsoft edge|"
                        r"opera|firefox)$", re.I)
# These verbs are also used in normal sentences ("I want to go to the shop"), so Lumen
# only acts on them when the match is certain.
EVERYDAY_VERBS = {"start", "start up", "run", "show", "show me", "bring up"}
TRAVEL_VERBS = {"go to", "goto", "visit", "take me to"}
# "Watch a movie on Netflix" means open Netflix, not search it for "a movie".
VAGUE_SEARCHES = {"movie", "movies", "film", "films", "video", "videos", "something", "music", "songs", "song",
                  "game", "games", "anime", "show", "shows", "series", "stuff", "cartoon", "cartoons"}


@dataclass(frozen=True)
class Target:
    kind: str            # site, app, folder, file or setting
    name: str            # what the user sees
    where: str           # address, app ID or path
    detail: str = ""     # helps to tell two similar results apart


@dataclass
class Found:
    """The best matches for a name. "sure" means one clear answer, safe to open."""
    targets: list = field(default_factory=list)
    sure: bool = False

    def __bool__(self):
        return bool(self.targets)


@dataclass
class Result:
    text: str
    opened: list = field(default_factory=list)
    choices: list = field(default_factory=list)


def _plain(text):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", text.lower()).strip()


def _tight(text):
    return _plain(text).replace(" ", "")


def _short_app_name(name):
    """'Microsoft Word' -> 'word', 'PyCharm 2026.2.3' -> 'pycharm'"""
    name = re.sub(r"^(microsoft|google|windows)\s+", "", name, flags=re.I)
    return _tight(re.sub(r"\s+v?\d+(\.\d+)*.*$", "", name))


def _standard_folders():
    """The user's real folders. Windows may keep them in OneDrive, so ask the registry."""
    keys = {"Desktop": "Desktop", "Documents": "Personal", "Pictures": "My Pictures", "Music": "My Music",
            "Videos": "My Video", "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}"}
    found = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
            for name, value in keys.items():
                try:
                    found[name] = Path(os.path.expandvars(winreg.QueryValueEx(key, value)[0]))
                except OSError:
                    pass
    except OSError:
        pass
    for name in keys:
        found.setdefault(name, Path.home() / name)
    return {name: path for name, path in found.items() if path.is_dir()}


def _read_start_menu():
    """Every app in the Start menu, as {name: app ID}."""
    script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
              "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress")
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                              capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
        items = json.loads(done.stdout.decode("utf-8", "replace") or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    items = [items] if isinstance(items, dict) else items
    return {item["Name"]: item["AppID"] for item in items
            if item.get("Name") and item.get("AppID")
            and not re.search(r"uninstall|remove|repair", item["Name"], re.I)}


def _start(target):
    """Really open something. Every address is built by this file, never by the AI."""
    if target.kind == "app" and not target.where.lower().startswith(("http://", "https://")):
        os.startfile("shell:AppsFolder\\" + target.where)
    elif target.kind == "file" and Path(target.where).suffix.lower() in RUNNABLE:
        subprocess.Popen(["explorer", "/select,", target.where])
    else:
        os.startfile(target.where)


class Launcher:
    def __init__(self, apps=None, folders=None, start=_start, shortcuts=lambda: []):
        self._apps = apps
        self._apps_read_at = time.monotonic() if apps is not None else None
        self._lock = threading.Lock()
        self.folders = _standard_folders() if folders is None else folders
        self._start = start
        self._shortcuts = shortcuts          # the user's own names for websites

    # ---- what is on this PC ----

    @property
    def apps(self):
        with self._lock:
            if self._apps is None:
                self._apps = _read_start_menu()
                self._apps_read_at = time.monotonic()
            return self._apps

    def _look_again_for_apps(self):
        """A new app may have been installed since the list was read."""
        if self._apps_read_at is None or time.monotonic() - self._apps_read_at < 60:
            return False
        fresh = _read_start_menu()
        with self._lock:
            changed = bool(fresh) and fresh != self._apps
            self._apps = fresh or self._apps
            self._apps_read_at = time.monotonic()
        return changed

    def _app(self, name):
        return Target("app", name, self.apps[name], "app")

    @staticmethod
    def _site(entry):
        return Target("site", entry[0], entry[1], urllib.parse.urlsplit(entry[1]).hostname or "")

    # ---- from a name to a target ----

    def find(self, name, search_files=False):
        """Work out what a name like "vs code", "wifi settings" or "report.pdf" means."""
        name = name.strip().strip("\"'“”‘’").rstrip(".!?")
        mine = name.lower().startswith("my ")
        core = re.sub(r"^(?:the|my|a|an)\s+", "", name, flags=re.I)
        full = _tight(core)
        hint = None
        match = re.match(r"^(.+?)\s+(web ?sites?|sites?|apps?|applications?|programs?|folders?|settings?|网站)$", core, re.I)
        if match and _plain(match[1]) not in ("windows", "pc", "computer", "system"):
            word = match[2].lower()
            hint = ("app" if word.startswith(("app", "program")) else "folder" if word.startswith("folder")
                    else "setting" if word.startswith("setting") else "site")
            core = match[1]
        tight = _tight(core)
        if not tight:
            return Found()

        for shortcut in self._shortcuts():
            if _tight(shortcut["name"]) in (tight, full):
                return Found([self._shortcut(shortcut)], sure=True)

        extension = re.search(r"\.([a-z0-9]{1,5})$", core, re.I)
        looks_like_file = bool(extension) and extension[1].lower() in FILE_TYPES and "/" not in core
        if ADDRESS.match(core) and not looks_like_file:
            return self._address(core)

        # An exact name wins. "My music" is probably the folder, "music" could be anything.
        kinds = [hint] if hint else ["folder", "app", "site", "setting"] if mine else ["app", "site", "setting"]
        for kind in kinds:
            targets = self._exact(kind, tight) or (self._exact(kind, full) if hint else [])
            if targets:
                return Found(targets, sure=len(targets) == 1)
        group = self._group(_plain(core), hint)
        if group:
            return Found(group)
        if hint is None:
            targets = self._exact("folder", tight)
            if targets:
                return Found(targets, sure=True)
        if hint in (None, "app"):
            targets = self._starts_with(tight)
            if targets:
                return Found(targets, sure=len(targets) == 1 and len(tight) >= 4)
        if looks_like_file or search_files or hint == "folder":
            targets = self._files(core, only_folders=hint == "folder")
            if targets:
                return Found(targets, sure=len(targets) == 1)
        found = self._similar(tight, hint)
        if not found and hint in (None, "app") and self._look_again_for_apps():
            targets = self._exact("app", tight) or self._starts_with(tight)
            found = Found(targets, sure=len(targets) == 1)
        return found

    @staticmethod
    def _shortcut(shortcut):
        return Target("site", shortcut["name"], shortcut["url"], urllib.parse.urlsplit(shortcut["url"]).hostname or "")

    @staticmethod
    def _address(text):
        url = text if re.match(r"^https?://", text, re.I) else f"https://{text}"
        parts = urllib.parse.urlsplit(url)
        if parts.scheme.lower() not in ("http", "https") or "@" in parts.netloc or not parts.hostname:
            return Found()
        return Found([Target("site", parts.hostname.removeprefix("www."), url, parts.hostname)], sure=True)

    def _exact(self, kind, tight):
        if kind == "app":
            nickname = {_tight(short): full for short, full in APP_NICKNAMES.items()}.get(tight)
            for wanted in filter(None, (tight, nickname and _tight(nickname))):
                full = [app for app in self.apps if _tight(app) == wanted]
                if full:
                    return [self._app(full[0])]
                short = [app for app in self.apps if _short_app_name(app) == wanted]
                if short:
                    return [self._app(app) for app in sorted(short, key=len)[:4]]
        elif kind == "site":
            for entry in SITES:
                if tight in {_tight(entry[0]), *map(_tight, entry[3])}:
                    return [self._site(entry)]
        elif kind == "setting":
            for name, address, words in SETTINGS:
                if tight in {_tight(name), *map(_tight, words)}:
                    return [Target("setting", name, address, "Windows settings")]
        elif kind == "folder":
            for name, path in self.folders.items():
                if tight in (_tight(name), _tight(name).rstrip("s")):
                    return [Target("folder", name, str(path), "folder")]
        return []

    def _group(self, plain, hint=None):
        """'A game' could mean many things, so offer the ones this PC really has."""
        kinds = {"site": ["site"], "app": ["app"], None: ["app", "site", "folder"]}.get(hint, [])
        for words, names in GROUPS.values():
            if plain in words:
                options = []
                for name in names:
                    options += next(filter(None, (self._exact(kind, _tight(name)) for kind in kinds)), [])[:1]
                return options[:4]
        return []

    def _starts_with(self, tight):
        if len(tight) < 3:
            return []
        found = [app for app in self.apps if _tight(app).startswith(tight) or _short_app_name(app).startswith(tight)]
        return [self._app(app) for app in sorted(found, key=len)[:4]]

    def _similar(self, tight, hint):
        """Forgive small spelling mistakes, like 'youtub' or 'calculater'."""
        if len(tight) < 4:
            return Found()
        names = {}
        if hint in (None, "site"):
            for entry in SITES:
                for word in (entry[0], *entry[3]):
                    names.setdefault(_tight(word), self._site(entry))
        if hint in (None, "app"):
            for app in self.apps:
                names.setdefault(_short_app_name(app), self._app(app))
                names.setdefault(_tight(app), self._app(app))
        if hint in (None, "setting"):
            for name, address, _ in SETTINGS:
                names.setdefault(_tight(name), Target("setting", name, address, "Windows settings"))
        targets, best = [], 0
        for close in difflib.get_close_matches(tight, names, n=4, cutoff=0.78):
            best = max(best, difflib.SequenceMatcher(None, tight, close).ratio())
            if names[close] not in targets:
                targets.append(names[close])
        return Found(targets, sure=len(targets) == 1 and best >= 0.86)

    def _files(self, query, only_folders=False, seconds=1.5):
        """Search the user's own folders by name. Newest first when names are equally close."""
        extension = re.search(r"\.([a-z0-9]{1,5})$|\b(pdf|docx?|pptx?|xlsx?|txt)\b", query, re.I)
        extension = (extension[1] or extension[2]).lower() if extension else None
        words = [word for word in _plain(query).split() if word not in SMALL_WORDS and word != extension]
        if not words:
            return []
        roots = list(self.folders.values())
        for name in ("Documents", "Desktop"):          # a second copy next to OneDrive
            extra = Path.home() / name
            if self.folders and extra.is_dir() and extra not in roots:
                roots.append(extra)
        queue, found, stop_at = deque((root, 0) for root in roots), [], time.monotonic() + seconds
        while queue and time.monotonic() < stop_at:
            folder, depth = queue.popleft()
            try:
                entries = list(os.scandir(folder))
            except OSError:
                continue
            for entry in entries:
                is_folder = entry.is_dir(follow_symlinks=False)
                low = entry.name.lower()
                if is_folder and depth < 6 and not low.startswith(".") and low not in SKIP_FOLDERS:
                    queue.append((entry.path, depth + 1))
                if low.startswith((".", "~$")) or (only_folders and not is_folder):
                    continue
                stem, dot_type = os.path.splitext(entry.name)
                if extension and (is_folder or not dot_type.lower().startswith("." + extension)):
                    continue
                name = _plain(entry.name if is_folder else stem)
                if not all(word in name for word in words):
                    continue
                score = 3 if name.split() == words else 2 if name.startswith(" ".join(words)) else 1
                try:
                    changed = entry.stat(follow_symlinks=False).st_mtime
                except OSError:
                    changed = 0
                found.append((score, changed, is_folder, entry.path))
        found.sort(reverse=True)
        if len(found) > 1 and found[0][0] == 3 and found[1][0] < 3:
            found = found[:1]
        return [Target("folder" if is_folder else "file", os.path.basename(path), path,
                       f"in {os.path.basename(os.path.dirname(path))}, changed {time.strftime('%d %b %Y', time.localtime(changed))}")
                for _, changed, is_folder, path in found[:4]]

    # ---- from a sentence to an action ----

    def command(self, message):
        """Handle a clear command such as 'open YouTube'. Returns None if it is not one."""
        text = POLITE_END.sub("", POLITE_START.sub("", message.strip(), count=1), count=1).strip()
        if not text or len(text) > 200:
            return None
        search = self._search_command(text)
        if search:
            return search
        switch = SWITCH.match(text)
        if switch:
            wanted = next(filter(None, switch.groups()))
            setting = self._exact("setting", _tight(re.sub(r"\s+settings?$", "", wanted, flags=re.I)))
            if not setting:
                return None
            result = self.open(setting)
            result.text = f"I can't change that for you, but I opened the {setting[0].name} settings."
            return result
        work = WORK_IN.match(text)
        if work:
            found = self.find(work[1])
            return self.open(found.targets) if found.sure and found.targets[0].kind in ("app", "site") else None
        inbox = INBOX.match(text)
        match = OPEN.match(f"open {inbox[1].replace('-', '')}" if inbox else text)
        if not match:
            return None
        verb, name = (match[1] or "open").lower(), match[3].strip()
        in_browser = IN_BROWSER.search(name)
        name = IN_BROWSER.sub("", name)
        found = self.find(name, search_files=bool(re.search(r"\b(?:file|document|folder)\b", name, re.I)))
        if verb in EVERYDAY_VERBS | TRAVEL_VERBS:
            if not found.sure or (verb in TRAVEL_VERBS and found.targets[0].kind not in ("site", "folder")):
                return None
        if not found:
            return self._several(name)
        if not found.sure:
            return self.ask(found.targets)
        result = self.open(found.targets)
        if in_browser and result.opened and found.targets[0].kind == "site":
            result.text = f"Opening {found.targets[0].name} in your default browser."
        return result

    def _several(self, name):
        """'open YouTube and Spotify'"""
        parts = [part for part in re.split(r"\s*(?:,|&|\+|\band\b)\s*", name, flags=re.I) if part]
        if not 2 <= len(parts) <= 4:
            return None
        found = [self.find(re.sub(r"^(?:open|launch)\s+", "", part, flags=re.I)) for part in parts]
        if not all(match.sure for match in found):
            return None
        return self.open([match.targets[0] for match in found])

    def _search_command(self, text):
        """'search YouTube for lofi', 'play lofi on YouTube', 'google best laptops'"""
        for entry in SITES:
            if not entry[2]:
                continue
            for word in (entry[0], *entry[3]):
                site = re.escape(word)
                match = (re.match(rf"^(?:open|go to)\s+{site}\s+and\s+(?:search|look|find|play|watch)(?:\s+(?:for|up))?\s+(.+)$", text, re.I)
                         or re.match(rf"^(?:search|look|find)(?:\s+(?:on|in|up))?\s+{site}\s+(?:for|about)\s+(.+)$", text, re.I)
                         or re.match(rf"^(?:search(?: for)?|find|play|watch|listen to|look up|google)\s+(.+?)\s+(?:on|in)\s+{site}$", text, re.I))
                if match:
                    query = re.sub(r"^(?:a|an|the|some)\s+", "", match[1].strip(), flags=re.I)
                    if query.lower() in ("it", "that", "this", "them"):
                        return None                    # only the conversation says what "it" is
                    if query.lower() in VAGUE_SEARCHES:
                        return self.open([self._site(entry)])
                    return self._search(entry[0], match[1])
        site = self._exact("site", _tight(text)) if text.lower().startswith("google ") else None
        if site:                                       # "google translate" is a name, not a search
            return self.ask(site)
        match = WEB_SEARCH.match(text)
        return self._search("Google", match[1]) if match else None

    def _search(self, site, query):
        result = self.open([self.search_target(site, query)])
        if result.opened:
            result.text = f"Searching {site} for “{query.strip()}”."
        return result

    @staticmethod
    def search_target(site, query):
        entry = next(entry for entry in SITES if entry[0] == site)
        address = entry[2].format(q=urllib.parse.quote(query.strip(), safe=""))
        return Target("site", f"{entry[0]}: {query.strip()}", address, urllib.parse.urlsplit(address).hostname)

    def open(self, targets):
        """Open every target and say what happened."""
        opened, failed, shown_only = [], [], False
        for target in targets:
            try:
                self._start(target)
                opened.append(target)
                shown_only |= target.kind == "file" and Path(target.where).suffix.lower() in RUNNABLE
            except OSError:
                failed.append(target.name)
        words = {"setting": "{} settings", "folder": "the {} folder"}
        names = " and ".join(words.get(target.kind, "{}").format(target.name).replace("Settings settings", "Settings")
                             for target in opened)
        text = f"Opening {names}." if opened else ""
        if shown_only:
            text = f"{names} is a program, so I showed you its folder and did not run it."
        if failed:
            text = f"{text} Windows could not open {' and '.join(failed)}.".strip()
        return Result(text, opened=opened)

    @staticmethod
    def ask(choices):
        if len(choices) == 1:
            return Result(f"Do you want me to open {choices[0].name}?", choices=choices)
        return Result("Which one do you want to open?", choices=choices)

    def open_by_name(self, name, conversation):
        """Open something the AI named. If that name was never mentioned, check with the user first."""
        found = self.find(name, search_files=True)
        if not found:
            return Result(f"I couldn't find “{name}” on this PC or in my list of websites. "
                          "You can give me its full address, or I can search for it.",
                          choices=[self.search_target("Google", name)])
        said = f" {_plain(conversation)} "
        mentioned = any(f" {_plain(word)} " in said for word in (name, found.targets[0].name) if _plain(word))
        return self.open(found.targets) if found.sure and mentioned else self.ask(found.targets)
