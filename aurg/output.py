import os
import shutil
import sys
import textwrap

from .models import PackageScanResult, ScanResult


VERDICT_COLORS = {"Safe": "32", "Review": "33", "Dangerous": "31"}


def verdict_label(verdict: str) -> str:
    label = f"[{verdict.upper()}]"
    color = VERDICT_COLORS.get(verdict)
    if color and sys.stdout.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb":
        return f"\033[1;{color}m{label}\033[0m"
    return label


def print_result(result: ScanResult, full_output: bool = False, *, target: str = "Scan") -> None:
    width = max(24, min(96, shutil.get_terminal_size().columns))
    print()
    print(f"== {target}  {verdict_label(result.verdict)}  ({result.source})")
    if result.summary:
        print_wrapped(result.summary, width, "  ")

    findings_by_file = {}
    for finding in result.findings:
        findings_by_file.setdefault(finding.file, []).append(finding)

    for filename, findings in findings_by_file.items():
        print()
        print(f"  {filename}")
        for finding in sorted(findings, key=lambda item: item.line):
            print(f"    {verdict_label(finding.severity)} line {finding.line}")
            if finding.text:
                print(textwrap.indent(finding.text, "      | "))
            print_wrapped(finding.reason, width, "      ")

    if full_output:
        print()
        print("  Debug")
        print(f"    Cache key: {result.cache_key or '(none)'}")
        print(f"    Findings: {len(result.findings)}")
        for item in result.debug:
            print_wrapped(item, width, "    - ", "      ")


def print_wrapped(text: str, width: int, indent: str, next_indent: str | None = None) -> None:
    print(textwrap.fill(text, width, initial_indent=indent, subsequent_indent=next_indent or indent))


def print_package_result(result: PackageScanResult, full_output: bool = False) -> None:
    print_result(result.result, full_output, target=result.package)


def confirm_continue() -> bool:
    try:
        answer = input("Continue anyway? [y/N] ")
    except EOFError:
        return False
    return answer.strip().lower() in {"y", "yes", "д", "н"}


def confirm_update_continue(review_count: int) -> bool:
    try:
        answer = input(f"Continue with {review_count} package(s) requiring review? [y/N] ")
    except EOFError:
        return False
    return answer.strip().lower() in {"y", "yes", "д", "н"}


def exit_code_for_verdict(verdict: str) -> int:
    return 0 if verdict == "Safe" else 1
