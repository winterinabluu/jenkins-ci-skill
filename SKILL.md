---
name: jenkins-ci
description: Trigger, monitor, and diagnose Jenkins builds through conversation. Use for fuzzy job-path discovery, parameter inspection, safe build triggering, status and log retrieval, 4xx troubleshooting, failure analysis, or recent-build summaries. Supports folder-style paths, HTTP Basic authentication with an API token, optional project overlays, the bundled Hermes native tools, and shell/curl fallback.
---

# Jenkins CI — Trigger & Inspect via Conversation

## When to use this skill
- User asks to trigger, re-run, or check status of a Jenkins job
- User gives a loose/partial job name and you must resolve the full folder path
- A build request returns 400 / 403 / 404 and you need to diagnose
- User wants the agent to surface a failed build's root cause

## Quick decision tree — read FIRST

Classify the user's intent and jump to the matching step instead of walking the whole manual sequentially.

| User intent (any language) | Where to go |
|---|---|
| "trigger / 触发 / 重新构建 / re-run / build X" | Step 1 (search if path is fuzzy) → Step 2 (`jenkins_info` to get params) → echo defaults → wait for explicit "go" → Step 3 (`jenkins_trigger`) → echo redacted `effective_params` and completeness |
| "在跑吗 / 完成了吗 / status / progress / done yet" | Step 5 — `jenkins_status`. Use `wait=true` only if the user is clearly blocked waiting; otherwise `wait=false` so you can keep talking. |
| "为什么挂了 / 为什么失败 / why failed / 哪一步出错 / diagnose / 诊断" | **Step 6 — Diagnose a failure**. Do NOT just dump `jenkins_logs` at the user. |
| "最近怎么样 / X 最近的构建情况 / 我最近触发了啥 / recent builds in folder Y" | **Step 7 — Inspect recent builds**. Don't loop `jenkins_info` per-job. |
| "X 文件夹下有哪些 job / list jobs under X" | `jenkins_search(under="X", query=" ")` — empty-ish query lists everything in scope |
| Path is ambiguous, regardless of intent | Always `jenkins_search` first to disambiguate before any other call |

### Project-specific overlays

Project overlays keep local job paths, parameter risks, and failure signals out of the generic workflow. If the installation includes an overlay whose server URL matches `JENKINS_BASE_URL`, read it before answering. It can provide:
- Known job paths and the preferred folder search order
- Project-specific parameter risks and confirmation requirements
- Failure-mode anchors and pointers to local runbooks

`references/project-example.md` is a fictional template. Copy it to `references/project-<name>.md` when adapting the skill; do not treat its values as live server facts. Overlays extend the generic workflow and never replace live parameter inspection or confirmation before triggering.

## Prerequisites

Three environment variables:

| Variable | Example | Notes |
|---|---|---|
| `JENKINS_BASE_URL` | `https://jenkins.example.com` | No trailing slash |
| `JENKINS_USERNAME` | `alice` | The user who owns the API token |
| `JENKINS_API_TOKEN` | `11abc...` | Generate at: *User menu → Configure → API Token → Add new Token* |

API token (NOT password) is required for modern Jenkins with CSRF protection. Token requests generally **don't** need a separate CSRF crumb.

If you're running through Hermes Agent, first copy and register the native module using `references/install.md`. Then add these variables to `~/.hermes/.env` and restart the gateway. The variables only control whether the five registered `jenkins_*` tools are visible; they do not install the tools by themselves.

## The 5 agent tools (when `jenkins_tool.py` is registered)

| Tool | Purpose |
|---|---|
| `jenkins_search` | Fuzzy-find a job by tokens when the path is unknown |
| `jenkins_info`   | Inspect job metadata + parameter definitions + recent builds |
| `jenkins_trigger`| POST a build (with optional params); returns queue + build number |
| `jenkins_status` | Poll build result (SUCCESS/FAILURE/null while building) |
| `jenkins_logs`   | Fetch console log (tail-capped by default to protect context) |

