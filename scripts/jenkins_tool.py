"""Jenkins tool -- trigger builds, check status, fetch console logs.

Minimal Jenkins integration. Uses HTTP Basic auth (username + API token).
Supports nested folder jobs via full paths like 'FolderA/SubFolder/MyJob'.

Environment variables:
  JENKINS_BASE_URL   e.g. https://jenkins.example.com
  JENKINS_USERNAME   Jenkins user
  JENKINS_API_TOKEN  API token (generate at: user menu -> Configure -> API Token)
"""

import logging
import os
import re
import time
from urllib.parse import quote

from tools.registry import registry, tool_error, tool_result

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 15
_SENSITIVE_PARAM_NAME = re.compile(
    r"password|passwd|pwd|token|secret|api[_-]?key|access[_-]?key|private[_-]?key|credential",
    re.IGNORECASE,
)


def _redact_param_value(key, value):
    return "<redacted>" if _SENSITIVE_PARAM_NAME.search(str(key)) else value


def _redact_params(params: dict) -> dict:
    return {
        str(key): _redact_param_value(key, value)
        for key, value in params.items()
    }



def _cfg():
    base = (os.environ.get("JENKINS_BASE_URL") or "").rstrip("/")
    user = os.environ.get("JENKINS_USERNAME") or ""
    token = os.environ.get("JENKINS_API_TOKEN") or ""
    if not (base and user and token):
        return None
    return base, user, token


def _job_path(job: str) -> str:
    """Convert 'a/b/c' -> 'job/a/job/b/job/c'. Accepts already-converted paths too."""
    job = job.strip().strip("/")
    if job.startswith("job/"):
        return job
    parts = [quote(p, safe="") for p in job.split("/") if p]
    return "/".join(f"job/{p}" for p in parts)


def _session():
    import requests
    from requests.auth import HTTPBasicAuth

    cfg = _cfg()
    if cfg is None:
        return None, None
    base, user, token = cfg
    s = requests.Session()
    s.auth = HTTPBasicAuth(user, token)
    return s, base


def _crumb(session, base):
    try:
        r = session.get(f"{base}/crumbIssuer/api/json", timeout=DEFAULT_TIMEOUT)
        if r.status_code == 404:
            return {}
        r.raise_for_status()
        d = r.json()
        return {d["crumbRequestField"]: d["crumb"]}
    except Exception as e:
        logger.warning(f"crumb fetch failed: {e}")
        return {}


def _check_env():
    return _cfg() is not None


# ---------------------------------------------------------------------------
# 404 fallback: when a job path isn't found, suggest likely candidates by
# fuzzy-searching the server. Callers can include the suggestions directly
# in their error payload so the next turn has enough info to retry.
# ---------------------------------------------------------------------------

# Folders to probe first when the user only gave a leaf name / partial path.
# Ordered roughly by how often build jobs live there in typical Jenkins setups.
# An empty string ("") means "from the root" — always kept first so unconfigured
# servers still work. Tune via the JENKINS_FALLBACK_ROOTS env var (comma-sep).
_FALLBACK_SEARCH_ROOTS = [
    r for r in (os.environ.get("JENKINS_FALLBACK_ROOTS", "").split(",") if os.environ.get("JENKINS_FALLBACK_ROOTS") else ["", "Main", "Release", "Dev", "Branch"])
    if r is not None
]


