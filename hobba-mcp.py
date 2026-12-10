#!/usr/bin/env python3
"""hobba-mcp: an MCP server (stdio) for the to-do app Hobba.

The server knows nothing about tasks. It hands every tool call as a JSON
command to Hobba on this Mac. All rules (Trash, tags, repeats, the free
tier's limits) stay inside Hobba; this file is only the wire.

Two ways in:
  - Direct access (Hobba 1.17 or later): one line of JSON to Hobba on
    127.0.0.1, one line back. Fast, no shortcut. Turn it on in Hobba:
    Settings › Siri & Shortcuts › Connector for Claude › Direct access.
  - The shortcut "Hobba-Connector" (`shortcuts run`), with exactly one
    action: the app's connector intent. Used when direct access is off or
    the app is older.

Setup, once:
  1. Install Hobba and launch it once.
  2. Either turn on Direct access (1.17 or later), or create a shortcut
     named "Hobba-Connector" with one action, "Hobba Connector", its
     "Command (JSON)" parameter bound to "Shortcut Input".
  3. claude mcp add -s user hobba -- python3 <path to this file>

Standard library only. Runs with the python3 that ships with macOS.

A note on language: the app's command protocol uses German words for its
commands and fields. This file translates in both directions, so MCP
clients see English names only. The tables are COMMANDS, TO_APP and
FROM_APP below. Error and hint texts are written by the app and arrive
as they are, in German.
"""

import json
import subprocess
import sys
import os
import uuid
import socket
import time

VERSION = "2.2"
SHORTCUT = "Hobba-Connector"
TIMEOUT = 90  # seconds; generous, because the first call launches the app in the background

# Deliberately a fixed folder with relative paths and cwd, and the answer
# over stdout instead of `-o`: from a subprocess, the output-file flag of
# `shortcuts run` writes nothing at all (exit code 0, no file), while
# stdout is reliable.
TMP = "/tmp/hobba-connector"

SETUP_HELP = (
    "Hobba does not answer. Easiest: in Hobba 1.17 or later turn on "
    "Settings › Siri & Shortcuts › Connector for Claude › Direct access. Otherwise: "
    "the shortcut \"Hobba-Connector\" is missing or does not answer. One-time "
    "setup: Shortcuts app → new shortcut named \"Hobba-Connector\" with exactly "
    "one action, \"Hobba Connector\" (from Hobba), its \"Command (JSON)\" "
    "parameter bound to \"Shortcut Input\". Hobba 1.1 or later must be "
    "installed and must have been launched once."
)


class ConnectorError(Exception):
    pass


# Direct access: Hobba listens on 127.0.0.1 only, never beyond this Mac.
# Hobba Demo listens one port up (47812); set HOBBA_PORT=47812 to try it.
PORT = int(os.environ.get("HOBBA_PORT", "47811"))
APP = "HobbaDemo" if PORT == 47812 else "Hobba"


def ask_direct(command: dict):
    """Asks Hobba over direct access. None if nobody is listening: Hobba is
    not running, older than 1.17, or Direct access is off."""
    payload = (json.dumps(command, ensure_ascii=False) + "\n").encode("utf-8")
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=2) as conn:
            conn.settimeout(TIMEOUT)
            conn.sendall(payload)
            chunks = []
            while True:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
    except OSError:
        return None
    answer = b"".join(chunks).decode("utf-8").strip()
    return answer or None


def ask_hobba(command: dict) -> str:
    """Direct access first. If Hobba is not running, start it in the
    background once and wait briefly. Otherwise the shortcut, as before."""
    answer = ask_direct(command)
    if answer is not None:
        return answer
    running = subprocess.run(["pgrep", "-f", f"{APP}.app/Contents/MacOS/{APP}$"],
                             capture_output=True).returncode == 0
    if not running:
        subprocess.run(["open", "-g", "-a", APP], capture_output=True)
        for _ in range(20):
            time.sleep(0.4)
            answer = ask_direct(command)
            if answer is not None:
                return answer
    # The shortcut always reaches the real Hobba. Whoever picked another
    # port on purpose (the demo) must never end up there.
    if PORT != 47811:
        raise ConnectorError(
            f"Nothing answers on port {PORT}. Is the app running, with "
            "Direct access turned on (Settings › Siri & Shortcuts › Connector for Claude)?")
    return run_shortcut(command)