The job-oriented tools accept either a leaf job name or a full folder path like `FolderA/SubFolder/MyJob`.

## Step 1 — Find the job path

Jenkins paths are nested folders. A name like "backend nightly" could live under several parent folders (e.g. `Main/`, `Dev/Backend/`, `Release/Backend/`).

**If the user gives a loose name, search multiple roots rather than guessing one.** Calling `jenkins_search` with space-separated tokens is the cleanest way — all tokens must appear (case-insensitive, punctuation-insensitive) somewhere in the matched path.

```
jenkins_search(query="backend nightly")
```

Constrain the root with `under="FolderA"` to speed things up if you already know the top folder.

**Raw curl fallback** (useful when tool not available, or for debugging):

```bash
# List children of a folder (URL-encode [] as %5B %5D)
curl -sS -u "$JENKINS_USERNAME:$JENKINS_API_TOKEN" \
  "$JENKINS_BASE_URL/job/FolderA/job/SubFolder/api/json?tree=jobs%5Bname%5D"
```

Piping curl into `python3 -c` for JSON parsing may trigger security approval prompts on hardened agents. Prefer `-o /tmp/j.json` → `read_file` instead.

Job URL mapping: `FolderA/SubFolder/MyJob` → `$JENKINS_BASE_URL/job/FolderA/job/SubFolder/job/MyJob`

## Step 2 — Inspect parameters before building

```
jenkins_info(job="FolderA/SubFolder/MyJob")
```

Returns `parameters[]` with `name`, `type`, `default`, `description`. Sensitive default values are redacted. Also returns `last_build`, `last_successful_build`, `last_failed_build`, and `recent_builds` for quick context.

### General rule

**When the user asks to trigger a job you haven't seen before, call `jenkins_info` first to inspect the current parameter set.** After triggering, treat `effective_params` as a best-effort snapshot, not a guaranteed complete inventory. Check `parameter_snapshot_complete`; when it is `false`, warn that defaults could not be loaded and do not claim the snapshot contains every parameter.

### Pitfall: "developer-only" parameters

Many CI pipelines ship with red-flagged parameters meant for build-script maintainers (e.g. `UpdatePipelineOnly`). **Never enable these unless the user explicitly asked to.** They typically skip the actual work and only sync the pipeline script.

When in doubt, stick to defaults and let the user override explicitly.

## Step 3 — Trigger the build

```
jenkins_trigger(job="FolderA/SubFolder/MyJob", params={"BuildAgent": "Automatic"})
```

The tool automatically:
- Fetches default params from the job definition
- Merges explicit `params` on top of defaults
- POSTs to `buildWithParameters` (or `build` for non-parameterized jobs)
- Polls the queue up to 60s to resolve the actual build number

Always quote the **redacted** `effective_params` when reporting a successful trigger, together with any parameter-completeness warning. Values whose names contain terms such as `password`, `token`, `secret`, or `credential` are returned as `<redacted>`; do not recover or echo the original values.

Reply shape:
```
已触发构建 ✅
- 队列项：<queue_url>
- 构建号：#123
- 参数：BuildAgent=Automatic, Revision=HEAD, PublishArtifacts=false, ...
```

### Raw curl equivalent

```bash
# Parameterized job → buildWithParameters (NOT /build, which returns 400)
curl -sS -D- -o /dev/null \
  -u "$JENKINS_USERNAME:$JENKINS_API_TOKEN" \
  -X POST "$JENKINS_BASE_URL/job/<path>/buildWithParameters" \
  --data-urlencode "ParamName=value"
```

Success looks like:
```
HTTP/1.1 201 Created
Location: https://jenkins.example.com/queue/item/917908/
```

## Step 4 — Diagnosing 4xx responses

Always dump response headers (`-D-`) on failure; Jenkins encodes the diagnosis there:

| Header / Status | Meaning |
|---|---|
| `X-You-Are-Authenticated-As: <user>` | Token is valid, user identified |
| `X-Required-Permission: hudson.model.Item.Build` | **User lacks Build permission on this specific job** — go ask DevOps. No amount of retrying or crumb-adding will fix it. |
| `HTTP 400` on `/build` for a parameterized job | Use `/buildWithParameters` instead |
| `HTTP 404` | Wrong path — try fuzzy search. The `jenkins_tool.py` helper auto-includes suggestions in the error payload. |

**403 with your username in `X-You-Are-Authenticated-As` is a permission problem, not an auth problem.** Don't waste time swapping tokens or adding crumbs. Different folders/jobs can have different ACLs — e.g. you may be able to build under `FolderA/` but not `FolderB/`.

## Step 5 — Check status

```
jenkins_status(job="FolderA/SubFolder/MyJob", build_number=123, wait=false)
```

Or raw:
```bash
curl -sS -o /tmp/s.json -u "$JENKINS_USERNAME:$JENKINS_API_TOKEN" \
  "$JENKINS_BASE_URL/job/<path>/lastBuild/api/json"
```

The native tool returns `number`, `result` (null while building), `building`, `duration_ms`, `estimated_duration_ms`, and `timestamp`. Raw Jenkins JSON names the duration fields `duration` and `estimatedDuration`.

Set `wait=true` to block until the build finishes (bounded by `timeout_seconds`, default 1800).

> **For failure root-cause analysis, skip to Step 6. For batch inspection across many builds/jobs, see Step 7.**

## Step 6 — Diagnose a failure

Start with build metadata, then use the console log to confirm the root cause. Some Jenkins installations publish short diagnostic summaries in the build `description`; these are optional, non-standard additions and must not be assumed to exist.

### Diagnose flow (do this in order)

**1. Pull metadata + description** — `jenkins_status(job, build_number)`. Confirm `result` is `FAILURE` (or `UNSTABLE` / `ABORTED` — same flow). Save the `description` string for step 2.

**2. Check for optional diagnostic summaries** — if `description` contains trusted links to short error summaries, read them before downloading a large console log. If it has no such links, go straight to step 4. Do not assume that a Jenkins installation generates summary files.

**3. Treat summaries as leads, not root-cause proof** — compare any summary with the console log. Only fetch URLs allowed by the current task. Do not forward Jenkins credentials to a different host; if a same-host summary requires authentication, use the configured credentials only for that Jenkins origin.

**4. Pull console log + anchor on real-error markers** — start with `jenkins_logs(job, build_number, tail_chars=20000)`. If the relevant error is outside that excerpt, make one bounded retry with `tail_chars=80000`.

Apply the real-error **anchor table** in priority order — first match wins:

| Priority | Anchor regex | Meaning |
|---|---|---|
| 1 | `Bat return code:\s*[1-9]\d*` | Windows step exited non-zero — closest possible to root cause |
| 1 | `hudson\.AbortException` | Pipeline aborted — message immediately after is usually the cause |
| 2 | `error\s+[A-Z]+[0-9]+` | Compiler or tool error with a diagnostic code |
| 2 | `AssertionError|Tests Failed` | Test failure — inspect the first failed assertion |
| 3 | `(checkout|sync|clone).*(failed|timed out)` | Source checkout failed before the build steps ran |
| 4 | `Finished:\s*(FAILURE\|ABORTED\|UNSTABLE)` | Last-resort upper bound — search BACKWARDS from here |

Take the **earliest priority-1 or priority-2 match**. Capture **50 lines before + 20 lines after** as your log excerpt. Once you have a priority-1 hit, **stop scanning** — later matches are usually cascading errors that confuse the diagnosis.

**5. Filter red herrings before reporting** — check the step exit code and surrounding lines before treating a matched string as the root cause:

| Pattern | Why it's a red herring |
|---|---|
| `^warning:` (line-start) | Compiler/linter warning — confirm whether the step actually failed |
| `exit:\s*0` | A zero exit shown in a header that looks like an error block |
| `Finished:\s*FAILURE` | Final status summary, not the underlying error |