def _suggest_jobs(session, base, job: str, limit: int = 5) -> list:
    """Fuzzy-search the server for candidates when ``job`` can't be resolved.

    Strategy: split the given path into tokens, then scan a small set of
    well-known roots. Stops as soon as we have enough matches. This is cheap
    (each probe is a single shallow API call per folder) and biased toward
    the folders we know hold build jobs.
    """
    tokens = [_norm(t) for seg in job.split("/") for t in re.split(r"[\s_\-./]+", seg) if _norm(t)]
    if not tokens:
        return []
    # Drop common branch-prefix tokens ('dev', 'stb', 'rel') — they match too broadly.
    # Keep any version-like or leaf tokens so full job names still hit.
    leaf_tokens = [t for t in tokens if t not in {"dev", "stb", "rel", "x"}]
    search_tokens = leaf_tokens or tokens
    try:
        from urllib.parse import quote as _q

        seen_paths = set()
        matches = []
        for root in _FALLBACK_SEARCH_ROOTS:
            if len(matches) >= limit:
                break
            result = _walk_search(
                session, base, under=root, tokens=search_tokens,
                max_depth=6, limit=limit, include_disabled=True,
            )
            for m in result:
                if m["path"] in seen_paths:
                    continue
                seen_paths.add(m["path"])
                matches.append(m)
                if len(matches) >= limit:
                    break
        return matches
    except Exception as e:
        logger.warning(f"_suggest_jobs failed: {e}")
        return []


def _error_with_suggestions(msg: str, session, base, job: str) -> str:
    """Build a tool_error payload that also carries fuzzy-search suggestions."""
    suggestions = _suggest_jobs(session, base, job)
    if not suggestions:
        return tool_error(msg)
    # tool_error accepts a string — embed suggestions as readable hint
    hint_lines = [f"  - {m['path']}" for m in suggestions]
    return tool_error(
        f"{msg}\n\nDid you mean one of these? (fuzzy match on '{job}'):\n"
        + "\n".join(hint_lines)
    )


# ---------------------------------------------------------------------------
# jenkins_trigger
# ---------------------------------------------------------------------------

JENKINS_TRIGGER_SCHEMA = {
    "name": "jenkins_trigger",
    "description": (
        "Trigger a Jenkins build. Returns the queue item URL and, after a short "
        "wait, the actual build number. For nested folder jobs, use the full "
        "path separated by '/' (e.g. 'FolderA/SubFolder/MyJob'). "
        "If you are unsure of the exact path, call jenkins_search first — "
        "or just try a likely path: 404 responses auto-include fuzzy-match "
        "suggestions so you don't need a separate search call.\n\n"
        "The response includes a best-effort 'effective_params' dict with "
        "sensitive values redacted. Check 'parameter_snapshot_complete' to know "
        "whether job defaults were loaded successfully. Surface the redacted "
        "effective_params and any completeness warning when reporting a trigger."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "job": {
                "type": "string",
                "description": "Job path, e.g. 'FolderA/SubFolder/MyJob'.",
            },
            "params": {
                "type": "object",
                "description": "Optional build parameters. Values will be coerced to strings.",
                "additionalProperties": True,
            },
            "wait_for_build_number": {
                "type": "boolean",
                "description": "Poll queue up to 60s to resolve the build number (default true).",
                "default": True,
            },
        },
        "required": ["job"],
    },
}


def _parameter_definitions(data: dict) -> list:
    definitions = []
    seen = set()
    containers = list(data.get("property") or []) + list(data.get("actions") or [])
    for container in containers:
        for definition in container.get("parameterDefinitions") or []:
            name = definition.get("name")
            if not name or name in seen:
                continue
            seen.add(name)
            definitions.append(definition)
    return definitions


def _fetch_default_params(session, base, jp: str) -> tuple:
    """Return ({name: default}, error). Error is None after a successful fetch."""
    try:
        r = session.get(f"{base}/{jp}/api/json", timeout=DEFAULT_TIMEOUT)
        if r.status_code != 200:
            return {}, f"job metadata returned HTTP {r.status_code}"
        d = r.json()
    except Exception as e:
        return {}, str(e)
    defaults = {}
    for definition in _parameter_definitions(d):
        name = definition["name"]
        defaults[name] = (definition.get("defaultParameterValue") or {}).get("value")
    return defaults, None


