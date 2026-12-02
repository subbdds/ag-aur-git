import json
import urllib.parse
import urllib.request

from .config import (
    AI_REQUEST_TIMEOUT_SECONDS,
    DEEPSEEK_ENDPOINT,
    DEEPSEEK_REQUEST_TIMEOUT_SECONDS,
    GEMINI_ENDPOINT_BASE,
    USER_AGENT,
    VERDICT_ORDER,
    Config,
    provider_api_env_names,
)
from .models import BuildFile, Finding, PackageBuild, PackageScanResult, ScanResult
from .prompts import BATCH_SYSTEM_PROMPT, SYSTEM_PROMPT, build_batch_user_prompt, build_user_prompt
from .schemas import AI_RESPONSE_SCHEMA, BATCH_AI_RESPONSE_SCHEMA


def scan_with_ai(files: list[BuildFile], config: Config, cache_key: str) -> ScanResult | None:
    if not config.api_key:
        if config.require_ai:
            return api_failure_result(files, cache_key, missing_api_key_message(config))
        return None

    try:
        parsed = request_ai(config, SYSTEM_PROMPT, build_user_prompt(files), AI_RESPONSE_SCHEMA)
        result = validate_ai_result(parsed, files, cache_key)
        result.debug.append("AI request completed")
        result.debug.append(f"AI findings returned={len(result.findings)}")
        return result
    except OSError as exc:
        return api_failure_result(files, cache_key, f"AI request failed: {exc}")
    except (TypeError, ValueError, KeyError, IndexError):
        return api_failure_result(files, cache_key, "AI returned malformed output.")


def scan_package_group_with_ai(packages: list[PackageBuild], config: Config) -> list[PackageScanResult] | None:
    if not config.api_key:
        if config.require_ai:
            return batch_api_failure_results(packages, missing_api_key_message(config))
        return None

    try:
        parsed = request_ai(config, BATCH_SYSTEM_PROMPT, build_batch_user_prompt(packages), BATCH_AI_RESPONSE_SCHEMA)
        results = validate_batch_ai_result(parsed, packages)
        for result in results:
            result.result.debug.append("batch AI request completed")
            result.result.debug.append(f"AI findings returned={len(result.result.findings)}")
        return results
    except OSError as exc:
        return batch_api_failure_results(packages, f"AI request failed: {exc}")
    except (TypeError, ValueError, KeyError, IndexError):
        return batch_api_failure_results(packages, "AI returned malformed output.")


def missing_api_key_message(config: Config) -> str:
    names = " or ".join(provider_api_env_names(config.provider))
    provider = "DeepSeek" if config.provider == "deepseek" else "Google"
    return f"{provider} API key is required. Set {names} in the environment or secrets file."


def request_ai(config: Config, system_prompt: str, user_prompt: str, schema: dict) -> dict:
    headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
    if config.provider == "deepseek":
        url = DEEPSEEK_ENDPOINT
        timeout = DEEPSEEK_REQUEST_TIMEOUT_SECONDS
        headers["Authorization"] = f"Bearer {config.api_key}"
        payload = {
            "model": config.model,
            "messages": [
                {"role": "system", "content": f"{system_prompt}\n\nJSON schema:\n{json.dumps(schema)}"},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
            "thinking": {"type": "disabled"},
        }
    else:
        quoted_model = urllib.parse.quote(config.model, safe="")
        url = f"{GEMINI_ENDPOINT_BASE}/{quoted_model}:generateContent"
        timeout = AI_REQUEST_TIMEOUT_SECONDS
        headers["x-goog-api-key"] = config.api_key
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseSchema": schema,
            },
        }

    request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        api_response = json.loads(response.read(1024 * 1024).decode("utf-8"))
    if not isinstance(api_response, dict):
        raise ValueError("invalid AI response")

    if config.provider == "deepseek":
        choice = api_response["choices"][0]
        if choice["finish_reason"] != "stop":
            raise ValueError("incomplete DeepSeek response")
        output_text = choice["message"]["content"]
    else:
        output_text = extract_output_text(api_response)

    parsed = json.loads(output_text)
    if not isinstance(parsed, dict):
        raise ValueError("invalid AI output")
    return parsed


