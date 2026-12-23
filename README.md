<!-- markdownlint-disable MD033 MD041 -->
<div align="center">
  <h1>Jenkins CI Agent Skill</h1>
  <p>Conversation-driven Jenkins operations and failure diagnosis for AI agents.</p>
  <p>
    <a href="#quick-start">Quick Start</a> ·
    <a href="#documentation">Documentation</a> ·
    <a href="./references/project-example.md">Project Overlay</a>
  </p>
</div>

## Overview

Jenkins CI Agent Skill is a sanitized, reusable skill package for agents that
need to discover Jenkins jobs, inspect parameters, trigger builds with explicit
confirmation, monitor build status, and diagnose failures.

The full native integration currently targets Hermes Agent. Agents without the
native module can reuse the workflow and the curl examples in
[SKILL.md](./SKILL.md).

## Features

- **Job discovery** — Resolve partial names and nested folder paths with fuzzy search.
- **Safer build triggers** — Inspect live parameters, merge explicit values with job defaults, redact sensitive values, and report snapshot completeness.
- **Status and log inspection** — Read build state, durations, queue information, and bounded console-log excerpts.
- **Failure diagnosis** — Locate actionable errors, identify the failed stage, and separate root causes from summary noise.
- **Batch build summaries** — Use Jenkins `tree=` queries instead of polling every job and build separately.
- **Project overlays** — Keep private job paths, parameter risks, and failure signatures outside the generic workflow.

## Quick Start

### Requirements

- A Jenkins server and an API token with the minimum required permissions.
- Git and access to this repository.
- Hermes Agent for the native tools, with Python 3 and `requests` available in its runtime.
- `curl` if you plan to use the shell examples.

### Install the skill

```bash
git clone https://github.com/winterinabluu/jenkins-ci-skill.git
mkdir -p ~/.hermes/skills/devops
cp -R ./jenkins-ci-skill ~/.hermes/skills/devops/jenkins-ci
```

The complete folder must be copied together so that the Skill's relative
references continue to work.

### Enable the Hermes native tools

Copy the native module into the Hermes tools directory:

```bash
cp ~/.hermes/skills/devops/jenkins-ci/scripts/jenkins_tool.py \
  ~/.hermes/hermes-agent/tools/jenkins_tool.py
```

Register `jenkins_search`, `jenkins_info`, `jenkins_trigger`,
`jenkins_status`, and `jenkins_logs` in `_HERMES_CORE_TOOLS` inside
`~/.hermes/hermes-agent/toolsets.py`. Then add the Jenkins settings to
`~/.hermes/.env`:

```bash
JENKINS_BASE_URL=https://jenkins.example.com
JENKINS_USERNAME=your_username
JENKINS_API_TOKEN=your_api_token
```

Restart the Hermes gateway after registration and configuration. See the
[complete installation guide](./references/install.md) for toolset examples,
custom profiles, verification, troubleshooting, and uninstall steps.

### Start with read-only requests

```text
List my Jenkins jobs under the Main folder.
Show the parameters for Main/BackendBuild.
Why did Main/BackendBuild #123 fail?
```

When you are ready to trigger a build, ask the agent to show the job defaults
and wait for your confirmation before it calls `jenkins_trigger`.

## Project Overlays

The generic workflow does not require a project overlay. To document a private
Jenkins environment, copy [references/project-example.md](./references/project-example.md)
to `references/project-<name>.md` and replace every fictional value with
verified local information. Keep private overlays out of public releases.

## Documentation

- [Skill workflow](./SKILL.md) — Tool selection, triggering, diagnostics, and batch inspection.
- [Installation guide](./references/install.md) — Hermes setup, environment variables, verification, and troubleshooting.
- [Parameter templates](./references/parameter-templates.md) — Examples for build, export, test, and deploy jobs.
- [Project overlay template](./references/project-example.md) — A fictional example for private customization.

## Package Layout

```text
jenkins-ci/
├── README.md
├── SKILL.md
├── scripts/
│   └── jenkins_tool.py
└── references/
    ├── install.md
    ├── parameter-templates.md
    └── project-example.md
```

## Safety

- Inspect live parameters and obtain explicit confirmation before triggering a build.
- Use a dedicated, least-privilege Jenkins API token.
- Keep secret parameter values redacted in reports and redact console logs before sharing them.
- Only fetch diagnostic URLs allowed by the current task, and never forward Jenkins credentials to a different host.
