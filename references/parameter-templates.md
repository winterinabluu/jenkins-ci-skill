# Parameter Templates for Common Jenkins Job Archetypes

These are worked examples you can adapt — don't assume your job has these
exact params. **Always call `jenkins_info` first to get the live parameter
set from the server before triggering.**

## Archetype A — Build (compile / package)

Typical parameters:

| Name | Type | Typical default | Notes |
|---|---|---|---|
| `BuildAgent` | Choice | `Automatic` | Pick a specific node to debug agent issues |
| `Revision` / `CommitSHA` | String | `HEAD` | The exact meaning is defined by the job |
| `BuildOption` | Choice | `Build` | Common values: `Build`, `Rebuild`, `Full Rebuild` |
| `PublishArtifacts` | Boolean | `false` | Whether to publish artifacts |
| `CleanWorkspace` | Boolean | `false` | Removes previous outputs and can increase build time |

### Example trigger

```
jenkins_trigger(
    job="ProjectA/Dev/BuildAll",
    params={"BuildOption": "Rebuild", "Revision": "12345"}
)
```

## Archetype B — Export / Data Pipeline

| Name | Type | Typical default | Notes |
|---|---|---|---|
| `BuildAgent` | Choice | `Automatic` | |
| `ValidateInput` | Boolean | `true` | Validate input data before export |
| `FullExport` | Boolean | `false` | Incremental vs full output |
| `CommitGeneratedFiles` | Boolean | `false` | Auto-commit generated files; requires explicit opt-in |
| `SourceRevision` | String | `HEAD` | Revision used as the export input |

### Safety rules

- `CommitGeneratedFiles=true` will auto-commit generated files to VCS. **Do not
  enable without explicit user confirmation.**
- `FullExport=true` can take much longer than an incremental export. Confirm
  with the user if wall-clock matters.

## Archetype C — Test / CI

| Name | Type | Typical default | Notes |
|---|---|---|---|
| `TestSuite` | Choice | `smoke` / `full` | `smoke` for PR gates, `full` for nightly |
| `Parallelism` | Integer | `4` | Usually cap at available agents |
| `RetryFailed` | Boolean | `false` | Re-run only failed cases from last run |
| `Coverage` | Boolean | `false` | Adds instrumentation overhead |

## Archetype D — Deploy

| Name | Type | Typical default | Notes |
|---|---|---|---|
| `Environment` | Choice | `staging` | `staging` / `canary` / `production` |
| `Version` | String | (required) | Artifact version to deploy |
| `DryRun` | Boolean | `true` | **Always prefer `true` for a first invocation** |
| `SkipHealthCheck` | Boolean | `false` | Dangerous — keep `false` |

### Safety rules

- **Deploying to `production` must never be done with default parameters.**
  Confirm with the user explicitly, including the version string.
- Offer a `DryRun=true` trigger first and show the output before the real one.

## Red-flag parameters

Watch for parameters labelled "developer only" / "internal" / "maintenance"
etc. in the `description` field. Common names:

- `UpdatePipelineOnly` — skips the real build, only pulls pipeline updates.
- `DisableCache` — forces full rebuild, 10x slower.
- `ForceFlag` / `ForceIgnoreErrors` — bypasses safety checks.
- `DebugBreak` — pauses the pipeline waiting for manual attach.

**Default stance: leave red-flag params at their declared default.** Only flip
them when the user explicitly asks, and echo back the flag in your reply so
they can catch mistakes.

## Good conversation pattern

```
User: trigger a release build for ProjectA

Agent:
(jenkins_info on ProjectA/Release first)
→ Found ProjectA/Release/BuildAll. Parameters it will use:
   - BuildAgent=Automatic
   - BuildOption=Build
   - PublishArtifacts=false
   - Revision=HEAD

  Look right? Reply "go" to trigger, or give me override values.

User: go

Agent:
(jenkins_trigger)
→ Triggered ✅
  - Queue: <url>
  - Build #427
  - Effective params: {BuildAgent: Automatic, BuildOption: Build, ...}
```

Always echo the redacted `effective_params` and any parameter-completeness
warning — this is how the user catches an unintended default revision without
exposing secret values.