def _handle_trigger(args: dict, **kwargs) -> str:
    job = (args.get("job") or "").strip()
    if not job:
        return tool_error("job is required")
    params = args.get("params") or None
    wait_num = args.get("wait_for_build_number", True)

    session, base = _session()
    if session is None:
        return tool_error("JENKINS_BASE_URL / JENKINS_USERNAME / JENKINS_API_TOKEN not set in env")

    jp = _job_path(job)
    headers = _crumb(session, base)

    # Fetch default parameters so we can report the effective param set even
    # when the caller relied on defaults. Best-effort — empty dict on failure.
    defaults, defaults_error = _fetch_default_params(session, base, jp)
    # Merge explicit params on top of defaults. Coerce values to str for report.
    effective = {k: v for k, v in defaults.items()}
    if params:
        for k, v in params.items():
            effective[str(k)] = v

    # Always POST to buildWithParameters when the job has parameters, even if
    # the caller didn't pass any — this matches how Jenkins expects parameterized
    # builds to be triggered and keeps behaviour consistent.
    use_params_endpoint = bool(params) or bool(defaults)
    endpoint = "buildWithParameters" if use_params_endpoint else "build"
    url = f"{base}/{jp}/{endpoint}"
    try:
        if params:
            payload = {str(k): str(v) for k, v in params.items()}
            r = session.post(url, data=payload, headers=headers, timeout=DEFAULT_TIMEOUT)
        else:
            r = session.post(url, headers=headers, timeout=DEFAULT_TIMEOUT)
        if r.status_code == 404:
            return _error_with_suggestions(f"trigger failed: job not found: {job}", session, base, job)
        if r.status_code not in (200, 201):
            return tool_error(f"trigger failed: HTTP {r.status_code} {r.text[:400]}")
        queue_url = r.headers.get("Location")
        if not queue_url:
            return tool_error("trigger returned no queue Location header")

        result = {
            "queue_url": queue_url,
            "job": job,
            "effective_params": _redact_params(effective),
            "explicit_params": _redact_params(params or {}),
            "default_params": _redact_params(defaults),
            "parameter_snapshot_complete": defaults_error is None,
            "parameter_snapshot_error": defaults_error,
            "used_defaults_only": not bool(params),
        }
        if wait_num:
            deadline = time.monotonic() + 60
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    result["note"] = "build not started within 60s (still in queue?)"
                    break
                try:
                    qr = session.get(queue_url + "api/json", timeout=min(DEFAULT_TIMEOUT, remaining)).json()
                    if qr.get("executable"):
                        result["build_number"] = qr["executable"]["number"]
                        result["build_url"] = qr["executable"]["url"]
                        break
                    if qr.get("cancelled"):
                        result["cancelled"] = True
                        break
                except Exception:
                    pass
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(min(1, remaining))
        return tool_result(result)
    except Exception as e:
        return tool_error(f"trigger error: {e}")


# ---------------------------------------------------------------------------
# jenkins_status
# ---------------------------------------------------------------------------

JENKINS_STATUS_SCHEMA = {
    "name": "jenkins_status",
    "description": (
        "Get status of a specific Jenkins build. Returns result (SUCCESS/FAILURE/"
        "ABORTED/UNSTABLE/null when still building), duration, timestamp, etc. "
        "If wait=true, polls until the build finishes (or timeout)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "job": {"type": "string", "description": "Job path."},
            "build_number": {
                "type": ["integer", "string"],
                "description": "Build number, or 'lastBuild' / 'lastSuccessfulBuild' / 'lastFailedBuild'.",
            },
            "wait": {
                "type": "boolean",
                "description": "Block until build finishes (default false).",
                "default": False,
            },
            "timeout_seconds": {
                "type": "integer",
                "description": "Max wait time when wait=true (default 1800).",
                "default": 1800,
            },
        },
        "required": ["job", "build_number"],
    },
}


