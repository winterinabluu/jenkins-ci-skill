# Jenkins CI · Fictional Project Overlay

All server names, job paths, parameters, and failure examples in this file are
fictional. Use this document as a template for a private project overlay, not
as instructions for a real Jenkins server.

## Server match

- Example `JENKINS_BASE_URL`: `https://jenkins.example.com`
- Replace this value when copying the template to `project-<name>.md`.
- Load an overlay only when its configured server matches the active server.

## Example job paths

| Purpose | Example paths |
|---|---|
| Backend build | `Main/BackendBuild`, `Dev/Backend/BackendBuild` |
| Data export | `Main/DataExport`, `Dev/Data/DataExport` |
| Release package | `Release/ClientPackage` |

These examples show why a leaf job name can be ambiguous. Confirm the full
path with `jenkins_search` when the user has not supplied one.

## Folder search order

For this fictional project, search `Main`, `Dev`, and `Release` before
scanning the server root. Adapt this order to the local Jenkins folder layout.
Do not assume that similarly named folders contain equivalent jobs.

## Parameter risk examples

| Parameter | Default stance | Reason |
|---|---|---|
| `PublishArtifacts` | Inspect and confirm | Can make build outputs visible to downstream users |
| `FullExport` | Keep the job default | Can substantially increase runtime |
| `CommitGeneratedFiles` | Require explicit opt-in | Writes generated content back to source control |
| `SkipTests` | Keep `false` unless explicitly requested | Bypasses a safety check |
| `UpdatePipelineOnly` | Require explicit opt-in | May skip the build the user expects |

Always read live parameter definitions with `jenkins_info`. This table teaches
risk classification; it does not describe actual parameters on your server.

## Failure modes

Use these synthetic examples when replacing the table with verified local
failure signatures.

| Stage | Example anchor | Likely meaning | Next inspection |
|---|---|---|---|
| Checkout | `fatal: repository not found` | Repository URL or credentials are wrong | Checkout step and credential binding |
| Compile | `error CS1002` | C# syntax error | First source file and line reported above the summary |
| Unit tests | `Tests Failed:` | One or more tests failed | First failed test and its assertion |
| Package | `No space left on device` | Build agent disk is full | Agent name and disk-cleanup procedure |
| Deploy | `health check failed` | Deployed service did not become healthy | Deployment output and service health logs |

Treat an anchor as a lead, then read nearby console output. Prefer the first
actionable error over a later summary such as `Finished: FAILURE`.

## Example red herrings

| Message | Why it may be harmless | How to confirm |
|---|---|---|
| `WARNING: deprecated option` | A warning can match a broad `error|failed` filter | Check the step exit code and later output |
| `Process cleanup returned 1` | Cleanup can fail after a successful build step | Check whether the same step later exits successfully |

Do not copy these conclusions to a real pipeline without verifying its logs.

## Local runbook routing

A private overlay can map failure stages to local runbooks or other skills.
Keep private URLs and internal document names out of the public package. In a
shareable example, use plain descriptions such as "repository runbook" or
"deployment runbook".

## Adaptation checklist

- Replace the example server URL and every example job path.
- Verify folder order with read-only search calls.
- Populate parameter risks from live `jenkins_info` output.
- Add failure anchors only after checking real console output.
- Record the verification date for facts that can change.
- Review the finished overlay for credentials, private URLs, and internal names.
