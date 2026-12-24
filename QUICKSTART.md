# Use Rosetta with DeepSeek Harness

Rosetta lets an agent edit a Typst, SystemVerilog, PRQL or Nushell file through
a LaTeX, Verilog, SQL or Bash view. The file on disk remains in its original
format. The agent uses the `ros_*` tools; the Harness panel shows the two views
and lets you preview, deliver or release a session.

## Set up on Windows

Install Python 3.10+, DeepSeek Harness, and Node.js with `pnpm` on `PATH`.
[uv](https://docs.astral.sh/uv/getting-started/installation/) is recommended
for the Python install. The first install needs network access to GitHub and
PyPI.

Copy the repository clone URL from its GitHub page. Close DeepSeek Harness,
open PowerShell in the project directory you want Rosetta to manage, and run:

```powershell
$RepositoryUrl = '<repository-clone-url>' # replace with the URL from the repository page
$RepositoryDir = Join-Path $env:LOCALAPPDATA 'Rosetta\Source'
$ProjectDir = (Get-Location).Path
New-Item -ItemType Directory -Force (Split-Path $RepositoryDir) | Out-Null
git clone $RepositoryUrl $RepositoryDir
& (Join-Path $RepositoryDir 'install.ps1') -Workspace $ProjectDir
```

The source checkout stays in your user-level tools directory, outside the
project being managed. If the source directory already exists, skip `git clone`
and use the update commands below. For later updates, open PowerShell in the
project directory and run:

```powershell
$RepositoryDir = Join-Path $env:LOCALAPPDATA 'Rosetta\Source'
$ProjectDir = (Get-Location).Path
git -C $RepositoryDir pull
& (Join-Path $RepositoryDir 'install.ps1') -Workspace $ProjectDir
```

This creates a dedicated Python environment under `%LOCALAPPDATA%\Rosetta\Harness`, writes the stable
`plugin-current` bundle, registers that bundle in the active DeepSeek Harness
desktop profile, and updates the profile lockfile. It backs up the profile's
`package.json` and `pnpm-lock.yaml` under
`.plugin-manager\rosetta-install-backup-*` before changing them. It does not
restart Harness.

Restart Harness, open a chat in the configured project, and ask the agent to
run `ros_doctor`; check that the tool pair you need is available.

If the repository is private, authenticate Git before cloning. If you run the
installer from within the project to manage, you may omit `-Workspace`.

Useful options:

```powershell
# Choose one or more project roots.
$RepositoryDir = Join-Path $env:LOCALAPPDATA 'Rosetta\Source'
$ProjectDir = (Get-Location).Path
& (Join-Path $RepositoryDir 'install.ps1') -Workspace @(
    (Join-Path $ProjectDir 'project-a'),
    (Join-Path $ProjectDir 'project-b')
)

# Record converter binaries that are not on PATH.
& (Join-Path $RepositoryDir 'install.ps1') -Workspace $ProjectDir `
    -Sv2vPath (Join-Path $ProjectDir 'tools\sv2v.exe') `
    -TypstPath (Join-Path $ProjectDir 'tools\typst.exe')

# Use a specific pip index or an offline/warmed cache.
& (Join-Path $RepositoryDir 'install.ps1') -Workspace $ProjectDir `
    -PipArgs '--index-url https://pypi.org/simple --timeout 15 --retries 0'

# Refresh the bundle without reinstalling Python, after changing workspace or converter settings.
& (Join-Path $RepositoryDir 'install.ps1') -Workspace $ProjectDir -SkipPackageInstall

# Print the bundle path and use the in-app plugin manager instead of editing the profile.
& (Join-Path $RepositoryDir 'install.ps1') -Workspace $ProjectDir -NoProfileInstall
```

If pip stalls, install uv, reopen PowerShell so `uv` is on `PATH`, and rerun
the installer. Setup uses uv when it is available and pip otherwise.

By default, setup records the current PowerShell directory as an initial
workspace. Choose the narrowest project directory you intend the agent to edit;
configured roots remain available to the plugin and Studio. In Harness, the
plugin also adopts the working directory supplied by the current chat when the
agent opens or creates a Rosetta artifact or project, so you do not need to rerun
setup for each new Harness workspace. Paths outside the configured roots and
the current chat's workspace are still refused. Using a parent directory as an
initial root makes its child projects reachable too.

If `<project-directory>/.rosetta/.gitignore` does not exist, setup creates it to
keep local session, activity, and recovery data out of Git. An existing ignore
file is preserved. When Harness adopts another chat workspace, it creates the
same ignore file if needed, without replacing an existing file; a linked
`.rosetta` directory is not followed. Check existing ignore rules before
publishing a workspace.
Ignore rules do not untrack files already committed; check
`git ls-files -- .rosetta` before publishing an existing workspace.

On later updates, run the installer again and restart Harness. The bundle path
is stable (`plugin-current`), so it overwrites the bundle in place instead of
creating a second one.

## Register the plugin manually

The installer already edits the active profile. Use this fallback only when
you passed `-NoProfileInstall`, when the profile lives outside the default
`%USERPROFILE%\.dsh\profiles\desktop`, or when you want the plugin manager to
own the registration.

`integrations\deepseek_harness\setup.ps1` creates the Python environment and
bundle and prints the bundle path, but deliberately leaves the Harness profile
alone:

```powershell
$Setup = '.\integrations\deepseek_harness\setup.ps1'
& $Setup -Workspace '.'
```

Then install the printed directory as a local bundle, enable it if needed, and
restart Harness:

```text
plugin_manager { action: "install_bundle", target: "<printed plugin-current path>" }
```

The repository root also declares the bundle, but installing the JavaScript
half alone is insufficient; run setup first so the Python environment and
`plugin-current` bridge exist.

If only the workspace or a converter changed and you do not want to contact
PyPI, run setup with `-SkipPackageInstall`. It verifies that the installed
Python package matches the repository source byte for byte before refreshing
the bundle. If the Python source changed, use the normal setup command
instead.

## Install converters

The plugin needs the external converter for the pair you plan to use:

| Target file | Familiar view | External tool |
|---|---|---|
| `.typ` | LaTeX | [Typst](https://github.com/typst/typst/releases) for validation; [Tylax `t2l`](https://github.com/scipenai/tylax) for whole-document projection and [Pandoc](https://github.com/jgm/pandoc/releases) for recognized list fragments. Install both for the documented broader coverage; without either backend, only the built-in subset is available. |
| `.sv` | Verilog | [sv2v](https://github.com/zachjs/sv2v/releases) |
| `.prql` | SQL | Python dependencies installed by the setup script |
| `.nu` | Bash | [Nushell](https://github.com/nushell/nushell/releases) for validation; this adapter covers a limited syntax subset |

Put installed commands on `PATH` before running setup. For converters outside
`PATH`, pass their executable paths directly; explicit paths are validated and
saved in the local plugin config:

```powershell
& $Setup -Workspace '.' -Sv2vPath '.\tools\sv2v.exe' -TypstPath '.\tools\typst.exe'
```

Available options are `-T2lPath`, `-PandocPath`, `-Sv2vPath`, `-TypstPath`, and
`-NushellPath`. Explicit arguments override `PATH` and previously saved paths.
The script reports which converters it found or configured. The plugin's
`ros_doctor` tool reports readiness after restart. If you install a converter
later, run setup with `-SkipPackageInstall` and restart Harness; the stable
bundle is updated in place and no new plugin installation is needed.

Rosetta stores local sessions, activity, and restore copies under the workspace's
`.rosetta/` directory; these records can contain artifact text. Keep that
directory out of public repositories when the project is private or sensitive.
DeepSeek Harness separately handles the prompts and tool results sent to its
service.

## Edit a file

Start a chat in the project directory by sending the request; Harness does not
mount the Rosetta panel on an unsent new-chat screen. The plugin adds that
chat's workspace when the agent first opens or creates a Rosetta artifact.

Ask the Harness agent, for example: "Use Rosetta to change the heading in
`docs/report.typ` while preserving its Typst-only blocks." The plugin's prompt
guidance directs the agent to open the file with `ros_open_artifact`, edit the
familiar view and create a delivery preview. The status panel below the chat
shows the active file. Expand it to see the views and the **Preview**,
**Deliver** and **Release** buttons. Preview does not change the file. Clicking
**Deliver** opens an in-panel confirmation with the target-file diff; the file is
written only after you click **Confirm delivery**. The diff shows textual changes
and does not verify that the requested behavior is correct. The agent cannot
commit from a model-supplied confirmation flag. Release discards any pending view
edit and lets ordinary file tools write the target again.

## Open a multi-file project

Choose the target pair in Studio and open a target source file, or ask the
Harness agent to use `ros_open_project` on one. LaTeX/Typst projects discover
static `\input`, `\include`, `\import`, `\subimport`, and Typst `#include`
children. For Verilog/SystemVerilog, PRQL/SQL, and experimental Bash/Nushell,
Rosetta projects matching target source files below the selected file's folder
individually and carries other resources through unchanged. It opens a separate
familiar-view workspace, where the agent can read and edit source files with
`ros_project_files`, `ros_project_read`, and `ros_project_write`. The original
project remains unchanged until you preview the whole project and click
**Deliver project** in the Harness status strip. The confirmation shows
per-file changes and before/after text; delivery is refused if source files
changed outside Rosetta after the project was opened.

Common local credential files (for example `.env`, `.envrc`, private keys,
cloud credentials, and files under credential directories) are omitted from
Rosetta's project view and listed as excluded. This is a convenience safeguard,
not system-wide access control: Harness-native read/search tools, shell
commands, and external applications remain outside Rosetta's control. Use the
Rosetta project tools to inspect files during an open project session.

LaTeX/Typst project mode supports statically discoverable LaTeX `\input`,
`\include`, `\import`, and `\subimport` references and Typst `#include`
graphs, along with supported graphics and bibliography resources. In the other
pairs, files are converted independently: the project session is not a build
system and does not resolve cross-file symbols. SV include directives,
package dependency ordering, or dynamic shell imports may therefore be refused
by the converter. Dynamic LaTeX/Typst file paths, cycles, and references
escaping the project root are refused. The built-in Typst `#import math`
directive is preserved; local and package module imports are refused. It is not a complete
build-system importer, so multi-file projects
that rely on dynamic macros, custom classes, generated inputs, or unsupported
resource conventions may need to be simplified or handled with the single-file
workflow. `ros_close_project` releases the session while leaving its familiar
view files in the local `.rosetta` session directory.

In Rosetta Studio, choose **Open multi-file project…** to start a local project
session for the selected pair. Choose **Resume project session…** and its
`session.json` to reopen a Harness-managed or previously opened project view.

An idle session releases its live file protection after about 30 minutes, but a
dirty draft is not deleted by cleanup. The panel says "idle — write fence
released, draft kept"; the draft remains in the session store so you can inspect
or resume it. If the target changed on disk, Rosetta refuses to overwrite it.
Reopen the target to incorporate the new version.

## Watch the editing steps in Rosetta Studio

After setup, launch Studio from PowerShell:

```powershell
& (Join-Path $env:LOCALAPPDATA 'Rosetta\Harness\venv\Scripts\rosetta-studio.exe')
```

Click **Select workspace**, choose the same project directory configured in
the plugin, then open **Agent activity**. If you opened a target file in Studio,
it also looks for the workspace activity log automatically. The Studio editors
are for manual conversion; the Harness panel is the agent editing workflow.
By default, the activity log contains step metadata, not document snapshots, so
the timeline can show actions while its text panes remain empty. The Harness
panel still shows the current views. To record snapshots in Studio, set
`activityMode: full` in the plugin configuration; see the plugin README's
local-data section before enabling it.

The full plugin tool list and configuration are in
[`integrations/deepseek_harness/README.md`](integrations/deepseek_harness/README.md).
