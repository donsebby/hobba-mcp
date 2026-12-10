# hobba-mcp

An MCP server for [Hobba](https://gethobba.app/en/), a to-do app for iPhone,
iPad, Mac and Apple Watch. It lets Claude Code, Claude Desktop or any other
MCP client read and edit your Hobba tasks on a Mac: create, check off, move,
set up whole projects.

One Python file, standard library only. Nothing leaves your Mac: everything
goes through the app on your Mac and syncs to your other devices over your
own iCloud.

**Good to know before you start**

- **macOS only.** The server talks to Hobba on the same Mac: directly
  (Hobba 1.17 or later), or through the Shortcuts command line tool.
- **You need the Hobba app** from the
  [App Store](https://apps.apple.com/app/id6800440853), version 1.1 or
  later. Hobba is a commercial app with a free tier; Pro is a one-time
  purchase. Its source is not public. This script is, under the MIT license.
- **Error messages come from the app and are in German.** Tool names,
  fields and descriptions are English. The app's own command protocol uses
  German words; the script translates in both directions.

## How it works

`hobba-mcp.py` speaks MCP over stdio and hands every tool call to Hobba as
a JSON command. Hobba answers with JSON. There are two ways in:

1. **Direct access** (Hobba 1.17 or later). Hobba listens on `127.0.0.1`,
   never beyond this Mac, and only while you have it turned on. One line of
   JSON in, one line out, in milliseconds. No shortcut needed.
2. **The shortcut** `Hobba-Connector`, with exactly one action that passes
   the command to an App Intent inside Hobba. `shortcuts run` is the only
   way from the command line to an App Intent. The script uses it when
   direct access is off or the app is older.

Nothing writes to the database directly. Every command goes through the same
rules as typing in the app: dates in titles are parsed, repeating tasks
create their next round, and the free tier's limit of three projects applies
here too.

## Setup

1. **Launch Hobba once.** That registers the app's actions with Shortcuts.
2. **Turn on direct access, or create the shortcut.**
   - Hobba 1.17 or later: Settings › Siri & Shortcuts › Connector for Claude
     › **Direct access**. That's all.
   - Older Hobba: Shortcuts app → new shortcut, named exactly
     `Hobba-Connector`, with a single action: "Hobba Connector" (under the
     Hobba actions). Bind its "Command (JSON)" parameter to "Shortcut Input".
3. **Get the script and register it.**

   ```bash
   mkdir -p ~/.hobba
   curl -o ~/.hobba/hobba-mcp.py https://raw.githubusercontent.com/donsebby/hobba-mcp/main/hobba-mcp.py
   claude mcp add -s user hobba -- python3 ~/.hobba/hobba-mcp.py
   ```

   For other MCP clients, the usual configuration works:

   ```json
   {
     "mcpServers": {
       "hobba": {
         "command": "python3",
         "args": ["/Users/YOUR-USER/.hobba/hobba-mcp.py"]
       }
     }
   }
   ```

`python3` ships with the Xcode Command Line Tools (`xcode-select --install`).

### Quick test, without any client

With direct access:

```bash
echo '{"befehl":"snapshot"}' | nc 127.0.0.1 47811
```

With the shortcut:

```bash
echo '{"befehl":"snapshot"}' > /tmp/hobba-in.json
shortcuts run Hobba-Connector -i /tmp/hobba-in.json
```

If JSON with your lists comes back, the bridge is up. (This is the app's raw
protocol, which is German: `befehl` means command. The MCP tools hide it.)

## Tools

| Tool | What it does | Needs Hobba |
| --- | --- | --- |
| `hobba_overview` | Today, Inbox, Upcoming, Someday, plus every project with its sections and tasks; long notes are cut to their start | 1.1 |
| `hobba_get_task` | One task in full, with its whole note and subtasks | 1.1 |
| `hobba_search` | Search titles, notes and subtasks, optionally including completed items | 1.15 |
| `hobba_log` | What was completed in the last few days, plus completed projects | 1.15 |
| `hobba_trash` | What is in the Trash | 1.15 |
| `hobba_add_task` | Create a task; dates in the title are read ("tomorrow 8am", "every Tuesday"); tags from 1.14, subtasks from 1.15 | 1.1 |
| `hobba_complete_task` | Check off a task; repeating tasks create their next round | 1.1 |
| `hobba_reopen_task` | Reopen a completed task | 1.15 |
| `hobba_delete_task` | Move a task to the Trash | 1.15 |
| `hobba_restore` | Bring a task or project back from the Trash | 1.15 |
| `hobba_add_subtasks`, `hobba_complete_subtask`, `hobba_edit_subtask` | Add, check off, rename and remove subtasks | 1.15 |
| `hobba_move_task` | Change project, section, day or "Someday"; from 1.15 also reminder, "This Evening" and repeat | 1.1 |
| `hobba_edit_task` | Change a task's title, note, deadline or tags | 1.9 (deadline 1.11, tags 1.14) |
| `hobba_add_project` | Create a project with sections (board columns) and tasks in one go | 1.9 |
| `hobba_edit_project` | Change a project's name, note or deadline; from 1.15 pin it or move it to an overview section | 1.11 |
| `hobba_complete_project` | Complete or reopen a project | 1.15 |
| `hobba_delete_project` | Move a project and its tasks to the Trash (not shared ones) | 1.15 |
| `hobba_add_overview_section`, `hobba_remove_overview_section` | Add or dissolve sections of the project overview; their projects stay | 1.15 |
| `hobba_add_section` | Add a section or column to a project | 1.1 |
| `hobba_rename_section` | Rename a section | 1.1 |
| `hobba_move_section` | Move a section to another position in its project | 1.11 |
| `hobba_remove_section` | Remove a section; only without open tasks | 1.14 |

Dates are written as `today` or `YYYY-MM-DD`. Dates, times and repeats inside
a title are read by the app in English, German and the language of the
device.

New tools arrive with the script: download it again and restart your client.

## Coming from version 1

Version 1.x of this script, which you may have from gethobba.app, uses German
names for tools and fields. Version 2.0 renames them; what each tool does is
unchanged. After replacing the file, restart your client. If you allow tools
by name in your client's settings, the names there need updating
(`hobba_aufgabe_anlegen` is now `hobba_add_task`, and so on).

## Sharing only part of your tasks

If the client runs on a second Mac, say a work laptop, you can limit what it
sees. In Hobba on that Mac: Settings › Siri & Shortcuts › Connector for
Claude. Choose everything, or one section of the overview such as "Work".
The client then sees only that section's projects, not the Inbox, and
creates new items there. Hobba itself enforces this on every command, and it
applies to that Mac only.

## Limits, on purpose

- **Nothing is deleted for good.** Tasks and projects go to the Trash and
  can be brought back. Emptying the Trash stays a manual step in the app.
- **Sharing and assigning, places, attachments and settings** stay in the
  app.
- **The first call after a restart** can take a few seconds, because the
  script starts Hobba in the background for it.
- **Reminders set through the connector** are scheduled the next time the
  app opens.

## Privacy

The script has no dependencies, and nothing it sends leaves your Mac. With
direct access it connects only to Hobba on `127.0.0.1`. With the shortcut it
writes each command to a temporary file in `/tmp/hobba-connector` (readable
only by your user) and removes it afterwards. What your MCP client does with the task
data it reads is up to that client.

## More

- Guide with pictures: <https://gethobba.app/en/anleitungen/connector.html>
- Home Assistant bridge built on the same shortcut:
  <https://github.com/donsebby/hobba-ha-bridge>
- Raycast extension built on the same direct access:
  <https://github.com/donsebby/hobba-raycast>
- Questions and bug reports: open an issue here, or write to
  support@gethobba.app

Written with the help of Claude.

## License

MIT, see [LICENSE](LICENSE). The license covers this script. It does not
cover the name "Hobba" or the app's logo and icons.