If a diagnostic summary contains only red herrings, rely on the console-log anchor in step 4. Note filtered red herrings in the final report when they affect the diagnosis.

### One-liner grep to narrow a downloaded console log

```bash
grep -niE "bat return code|hudson\.abortexception|error [A-Z]+[0-9]+|assertionerror|tests failed|checkout.*failed|clone.*failed|finished:" /tmp/log.txt \
  | grep -viE "exit: 0|^warning:" \
  | head -40
```

### Stage identification

From your real-error anchor, scan **backwards** for the nearest stage marker. Common forms:

- `[Pipeline] stage` (Jenkins Pipeline DSL)
- `Stage "..."` or the nearest stage banner in a scripted pipeline
- `[<stage_name>]` block headers

The matching name is what you report as the failed stage.

### Reporting format (mandatory 4-section split)

When telling the user what failed, **always** structure it this way — flat narration is hard to act on:

```
**构建元信息**
- 任务: <full path>
- 构建号: #<n>
- 触发人: <user> · Revision/SHA: <ref> · 用时: <duration>
- 节点: <node>

**失败阶段**
<stage name>

**真实根因**
<one or two sentences in the user's language; cause confirmed against the console log>

**可操作信息**
- 错误位置: <file:line / revision>
- 相关日志摘录:
  ```
  <50 lines before + 20 lines after the actionable anchor>
  ```
- 建议下一步: <relevant runbook or owner, if known>
```

If you filtered any red herrings, append a final line `已过滤的伪错: <list>` so the user can verify the call.

### Pitfalls

- **Diagnostic summaries can select the wrong match.** Cross-check their claims against the console log.
- **Don't keep scanning after a priority-1 anchor.** Cascading later errors will confuse you and the user.
- **Don't paste the full console log into the chat.** The 50+20-line excerpt is the contract — users open the build URL themselves if they want more.
- **If a project overlay is loaded**, its anchor table and red-herring list **extend** the generic ones above. Check the overlay's "Failure modes" section first for project-specific signals.

## Step 7 — Inspect recent builds (batch)

When the user wants a cross-build view ("最近怎么样" / "我今天触发过啥" / "this folder's failure rate"), looping `jenkins_info` per-job is slow and burns context. Use Jenkins's `tree=` parameter to pull everything in **one HTTP call**.

### The single-call pattern

For "show me the last N builds for every job under FolderX" with trigger-user and result:

```bash
curl -sS -G -u "$JENKINS_USERNAME:$JENKINS_API_TOKEN" \
  -o /tmp/recent.json \
  --data-urlencode "tree=jobs[name,url,builds[number,result,building,duration,estimatedDuration,timestamp,actions[causes[shortDescription,userName]]]{0,5}]" \
  "$JENKINS_BASE_URL/job/FolderX/api/json"
```

`{0,5}` is Jenkins's slice syntax — pulls only the **latest 5** builds per job (not "builds 0 through 5"). Tune to taste: `{0,10}` for a folder of 20 jobs is fine; `{0,3}` if the folder has 100+ jobs.

URL-encoding reminder: `[` / `]` → `%5B` / `%5D` if you don't use `--data-urlencode`. Use `--data-urlencode` and skip the manual encoding.

### Parsing tips

- The trigger user is at `actions[].causes[].userName` — but `actions` is a list and many entries are non-causal (parameter actions, etc.). Walk it:
  ```python
  for a in (build.get("actions") or []):
      for c in (a.get("causes") or []):
          if c.get("userName"):
              user = c["userName"]; break
  ```
- `result` is `null` while a build is running — combine with `building: true` to identify in-progress builds.
- `duration` is **0** for in-progress builds; use `timestamp + estimatedDuration` for progress estimates.

### Common queries