def _handle_status(args: dict, **kwargs) -> str:
    job = (args.get("job") or "").strip()
    bn = args.get("build_number")
    if not job or bn in (None, ""):
        return tool_error("job and build_number are required")
    wait = args.get("wait", False)
    timeout_s = int(args.get("timeout_seconds", 1800))

    session, base = _session()
    if session is None:
        return tool_error("JENKINS_* env vars not set")

    jp = _job_path(job)
    url = f"{base}/{jp}/{bn}/api/json"

    try:
        deadline = time.time() + timeout_s
        while True:
            r = session.get(url, timeout=DEFAULT_TIMEOUT)
            if r.status_code == 404:
                return _error_with_suggestions(f"build not found: {job} #{bn}", session, base, job)
            r.raise_for_status()
            data = r.json()
            slim = {
                "job": job,
                "number": data.get("number"),
                "result": data.get("result"),  # null while building
                "building": data.get("building"),
                "duration_ms": data.get("duration"),
                "estimated_duration_ms": data.get("estimatedDuration"),
                "timestamp": data.get("timestamp"),
                "url": data.get("url"),
                "description": data.get("description"),
            }
            if not wait or not data.get("building"):
                return tool_result(slim)
            if time.time() > deadline:
                slim["note"] = "timeout waiting for build to finish"
                return tool_result(slim)
            time.sleep(3)
    except Exception as e:
        return tool_error(f"status error: {e}")


# ---------------------------------------------------------------------------
# jenkins_logs
# ---------------------------------------------------------------------------

JENKINS_LOGS_SCHEMA = {
    "name": "jenkins_logs",
    "description": (
        "Fetch console log of a Jenkins build. Returns the last N chars by "
        "default to avoid exhausting LLM context. Use tail_chars=0 to get full log."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "job": {"type": "string", "description": "Job path."},
            "build_number": {
                "type": ["integer", "string"],
                "description": "Build number or 'lastBuild' / 'lastFailedBuild'.",
            },
            "tail_chars": {
                "type": "integer",
                "description": "Return only the last N chars of log (default 20000, 0 = full).",
                "default": 20000,
            },
        },
        "required": ["job", "build_number"],
    },
}


def _handle_logs(args: dict, **kwargs) -> str:
    job = (args.get("job") or "").strip()
    bn = args.get("build_number")
    tail = int(args.get("tail_chars", 20000))
    if not job or bn in (None, ""):
        return tool_error("job and build_number are required")

    session, base = _session()
    if session is None:
        return tool_error("JENKINS_* env vars not set")

    jp = _job_path(job)
    url = f"{base}/{jp}/{bn}/consoleText"
    try:
        r = session.get(url, timeout=60)
        if r.status_code == 404:
            return _error_with_suggestions(f"build not found: {job} #{bn}", session, base, job)
        r.raise_for_status()
        text = r.text
        total = len(text)
        truncated = False
        if tail > 0 and total > tail:
            text = text[-tail:]
            truncated = True
        return tool_result({
            "job": job,
            "build_number": bn,
            "total_chars": total,
            "returned_chars": len(text),
            "truncated_from_head": truncated,
            "console": text,
        })
    except Exception as e:
        return tool_error(f"logs error: {e}")


# ---------------------------------------------------------------------------
# jenkins_info  (list recent builds / job metadata)
# ---------------------------------------------------------------------------

JENKINS_INFO_SCHEMA = {
    "name": "jenkins_info",
    "description": (
        "Get Jenkins job metadata including recent builds, last build numbers, "
        "parameter definitions, and whether it's buildable."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "job": {"type": "string", "description": "Job path."},
            "builds_limit": {
                "type": "integer",
                "description": "How many recent builds to list (default 10).",
                "default": 10,
            },
        },
        "required": ["job"],
    },
}


