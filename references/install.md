# Installing the Jenkins CI skill and native tools

This skill ships with `scripts/jenkins_tool.py` — a drop-in native tool module
that registers 5 agent tools: `jenkins_search`, `jenkins_info`,
`jenkins_trigger`, `jenkins_status`, `jenkins_logs`. Once installed, the agent
can trigger and inspect Jenkins builds through natural conversation from any
platform it runs on (CLI / Feishu / Telegram / Discord / Slack / etc).

The skill instructions and curl fallback work without the native module. The
native module requires Python 3 and `requests` in the Hermes runtime.

## 1. Install the skill

Copy the complete skill folder, including `SKILL.md`, `scripts/`, and
`references/`, into your agent's skill directory. For Hermes Agent, the
recommended destination is:

```bash
mkdir -p ~/.hermes/skills/devops
cp -R /path/to/jenkins-ci ~/.hermes/skills/devops/jenkins-ci
```

For agents that use shared or Codex skill directories, copy the folder to
`~/.agents/skills/jenkins-ci` or `~/.codex/skills/jenkins-ci` instead. The
native tools below are Hermes-specific; other agents can use the documented
shell/curl workflow.

## 2. Copy the module into your Hermes install

The default Hermes install has its tools directory at:

```
~/.hermes/hermes-agent/tools/
```

If you use custom profiles, replace that path with your
profile's `hermes-agent/tools/` directory. Multi-profile setups must mirror the
file into every profile that should expose the tools.

```bash
cp ~/.hermes/skills/devops/jenkins-ci/scripts/jenkins_tool.py \
   ~/.hermes/hermes-agent/tools/jenkins_tool.py
```

## 3. Register the tools in `toolsets.py`

Open `~/.hermes/hermes-agent/toolsets.py` and add the tool names to the
`_HERMES_CORE_TOOLS` list (near the top of the file) so they're available on
every platform. Example:

```python
_HERMES_CORE_TOOLS = [
    ...
    # Jenkins CI (gated on JENKINS_* env vars via check_fn)
    "jenkins_trigger", "jenkins_status", "jenkins_logs",
    "jenkins_info", "jenkins_search",
]
```

Optionally define a named toolset in the same file so users can opt in/out:

```python
TOOLSETS = {
    ...
    "jenkins": {
        "description": "Jenkins CI — trigger builds, check status, fetch console logs",
        "tools": ["jenkins_trigger", "jenkins_status", "jenkins_logs",
                  "jenkins_info", "jenkins_search"],
        "includes": []
    },
    ...
}
```

The `check_fn` inside `jenkins_tool.py` automatically hides the tools from the
system prompt if `JENKINS_BASE_URL` / `JENKINS_USERNAME` / `JENKINS_API_TOKEN`
aren't all set — so users without Jenkins configured won't see them.

## 4. Add your credentials to `~/.hermes/.env`

```bash
JENKINS_BASE_URL=https://jenkins.example.com
JENKINS_USERNAME=your_username
JENKINS_API_TOKEN=11abcdef....
```

**Generate the API token** at: *Jenkins → (top-right user menu) → Configure →
API Token → Add new Token*. Copy the value **immediately** (it's only shown
once).

Do NOT use your login password. Most modern Jenkins servers reject Basic auth
with a password and only accept API tokens for programmatic access.

Use a dedicated Jenkins account or token with the smallest practical permission
set. The token inherits that user's ability to trigger jobs and read logs.

## 5. Restart the Hermes gateway

Tool registration happens at import time, so you must restart the gateway for
the new tools to appear:

```bash
systemctl --user restart hermes-gateway
sleep 3 && systemctl --user is-active hermes-gateway
```

Restarting the gateway can interrupt active conversations. Save in-flight work
before restarting.

If you don't use systemd (e.g. running Hermes manually), just stop and restart
whatever process is serving your gateway / CLI.

## 6. Verify

In the CLI:

```
hermes
> /tools | grep jenkins
```

You should see 5 `jenkins_*` tools listed.

Quick smoke test:

```
> Can you list my Jenkins jobs under the FolderA folder?
```

The agent should call `jenkins_search(query="...", under="FolderA")` and return
matches.

To test without triggering a build, ask for job metadata or recent build status
first. Use a dedicated test job for the first trigger test.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Tools don't appear after restart | Module registration is missing, or `check_fn` returned False because env is missing | Confirm `toolsets.py` registration first, then use the presence-only check below |
| Gateway fails to start | Import error in `jenkins_tool.py` | `journalctl --user -u hermes-gateway -n 100 --no-pager` |
| 403 with `X-You-Are-Authenticated-As: <you>` | ACL denies Build on that job | Ask your Jenkins admin. Not a Hermes issue. |
| 400 on `/build` | Job has parameters — must use `/buildWithParameters` | Already handled by `jenkins_trigger` automatically |
| "tool not found: jenkins_trigger" | `toolsets.py` edit missed | Double-check `_HERMES_CORE_TOOLS` includes the tool names |

Check credentials without printing their values:

```bash
for name in JENKINS_BASE_URL JENKINS_USERNAME JENKINS_API_TOKEN; do
  if [ -n "${!name}" ]; then echo "$name=set"; else echo "$name=MISSING"; fi
done
```

## Multi-profile note

If you run multiple Hermes profiles, each profile
has its own `hermes-agent/tools/` directory and its own `.env`. You must:
1. Copy `jenkins_tool.py` into each profile's tools directory (or symlink)
2. Add `JENKINS_*` env vars to each profile's `.env`
3. Restart each profile's gateway separately

## Uninstall

```bash
rm ~/.hermes/hermes-agent/tools/jenkins_tool.py
# remove the jenkins_* entries from toolsets.py
# remove JENKINS_* from ~/.hermes/.env
systemctl --user restart hermes-gateway
```