| User intent | Filter on the fetched data |
|---|---|
| "Show me the last week of builds in FolderX" | `timestamp >= now_ms - 7*86400*1000` |
| "Who triggered BackendBuild today?" | `job == "...BackendBuild"` AND `timestamp >= today_start_ms` |
| "What did alice trigger this week?" | `userName == "alice"` AND `timestamp >= now_ms - 7*86400*1000` |
| "Failure rate of BuildAll over last 20 builds" | `job == "...BuildAll"`; take the latest 20; count `result == "FAILURE"` / 20 |

For "what did *I* trigger today" requests, see "Bot vs human attribution" below — the obvious answer is wrong.

### Avoid the per-build status loop

The naive flow is `jenkins_info` per job → for each build call `jenkins_status`. A folder with 20 jobs × 5 builds = **100+ HTTP calls**, which is ~30 s wall-clock and a context blow-up. The single `tree=` query above does the same in 1-2 s.

If you absolutely need richer fields per build (e.g. `description`, `changeSet`), issue a second `tree=` adding those — still cheaper than 100 round-trips.

### Reporting format

For multi-build summaries, prefer a compact table:

```
**FolderX 最近 24h** (12 次构建 · 9 ✅ / 2 ❌ / 1 🟡 进行中)

| 时间 | Job | # | 结果 | 触发人 | 用时 |
|---|---|---|---|---|---|
| 14:32 | BackendBuild | #832 | ✅ | alice | 12m |
| 14:18 | BuildAll | #427 | ❌ | bob | 28m → Step 6 诊断 |
| ...
```

Cap at ~15 rows. If more, summarise per-job ("BuildAll: 5 次, 60% 成功") and enumerate only the failures individually so the user can click in.

### Pitfalls

- **Don't blanket the entire Jenkins server.** A `tree=` at root with deep slicing can pull megabytes of JSON. Always scope with `under=<folder>` (or hit `/job/<folder>/api/json` directly).
- **`{0,5}` is the LATEST 5 builds, not "build 0 to 5".** Don't read the slice numerically.
- **Bot vs human attribution.** Bot-triggered builds show up as the bot's `userName` in `causes`, not the human who asked the bot. To map back to a person, the agent needs out-of-band conversation context (the chat message that asked for the trigger). If the user asks "did *I* trigger #427", confirm by chat-message timestamp + their identity in the conversation, not by Jenkins `userName` alone.
- **Empty `causes` array** can mean the build was triggered by an SCM poll, an upstream job, or a timer — not a person. Show `cause.shortDescription` instead of `userName` in that case.

## General pitfalls

- **Don't guess one parent folder and give up.** If fuzzy-search under `FolderA/` finds nothing, try other known roots before reporting "not found". The native tool does this automatically in its 404 response.
- **Don't pipe curl into python3** on hardened agents — it triggers security approval prompts each call. Use `-o /tmp/x.json` then `read_file`.
- **URL-encode `[` and `]`** in `tree=` params → `%5B` `%5D`.
- **`/build` vs `/buildWithParameters`**: the 400 has no useful body; the fix is always "use `buildWithParameters` if the job has params".
- **Output caps matter.** Default to `tail_chars=20000` or smaller. Step 6 permits one bounded `80000`-character scan for a difficult failure; avoid uncapped logs.
- **Console logs can contain secrets.** Keep log excerpts inside the authorized task and redact credentials or private URLs before sharing them elsewhere.
- **Don't flip unknown boolean params to `true` just because the user said "build it harder"**. Run `jenkins_info` first and confirm each param's purpose.

## Bundled assets

- `scripts/jenkins_tool.py` — ready-to-register Hermes native tool (5 functions). Drop into `~/.hermes/hermes-agent/tools/` and follow `references/install.md`.
- `references/install.md` — step-by-step install, env var setup, verification.
- `references/parameter-templates.md` — worked examples of parameter tables for common job archetypes (build, export, deploy, test) that users can adapt.
- `references/project-example.md` — fictional overlay template showing how to document local job paths, parameter risks, failure signals, and runbook links without putting them in the generic workflow.