def _handle_info(args: dict, **kwargs) -> str:
    job = (args.get("job") or "").strip()
    limit = int(args.get("builds_limit", 10))
    if not job:
        return tool_error("job is required")

    session, base = _session()
    if session is None:
        return tool_error("JENKINS_* env vars not set")

    jp = _job_path(job)
    url = f"{base}/{jp}/api/json"
    try:
        r = session.get(url, timeout=DEFAULT_TIMEOUT)
        if r.status_code == 404:
            return _error_with_suggestions(f"job not found: {job}", session, base, job)
        r.raise_for_status()
        d = r.json()

        # Extract parameter definitions if present
        params = []
        for pd in _parameter_definitions(d):
            params.append({
                "name": pd.get("name"),
                "type": pd.get("type"),
                "default": _redact_param_value(
                    pd.get("name"),
                    (pd.get("defaultParameterValue") or {}).get("value"),
                ),
                "description": pd.get("description"),
            })

        builds = [{"number": b["number"], "url": b["url"]} for b in (d.get("builds") or [])[:limit]]
        return tool_result({
            "job": job,
            "display_name": d.get("displayName"),
            "description": d.get("description"),
            "buildable": d.get("buildable"),
            "in_queue": d.get("inQueue"),
            "url": d.get("url"),
            "last_build": (d.get("lastBuild") or {}).get("number"),
            "last_successful_build": (d.get("lastSuccessfulBuild") or {}).get("number"),
            "last_failed_build": (d.get("lastFailedBuild") or {}).get("number"),
            "parameters": params,
            "recent_builds": builds,
        })
    except Exception as e:
        return tool_error(f"info error: {e}")


# ---------------------------------------------------------------------------
# jenkins_search  (recursive fuzzy find across folders)
# ---------------------------------------------------------------------------

JENKINS_SEARCH_SCHEMA = {
    "name": "jenkins_search",
    "description": (
        "Recursively search Jenkins folders for jobs matching a query. Use this "
        "when the user refers to a job loosely (e.g. 'release 2.5 buildall') "
        "instead of the full path. Returns buildable (non-disabled) matches with "
        "their full paths. Each query token must match (case-insensitive, "
        "non-alphanumeric-insensitive) somewhere in the path. Set under='Release' or "
        "'Main' to constrain the search root and avoid scanning the whole server. "
        "Pass an empty query together with under='<folder>' to list all jobs in that scope."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": (
                    "Space-separated tokens, all must match. E.g. 'backend nightly'. "
                    "Each token is matched case-insensitively against any segment of the job path. "
                    "May be empty only when under is provided, to list all jobs in scope."
                ),
            },
            "under": {
                "type": "string",
                "description": (
                    "Optional folder path to search under, e.g. 'Release' or 'Main'. "
                    "Omit to search from the Jenkins root."
                ),
            },
            "include_disabled": {
                "type": "boolean",
                "description": "Include disabled / non-buildable jobs (default false).",
                "default": False,
            },
            "max_depth": {
                "type": "integer",
                "description": "Max recursion depth (default 6).",
                "default": 6,
            },
            "limit": {
                "type": "integer",
                "description": "Max matches to return (default 20).",
                "default": 20,
            },
        },
        "required": ["query"],
    },
}


_FOLDER_CLASSES = {
    "com.cloudbees.hudson.plugins.folder.Folder",
    "jenkins.branch.OrganizationFolder",
    "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
}