def run_shortcut(command: dict) -> str:
    """Hands one command to the shortcut and returns its answer."""
    payload = json.dumps(command, ensure_ascii=False)
    # Readable by the current user only: the file carries task texts, and
    # every local account can see /tmp.
    os.makedirs(TMP, mode=0o700, exist_ok=True)
    os.chmod(TMP, 0o700)
    in_name = uuid.uuid4().hex + ".json"
    in_path = os.path.join(TMP, in_name)
    try:
        with os.fdopen(os.open(in_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                       "w", encoding="utf-8") as handle:
            handle.write(payload)
        try:
            result = subprocess.run(
                ["shortcuts", "run", SHORTCUT, "-i", in_name],
                capture_output=True, text=True, timeout=TIMEOUT, cwd=TMP,
            )
        except FileNotFoundError:
            raise ConnectorError("`shortcuts` not found. It exists only on macOS.")
        except subprocess.TimeoutExpired:
            raise ConnectorError(
                f"The shortcut did not answer within {TIMEOUT} s. "
                "Is the Shortcuts app waiting on a question or a dialog?"
            )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            raise ConnectorError(f"{SETUP_HELP}\n\nSystem message: {detail}" if detail
                                 else SETUP_HELP)
        answer = result.stdout.strip()
        if not answer:
            raise ConnectorError(
                "The shortcut ran but returned nothing. Does it really consist of "
                "exactly the one action \"Hobba Connector\", with its parameter "
                "bound to \"Shortcut Input\"?"
            )
        return answer
    finally:
        try:
            os.remove(in_path)
        except OSError:
            pass


# --- Tools -----------------------------------------------------------------

def schema(properties: dict, required: list) -> dict:
    return {"type": "object", "properties": properties, "required": required}

ID = {"type": "string", "description": "UUID from hobba_overview"}
DAY = {"type": "string", "description": "\"today\" or \"YYYY-MM-DD\""}
DEADLINE = {"type": "string",
            "description": "\"today\", \"YYYY-MM-DD\", or empty to remove it"}
TAGS = {"type": "array", "items": {"type": "string"},
        "description": "Tags, e.g. [\"Work\", \"Home\"] (Hobba 1.14 or later)"}
SUBTASKS = {"type": "array", "items": {"type": "string"},
            "description": "Subtask titles in their order (Hobba 1.15 or later)"}
# An older app answers a newer command with "unknown command" and skips
# fields it does not know.
V115 = "Needs Hobba 1.15."

TOOLS = [
    {
        "name": "hobba_overview",
        "description": (
            "Everything open, the way Hobba shows it: the lists Today, Inbox, "
            "Upcoming and Someday, and every open project with its sections "
            "and tasks (with the UUIDs the other tools need; from Hobba 1.15 "
            "also the subtasks). \"overview_sections\" lists the sections of "
            "the project overview with their UUIDs; each task carries "
            "\"evening\" and \"repeat\" (the rule in words). Completed items "
            "are in hobba_log, deleted ones in hobba_trash. Projects with "
            "\"shopping_list\": true are shopping lists; \"read_only\": true "
            "means shared for reading only, and Hobba refuses every write "
            "there. \"tags\" lists the existing tags. If \"overview_section\" "
            "appears at the top level, this connector is limited to that one "
            "section (and does not see the Inbox). Long notes are cut to their "
            "start here (\"note_cut\": true); hobba_get_task gives one task in "
            "full, or pass full_notes=true for everything."
        ),
        "inputSchema": schema({
            "full_notes": {"type": "boolean", "description": "default false: long notes are cut"},
        }, []),
    },
    {
        "name": "hobba_get_task",
        "description": (
            "One open task in full: its whole note, subtasks, day, reminder, "
            "deadline, tags. Use it when hobba_overview shows \"note_cut\": true."
        ),
        "inputSchema": schema({"id": ID}, ["id"]),
    },
    {
        "name": "hobba_search",
        "description": (
            "Searches titles, notes and subtasks (case-insensitive), and "
            "project names. Open items only by default; include_completed=true "
            "adds the log. At most 50 hits. " + V115
        ),
        "inputSchema": schema({
            "text": {"type": "string"},
            "include_completed": {"type": "boolean"},
        }, ["text"]),
    },
    {
        "name": "hobba_log",
        "description": (
            "What was completed in the last `days` days (default 7, at most "
            "365), newest first, with the time; plus completed projects. " + V115
        ),
        "inputSchema": schema({"days": {"type": "integer", "minimum": 1, "maximum": 365}}, []),
    },
    {
        "name": "hobba_trash",
        "description": (
            "What is in the Trash, newest first: tasks and projects with the "
            "UUID for hobba_restore. Tasks of a deleted project come back "
            "with it and are not listed on their own. " + V115
        ),
        "inputSchema": schema({}, []),
    },
    {
        "name": "hobba_add_task",
        "description": (
            "Creates a task. The text may contain date, time, deadline and "
            "repeat in plain words (\"Buy milk tomorrow 8am\", \"Report by "
            "Friday\", \"Trash every Tuesday\"); Hobba reads that itself, in "
            "English, German and the language of the device. Without "
            "project_id the task lands in the Inbox. In a shopping list "
            "nothing is read from the text, and if the entry is already "
            "there, Hobba merges instead of adding a duplicate. tags: names "
            "as in hobba_overview (with or without @/#, any case); existing "
            "ones are matched, only unknown ones are created. subtasks: "
            "steps to create along with the task (not in shopping lists)."
        ),
        "inputSchema": schema({
            "text": {"type": "string", "description": "Title, may contain dates and times"},
            "project_id": ID,
            "section_id": ID,
            "note": {"type": "string"},
            "day": DAY,
            "tags": TAGS,
            "subtasks": SUBTASKS,
        }, ["text"]),
    },
    {
        "name": "hobba_complete_task",
        "description": "Checks off a task. A repeating task creates its next round.",
        "inputSchema": schema({"id": ID}, ["id"]),
    },
    {
        "name": "hobba_reopen_task",
        "description": (
            "Reopens a completed task (UUID from hobba_log or hobba_search). "
            "If checking off a repeating task had already created the next "
            "round, Hobba takes that round back so nothing is doubled. " + V115
        ),
        "inputSchema": schema({"id": ID}, ["id"]),
    },
    {
        "name": "hobba_delete_task",
        "description": (
            "Moves a task to the Trash (like deleting in the app). The "
            "connector never deletes for good; hobba_restore brings it back. " + V115
        ),
        "inputSchema": schema({"id": ID}, ["id"]),
    },
    {
        "name": "hobba_restore",
        "description": (
            "Brings a task or a project back from the Trash (UUID from "
            "hobba_trash). If the task's project is in the Trash itself, the "
            "task goes to the Inbox. " + V115
        ),
        "inputSchema": schema({"id": {"type": "string", "description": "UUID from hobba_trash"}},
                              ["id"]),
    },
    {
        "name": "hobba_add_subtasks",
        "description": (
            "Appends subtasks (steps) to an existing task, after the ones "
            "already there. The answer lists all subtasks with their UUIDs. "
            + V115
        ),
        "inputSchema": schema({"id": ID, "subtasks": SUBTASKS}, ["id", "subtasks"]),
    },
    {
        "name": "hobba_complete_subtask",
        "description": (
            "Checks off a subtask (done=false reopens it). Its UUID is in the "
            "answer of hobba_overview under \"subtasks\". The task itself "
            "stays open. " + V115
        ),
        "inputSchema": schema({
            "id": {"type": "string", "description": "UUID of the subtask"},
            "done": {"type": "boolean", "description": "default true"},
        }, ["id"]),
    },
    {
        "name": "hobba_edit_subtask",
        "description": "Renames a subtask (title) or removes it (delete=true). " + V115,
        "inputSchema": schema({
            "id": {"type": "string", "description": "UUID of the subtask"},
            "title": {"type": "string"},
            "delete": {"type": "boolean"},
        }, ["id"]),
    },
    {
        "name": "hobba_move_task",
        "description": (
            "Moves or reschedules a task. Only the fields you pass take "
            "effect: project_id (or inbox=true for the Inbox), section_id, "
            "day (\"today\", \"YYYY-MM-DD\" or \"none\"), someday. Also "
            "reminder (\"HH:MM\" on the task's day, today if it has none; "
            "\"YYYY-MM-DD HH:MM\"; empty removes it), evening (the \"This "
            "Evening\" part of Today) and repeat in words (\"daily\", \"every "
            "Tuesday\", \"every 2 weeks\"; empty or \"none\" ends it). The "
            "three time fields: " + V115
        ),
        "inputSchema": schema({
            "id": ID,
            "project_id": ID,
            "inbox": {"type": "boolean", "description": "true = out of the project, into the Inbox"},
            "section_id": ID,
            "day": {"type": "string", "description": "\"today\", \"YYYY-MM-DD\" or \"none\""},
            "someday": {"type": "boolean"},
            "reminder": {"type": "string",
                         "description": "\"HH:MM\", \"YYYY-MM-DD HH:MM\", or empty to remove it"},
            "evening": {"type": "boolean"},
            "repeat": {"type": "string",
                       "description": "e.g. \"every Monday\", \"monthly\"; empty = none"},
        }, ["id"]),
    },
    {
        "name": "hobba_edit_task",
        "description": (
            "Changes a task's title, note and/or deadline. Only the fields "
            "you pass take effect. The title is taken literally (no date is "
            "read from it here); an empty note or deadline clears it. The "
            "deadline needs Hobba 1.11. tags replaces the task's own tags "
            "(tags inherited from the project stay); that needs Hobba 1.14."
        ),
        "inputSchema": schema({
            "id": ID,
            "title": {"type": "string"},
            "note": {"type": "string", "description": "replaces the note; empty = none"},
            "deadline": DEADLINE,
            "tags": TAGS,
        }, ["id"]),
    },
    {
        "name": "hobba_add_project",
        "description": (
            "Creates a project, if you like with sections and tasks in one go "
            "(sections are also the board's columns). If the name already "
            "exists, the existing project is filled further. overview_section "
            "= a section of the project overview (e.g. \"Work\"), only if it "
            "exists. deadline = when the whole project has to be finished; "
            "empty removes it."
        ),
        "inputSchema": schema({
            "name": {"type": "string"},
            "overview_section": {"type": "string"},
            "deadline": DEADLINE,
            "tasks": {
                "type": "array",
                "items": schema({
                    "title": {"type": "string"},
                    "section": {"type": "string",
                                "description": "Section/column name, created if needed"},
                    "note": {"type": "string"},
                    "day": DAY,
                }, ["title"]),
            },
        }, ["name"]),
    },
    {
        "name": "hobba_edit_project",
        "description": (
            "Changes a project's name, note and/or deadline. Only the fields "
            "you pass take effect; an empty note or deadline clears it. "
            "Needs Hobba 1.11. favorite pins or unpins it; overview_section "
            "puts it into a section of the project overview (name; empty = "
            "none; a favorite is unpinned by that). favorite and "
            "overview_section: " + V115
        ),
        "inputSchema": schema({
            "id": ID,
            "name": {"type": "string"},
            "note": {"type": "string", "description": "replaces the note; empty = none"},
            "deadline": DEADLINE,
            "favorite": {"type": "boolean"},
            "overview_section": {"type": "string",
                                 "description": "Name of a section of the overview; empty = none"},
        }, ["id"]),
    },
    {
        "name": "hobba_complete_project",
        "description": (
            "Completes a project and checks off its open tasks with it. "
            "done=false reopens it, together with the tasks that went along "
            "when it was completed (UUIDs of completed projects: hobba_log). "
            + V115
        ),
        "inputSchema": schema({"id": ID, "done": {"type": "boolean", "description": "default true"}},
                              ["id"]),
    },
    {
        "name": "hobba_delete_project",
        "description": (
            "Moves a project and its tasks to the Trash; hobba_restore brings "
            "both back. Hobba refuses shared projects; those are deleted or "
            "left in the app. " + V115
        ),
        "inputSchema": schema({"id": ID}, ["id"]),
    },
    {
        "name": "hobba_add_overview_section",
        "description": (
            "Creates a section of the project overview (e.g. \"Work\", "
            "\"Home\"). If it exists, the existing one is returned. Rename it "
            "with hobba_rename_section and the UUID from \"overview_sections\". "
            + V115
        ),
        "inputSchema": schema({"name": {"type": "string"}}, ["name"]),
    },
    {
        "name": "hobba_remove_overview_section",
        "description": (
            "Dissolves a section of the project overview. Its projects stay "
            "and are without a section afterwards. " + V115
        ),
        "inputSchema": schema({"id": ID}, ["id"]),
    },
    {
        "name": "hobba_add_section",
        "description": "Adds a section (= board column) to a project.",
        "inputSchema": schema({"project_id": ID, "name": {"type": "string"}},
                              ["project_id", "name"]),
    },
    {
        "name": "hobba_rename_section",
        "description": "Renames a section.",
        "inputSchema": schema({"id": ID, "name": {"type": "string"}}, ["id", "name"]),
    },
    {
        "name": "hobba_move_section",
        "description": (
            "Puts a section (= board column) at another place in its project: "
            "position 1 = first, larger than the number of columns = last. "
            "Separators travel with their column. Answers with the new "
            "order. Needs Hobba 1.11."
        ),
        "inputSchema": schema({"id": ID, "position": {"type": "integer", "minimum": 1}},
                              ["id", "position"]),
    },
    {
        "name": "hobba_remove_section",
        "description": (
            "Removes a section (= board column) with its separators. Only "
            "without open tasks; otherwise Hobba refuses and names the "
            "count. Completed tasks stay in the project (without a section) "
            "and in the log. Separators alone can only be removed in the "
            "app. Needs Hobba 1.14."
        ),
        "inputSchema": schema({"id": ID}, ["id"]),
    },
]


# --- Translation -----------------------------------------------------------
# The app's command protocol is German. Everything German in this file is in
# the tables of this section.

# Tool name → the app's command.
COMMANDS = {
    "hobba_overview": "snapshot",
    "hobba_search": "suchen",
    "hobba_log": "protokoll",
    "hobba_trash": "papierkorb",
    "hobba_add_task": "aufgabe_anlegen",
    "hobba_complete_task": "aufgabe_erledigen",
    "hobba_reopen_task": "aufgabe_wiedereroeffnen",
    "hobba_delete_task": "aufgabe_loeschen",
    "hobba_restore": "wiederherstellen",
    "hobba_add_subtasks": "unteraufgaben_anlegen",
    "hobba_complete_subtask": "unteraufgabe_erledigen",
    "hobba_edit_subtask": "unteraufgabe_aendern",
    "hobba_move_task": "aufgabe_verschieben",
    "hobba_edit_task": "aufgabe_aendern",
    "hobba_add_project": "projekt_anlegen",
    "hobba_edit_project": "projekt_aendern",
    "hobba_complete_project": "projekt_abschliessen",
    "hobba_delete_project": "projekt_loeschen",
    "hobba_add_overview_section": "bereich_anlegen",
    "hobba_remove_overview_section": "bereich_entfernen",
    "hobba_add_section": "abschnitt_anlegen",
    "hobba_rename_section": "abschnitt_umbenennen",
    "hobba_move_section": "abschnitt_verschieben",
    "hobba_remove_section": "abschnitt_entfernen",
}

# Fields that only Hobba 1.15 knows. If one is present, the command goes
# out under a second name: an older app then answers "unknown command"
# instead of silently skipping the fields and saying "ok".
NEWER_FIELDS = {
    "aufgabe_verschieben": ("aufgabe_planen", ("erinnerung", "abends", "wiederholung")),
    "projekt_aendern": ("projekt_einordnen", ("favorit", "bereich")),
}

# Argument name → the app's field name. Names that are the same in both
# languages (id, text, name, tags, deadline, position) are not listed.
TO_APP = {
    "project_id": "projekt_id",
    "section_id": "abschnitt_id",
    "note": "notiz",
    "day": "tag",
    "subtasks": "unteraufgaben",
    "include_completed": "mit_erledigten",
    "days": "tage",
    "done": "erledigt",
    "title": "titel",
    "delete": "loeschen",
    "inbox": "eingang",
    "someday": "irgendwann",
    "reminder": "erinnerung",
    "evening": "abends",
    "repeat": "wiederholung",
    "overview_section": "bereich",
    "tasks": "aufgaben",
    "section": "abschnitt",
    "favorite": "favorit",
}

# The app's field name → the name the client sees.
FROM_APP = {
    "abends": "evening",
    "abschnitt": "section",
    "abschnitt_id": "section_id",
    "abschnitte": "sections",
    "art": "kind",
    "aufgabe": "task",
    "aufgaben": "tasks",
    "aufgaben_angelegt": "tasks_created",
    "bereich": "overview_section",
    "bereiche": "overview_sections",
    "bestand": "existed",
    "demnaechst": "upcoming",
    "eingang": "inbox",
    "einkaufsliste": "shopping_list",
    "eintraege": "entries",
    "erinnerung": "reminder",
    "erledigt": "done",
    "erledigt_am": "completed_at",
    "erledigte_ohne_abschnitt": "completed_without_section",
    "favorit": "favorite",
    "fehler": "error",
    "geloescht": "deleted",
    "geloescht_am": "deleted_at",
    "heute": "today",
    "hinweis": "hint",
    "irgendwann": "someday",
    "listen": "lists",
    "notiz": "note",
    "nur_lesen": "read_only",
    "projekt": "project",
    "projekt_id": "project_id",
    "projekt_im_papierkorb": "project_in_trash",
    "projekte": "projects",
    "projekte_abgeschlossen": "completed_projects",
    "projekte_ohne_bereich": "projects_without_overview_section",
    "spalten": "columns",
    "tag": "day",
    "tage": "days",
    "titel": "title",
    "trenner": "separator",
    "unteraufgaben": "subtasks",
    "wiederholt": "repeats",
    "wiederholung": "repeat",
}

# Fixed words the app expects or returns as values, by (German) field.
DAY_WORDS = {"tag": {"today": "heute", "none": "keiner"},
             "deadline": {"today": "heute"}}
KINDS = {"aufgabe": "task", "projekt": "project"}


def to_app(value):
    """Renames argument keys (also in the tasks of hobba_add_project) and
    the fixed words of the day fields. Texts are never touched."""
    if isinstance(value, list):
        return [to_app(item) for item in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for key, item in value.items():
        key = TO_APP.get(key, key)
        if key in DAY_WORDS and isinstance(item, str):
            item = DAY_WORDS[key].get(item.strip().lower(), item)
        out[key] = to_app(item)
    return out


def from_app(value):
    """Renames the keys of an answer. Values stay as they are, except the
    kind of a Trash entry. The app never uses user data as a key."""
    if isinstance(value, list):
        return [from_app(item) for item in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for key, item in value.items():
        if key == "art" and isinstance(item, str):
            item = KINDS.get(item, item)
        out[FROM_APP.get(key, key)] = from_app(item)
    return out


def call_tool(name: str, arguments: dict) -> str:
    """Sends one tool call to the app and returns its raw answer."""
    command_name = COMMANDS.get(name)
    if command_name is None:
        raise ConnectorError(f"Unknown tool: {name}")
    command = to_app(dict(arguments or {}))
    if command_name in NEWER_FIELDS:
        second_name, fields = NEWER_FIELDS[command_name]
        if any(command.get(field) is not None for field in fields):
            command_name = second_name
    # The command last: an argument called "befehl" must not redirect the tool.
    command["befehl"] = command_name
    return ask_hobba(command)


NOTE_PREVIEW = 160  # characters of a note the overview keeps


def cut_notes(value):
    """Cuts long notes in an answer from the app (German keys), in place."""
    if isinstance(value, dict):
        note = value.get("notiz")
        if isinstance(note, str) and len(note) > NOTE_PREVIEW:
            value["notiz"] = note[:NOTE_PREVIEW].rstrip() + "…"
            value["note_cut"] = True
        for item in value.values():
            cut_notes(item)
    elif isinstance(value, list):
        for item in value:
            cut_notes(item)


def find_task(value, task_id):
    """The task with this id anywhere in a snapshot, or None."""
    if isinstance(value, dict):
        if value.get("id") == task_id and "titel" in value:
            return value
        for item in value.values():
            found = find_task(item, task_id)
            if found is not None:
                return found
    elif isinstance(value, list):
        for item in value:
            found = find_task(item, task_id)
            if found is not None:
                return found
    return None


def run_tool(name: str, arguments: dict) -> str:
    """call_tool, plus what the script adds on its own: shorter notes in
    the overview (they cost the client's context on every question) and
    hobba_get_task, which picks one task out of the full overview. Both
    work with every version of the app and keep its area limit."""
    arguments = dict(arguments or {})
    if name == "hobba_get_task":
        task_id = str(arguments.get("id", ""))
        answer = call_tool("hobba_overview", {})
        try:
            parsed = json.loads(answer)
        except json.JSONDecodeError:
            return answer
        if not isinstance(parsed, dict) or "fehler" in parsed:
            return answer
        task = find_task(parsed, task_id)
        if task is None:
            return json.dumps({"fehler": "Keine offene Aufgabe mit dieser ID. "
                                         "Erledigte stehen in hobba_log."}, ensure_ascii=False)
        return json.dumps({"ok": True, "aufgabe": task}, ensure_ascii=False)
    if name == "hobba_overview":
        full = bool(arguments.pop("full_notes", False))
        answer = call_tool(name, arguments)
        if full:
            return answer
        try:
            parsed = json.loads(answer)
        except json.JSONDecodeError:
            return answer
        cut_notes(parsed)
        return json.dumps(parsed, ensure_ascii=False)
    return call_tool(name, arguments)


def translate_answer(answer: str):
    """The answer with English keys, and whether the app reported an error.
    Anything that is not a JSON object goes through unchanged."""
    try:
        parsed = json.loads(answer)
    except json.JSONDecodeError:
        return answer, False
    if not isinstance(parsed, dict):
        return answer, False
    is_error = "fehler" in parsed
    return json.dumps(from_app(parsed), ensure_ascii=False), is_error


# --- MCP (stdio, JSON-RPC, one message per line) ---------------------------

def reply(request_id, result=None, error=None):
    message = {"jsonrpc": "2.0", "id": request_id}
    if error is not None:
        message["error"] = error
    else:
        message["result"] = result
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(request, dict):
            continue
        method = request.get("method", "")
        request_id = request.get("id")
        params = request.get("params") or {}

        if method == "initialize":
            reply(request_id, {
                "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "hobba", "version": VERSION},
            })
        elif method == "tools/list":
            reply(request_id, {"tools": TOOLS})
        elif method == "tools/call":
            try:
                answer = run_tool(params.get("name", ""), params.get("arguments") or {})
                text, is_error = translate_answer(answer)
                reply(request_id, {
                    "content": [{"type": "text", "text": text}],
                    "isError": is_error,
                })
            except ConnectorError as exc:
                reply(request_id, {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                })
            except Exception as exc:
                # Anything else (file system, decoding) would end the loop,
                # and the server would stay dead until the client restarts it.
                reply(request_id, {
                    "content": [{"type": "text", "text": f"Internal error: {exc!r}"}],
                    "isError": True,
                })
        elif method == "ping":
            reply(request_id, {})
        elif request_id is not None:
            reply(request_id, error={"code": -32601, "message": f"Unknown method: {method}"})
        # Notifications (without an id) need no reply.


if __name__ == "__main__":
    main()
