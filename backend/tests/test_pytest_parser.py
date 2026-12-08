import json

from app.services.pytest_parser import parse_pytest_output
from app.services.sandbox_executor import PYTEST_REPORT_MARKER


def _with_report(stdout: str, payload: dict) -> str:
    return f"{stdout}\n{PYTEST_REPORT_MARKER}{json.dumps(payload)}"


def test_parse_structured_passed_failed_skipped_error() -> None:
    raw = _with_report(
        "tests/test_app.py::test_ok PASSED\ntests/test_app.py::test_fail FAILED\n",
        {
            "exit_code": 1,
            "xml_present": True,
            "suites": [{"tests": 4, "failures": 1, "errors": 1, "skipped": 1}],
            "cases": [
                {"classname": "tests.test_app", "name": "test_ok", "status": "passed", "duration": "0.01", "message": ""},
                {"classname": "tests.test_app", "name": "test_fail", "status": "failed", "duration": "0.01", "message": "assert 1 == 2"},
                {"classname": "tests.test_app", "name": "test_skip", "status": "skipped", "duration": "0.00", "message": "skip reason"},
                {"classname": "tests.test_app", "name": "test_err", "status": "error", "duration": "0.01", "message": "fixture failed"},
            ],
        },
    )
    parsed = parse_pytest_output(stdout=raw, stderr="", exit_code=1, timed_out=False)
    assert PYTEST_REPORT_MARKER not in parsed.clean_stdout
    assert parsed.total_tests == 4
    assert parsed.passed_tests == 1
    assert parsed.failed_tests == 1
    assert parsed.skipped_tests == 1
    assert parsed.error_tests == 1
    assert parsed.passed_all is False


def test_parse_all_passed() -> None:
    raw = _with_report(
        "tests/test_app.py::test_a PASSED\ntests/test_app.py::test_b PASSED\n",
        {
            "exit_code": 0,
            "xml_present": True,
            "suites": [{"tests": 2, "failures": 0, "errors": 0, "skipped": 0}],
            "cases": [
                {"classname": "tests.test_app", "name": "test_a", "status": "passed", "duration": "0.01", "message": ""},
                {"classname": "tests.test_app", "name": "test_b", "status": "passed", "duration": "0.01", "message": ""},
            ],
        },
    )
    parsed = parse_pytest_output(stdout=raw, stderr="", exit_code=0, timed_out=False)
    assert parsed.passed_all is True
    assert parsed.total_tests == 2
    assert parsed.passed_tests == 2


def test_zero_tests_collected_never_counts_as_success() -> None:
    raw = _with_report(
        "collected 0 items\n",
        {
            "exit_code": 5,
            "xml_present": True,
            "suites": [{"tests": 0, "failures": 0, "errors": 0, "skipped": 0}],
            "cases": [],
        },
    )
    parsed = parse_pytest_output(stdout=raw, stderr="", exit_code=5, timed_out=False)
    assert parsed.zero_tests_collected is True
    assert parsed.total_tests == 0
    assert parsed.passed_all is False


def test_collection_error_and_timeout() -> None:
    col_stdout = "ERROR collecting tests/test_broken.py\nSyntaxError: invalid syntax\n"
    col_parsed = parse_pytest_output(stdout=col_stdout, stderr="", exit_code=2, timed_out=False)
    assert col_parsed.collection_error is True
    assert col_parsed.error_tests >= 1
    assert col_parsed.passed_all is False

    to_parsed = parse_pytest_output(
        stdout="partial",
        stderr="Execution timed out after 15s.",
        exit_code=None,
        timed_out=True,
    )
    assert to_parsed.timed_out is True
    assert to_parsed.error_tests == 1
    assert to_parsed.passed_all is False