def batch_api_failure_results(packages: list[PackageBuild], reason: str) -> list[PackageScanResult]:
    return [
        PackageScanResult(package.name, api_failure_result(package.files, "", reason))
        for package in packages
    ]


def api_failure_result(files: list[BuildFile], cache_key: str, reason: str) -> ScanResult:
    first = files[0] if files else BuildFile("PKGBUILD", "")
    return ScanResult(
        verdict="Review",
        findings=[
            Finding(
                file=first.name,
                line=1,
                severity="Review",
                reason=reason,
                text="AI scan unavailable.",
            )
        ],
        summary="AI scan was unavailable or invalid, so manual review is required.",
        source="ai-fallback",
        cache_key=cache_key,
        debug=[reason],
    )


def extract_output_text(api_response: dict) -> str:
    if isinstance(api_response.get("output_text"), str):
        return api_response["output_text"]
    if isinstance(api_response.get("outputText"), str):
        return api_response["outputText"]

    texts: list[str] = []
    for step in api_response.get("steps", []):
        for part in step.get("content", []) if isinstance(step, dict) else []:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                texts.append(part["text"])
    if texts:
        return "".join(texts)

    candidate_texts: list[str] = []
    for candidate in api_response.get("candidates", []):
        content = candidate.get("content", {}) if isinstance(candidate, dict) else {}
        for part in content.get("parts", []) if isinstance(content, dict) else []:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                candidate_texts.append(part["text"])
    if candidate_texts:
        return "".join(candidate_texts)

    raise KeyError("output text not found")


def validate_ai_result(data: dict, files: list[BuildFile], cache_key: str) -> ScanResult:
    valid_files = {file.name for file in files}
    fallback_file_name = files[0].name if files else "PKGBUILD"
    verdict = data.get("verdict")
    if verdict not in VERDICT_ORDER:
        raise ValueError("invalid verdict")

    raw_findings = data.get("findings")
    if not isinstance(raw_findings, list) or not isinstance(data.get("summary"), str):
        raise ValueError("invalid findings or summary")

    findings: list[Finding] = []
    for item in raw_findings:
        if not isinstance(item, dict):
            raise ValueError("invalid finding")
        file_name = str(item.get("file", "PKGBUILD"))
        severity = item.get("severity", verdict)
        line = item.get("line", 1)
        reason = str(item.get("reason", "")).strip()

        if file_name not in valid_files:
            file_name = fallback_file_name
        if severity not in VERDICT_ORDER:
            severity = verdict
        if not isinstance(line, int) or line < 1:
            line = 1
        if not reason:
            reason = "Potentially risky PKGBUILD behavior."

        findings.append(
            Finding(
                file=file_name,
                line=line,
                severity=severity,
                reason=reason,
                text=line_text(files, file_name, line),
            )
        )

    return ScanResult(
        verdict=verdict,
        findings=findings,
        summary=str(data.get("summary", "")).strip() or verdict,
        source="ai",
        cache_key=cache_key,
    )


def validate_batch_ai_result(data: dict, packages: list[PackageBuild]) -> list[PackageScanResult]:
    package_by_name = {package.name: package for package in packages}
    seen: set[str] = set()
    results: list[PackageScanResult] = []
    raw_results = data.get("results")
    if not isinstance(raw_results, list):
        raise ValueError("invalid batch results")

    for item in raw_results:
        if not isinstance(item, dict):
            raise ValueError("invalid batch item")
        package_name = item.get("package")
        if package_name not in package_by_name or package_name in seen:
            raise ValueError("invalid package")
        seen.add(package_name)
        package = package_by_name[package_name]
        results.append(PackageScanResult(package_name, validate_ai_result(item, package.files, "")))

    if seen != set(package_by_name):
        raise ValueError("missing package result")
    return results


def line_text(files: list[BuildFile], file_name: str, line: int) -> str:
    for file in files:
        if file.name == file_name:
            lines = file.text.splitlines()
            if 1 <= line <= len(lines):
                return lines[line - 1].strip()
    return ""
