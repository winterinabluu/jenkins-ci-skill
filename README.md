# Jenkins CI Agent Skill

A sanitized skill package for triggering, inspecting, and diagnosing Jenkins
builds through an AI agent. It combines five optional Hermes native tools with
a shell/curl fallback and reusable operating guidance.

## Package contents

```text
jenkins-ci/
├── SKILL.md
├── README.md
├── scripts/
│   └── jenkins_tool.py
└── references/
    ├── install.md
    ├── parameter-templates.md
    └── project-example.md
```

## Install

Follow [references/install.md](references/install.md). The complete folder
must be copied together so that relative references continue to work. The
native helper is optional and currently targets Hermes Agent; other agents can
use the curl workflow in `SKILL.md`.

The native helper requires Python 3 and `requests`. Jenkins access is configured
with `JENKINS_BASE_URL`, `JENKINS_USERNAME`, and `JENKINS_API_TOKEN`.

## Customize

The generic workflow does not require a project overlay. To document a private
Jenkins environment, copy `references/project-example.md` to a new project
overlay and replace every fictional value with verified local information.
Keep that private overlay out of public releases.

## Safety

Inspect live parameters and obtain explicit confirmation before triggering a
build. Use a least-privilege Jenkins API token. Console logs can contain
credentials, private URLs, and other sensitive output. Build parameters can
also contain secrets; keep their values redacted in reports and redact logs before
sharing outside the authorized task.