def _norm(s: str) -> str:
    """Lowercase + strip non-alphanumeric for fuzzy token matching."""
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def _walk_search(session, base, under: str, tokens: list, max_depth: int,
                 limit: int, include_disabled: bool) -> list:
    """Pure search walker — returns list of match dicts. Used by both
    jenkins_search and the 404-fallback suggestion helper."""
    matches = []

    def walk(path: str, depth: int):
        if depth > max_depth or len(matches) >= limit:
            return
        jp = _job_path(path) if path else ""
        url = f"{base}/{jp}/api/json" if jp else f"{base}/api/json"
        try:
            r = session.get(
                url,
                params={"tree": "jobs[name,url,color,buildable,_class,disabled]"},
                timeout=DEFAULT_TIMEOUT,
            )
            if r.status_code != 200:
                return
            data = r.json()
        except Exception as e:
            logger.warning(f"search walk {path!r} failed: {e}")
            return
        for job in data.get("jobs") or []:
            name = job.get("name") or ""
            child_path = f"{path}/{name}" if path else name
            cls = job.get("_class") or ""
            is_folder = cls in _FOLDER_CLASSES or "Folder" in cls.split(".")[-1]
            if is_folder:
                walk(child_path, depth + 1)
                continue
            hay = _norm(child_path)
            if not all(t in hay for t in tokens):
                continue
            disabled = bool(job.get("disabled")) or job.get("color") == "disabled"
            buildable = job.get("buildable")
            if not include_disabled and (disabled or buildable is False):
                continue
            matches.append({
                "path": child_path,
                "url": job.get("url"),
                "buildable": buildable,
                "disabled": disabled,
                "color": job.get("color"),
            })
            if len(matches) >= limit:
                return

    walk(under, 0)
    return matches


def _handle_search(args: dict, **kwargs) -> str:
    query = (args.get("query") or "").strip()
    under = (args.get("under") or "").strip().strip("/")
    if not query and not under:
        return tool_error("query is required unless under is provided")
    include_disabled = bool(args.get("include_disabled", False))
    max_depth = int(args.get("max_depth", 6))
    limit = int(args.get("limit", 20))

    session, base = _session()
    if session is None:
        return tool_error("JENKINS_* env vars not set")

    tokens = [_norm(t) for t in query.split() if _norm(t)]
    if query and not tokens:
        return tool_error("query contains no usable tokens")

    matches = _walk_search(session, base, under, tokens, max_depth, limit, include_disabled)
    return tool_result({
        "query": query,
        "under": under or "(root)",
        "tokens": tokens,
        "match_count": len(matches),
        "matches": matches,
    })


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

_REQUIRES = ["JENKINS_BASE_URL", "JENKINS_USERNAME", "JENKINS_API_TOKEN"]

registry.register(
    name="jenkins_trigger",
    toolset="jenkins",
    schema=JENKINS_TRIGGER_SCHEMA,
    handler=_handle_trigger,
    check_fn=_check_env,
    requires_env=_REQUIRES,
    is_async=False,
    description="Trigger a Jenkins build",
    emoji="\U0001f528",  # hammer
)

registry.register(
    name="jenkins_status",
    toolset="jenkins",
    schema=JENKINS_STATUS_SCHEMA,
    handler=_handle_status,
    check_fn=_check_env,
    requires_env=_REQUIRES,
    is_async=False,
    description="Get Jenkins build status",
    emoji="\U0001f50d",  # magnifying glass
)

registry.register(
    name="jenkins_logs",
    toolset="jenkins",
    schema=JENKINS_LOGS_SCHEMA,
    handler=_handle_logs,
    check_fn=_check_env,
    requires_env=_REQUIRES,
    is_async=False,
    description="Fetch Jenkins build console log",
    emoji="\U0001f4dc",  # scroll
)

registry.register(
    name="jenkins_info",
    toolset="jenkins",
    schema=JENKINS_INFO_SCHEMA,
    handler=_handle_info,
    check_fn=_check_env,
    requires_env=_REQUIRES,
    is_async=False,
    description="Get Jenkins job info",
    emoji="\U00002139",  # info
)

registry.register(
    name="jenkins_search",
    toolset="jenkins",
    schema=JENKINS_SEARCH_SCHEMA,
    handler=_handle_search,
    check_fn=_check_env,
    requires_env=_REQUIRES,
    is_async=False,
    description="Fuzzy-search Jenkins jobs across folders",
    emoji="\U0001f50e",  # magnifying glass tilted right
)
