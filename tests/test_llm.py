"""Tests for jobfit.llm: shell-driven LLM calls and JSON extraction."""

from __future__ import annotations

import pytest

from jobfit.llm import extract_json, run_llm


class TestRunLlm:
    def test_cat_echoes_stdin(self):
        # A real shell command: `cat` copies its stdin to stdout.
        assert run_llm("cat", "hello prompt") == "hello prompt"

    def test_command_can_transform_input(self):
        # Pipeline proves the prompt flows through an actual shell command.
        assert run_llm("tr a-z A-Z", "abc") == "ABC"

    def test_nonzero_exit_raises_runtime_error(self):
        with pytest.raises(RuntimeError) as excinfo:
            run_llm("exit 3", "ignored")
        assert "3" in str(excinfo.value)

    def test_false_command_raises_runtime_error_with_stderr(self):
        with pytest.raises(RuntimeError) as excinfo:
            run_llm("false", "x")
        assert "false" in str(excinfo.value)

    def test_stderr_tail_included_in_error(self):
        with pytest.raises(RuntimeError) as excinfo:
            run_llm("echo boom >&2; exit 1", "x")
        assert "boom" in str(excinfo.value)

    def test_timeout_raises_timeout_error(self):
        with pytest.raises(TimeoutError):
            run_llm("sleep 5", "x", timeout=1)


class TestExtractJson:
    def test_bare_object(self):
        assert extract_json('{"a": 1}') == {"a": 1}

    def test_bare_array(self):
        assert extract_json('[1, 2, 3]') == [1, 2, 3]

    def test_fenced_object(self):
        text = "```json\n{\"score\": 90}\n```"
        assert extract_json(text) == {"score": 90}

    def test_fenced_array(self):
        text = "```\n[{\"index\": 0}]\n```"
        assert extract_json(text) == [{"index": 0}]

    def test_prose_around_object(self):
        text = 'Sure! Here is the JSON: {"a": {"b": 2}} hope that helps'
        assert extract_json(text) == {"a": {"b": 2}}

    def test_braces_inside_strings(self):
        text = 'prefix {"code": "a } { b", "n": 1} suffix'
        assert extract_json(text) == {"code": "a } { b", "n": 1}

    def test_escaped_quotes_inside_strings(self):
        text = 'noise {"msg": "say \\"hi\\"", "ok": true} noise'
        assert extract_json(text) == {"msg": 'say "hi"', "ok": True}

    def test_first_of_multiple_objects_wins(self):
        text = '{"x": 1} trailing {"x": 2}'
        assert extract_json(text) == {"x": 1}

    def test_no_json_raises_value_error(self):
        with pytest.raises(ValueError):
            extract_json("there is nothing structured here")

    def test_lone_unbalanced_brace_raises(self):
        with pytest.raises(ValueError):
            extract_json('{"a": 1')

    def test_nested_array_in_prose(self):
        text = 'Result: [{"index": 2, "score": 55}, {"index": 1, "score": 80}] done'
        assert extract_json(text) == [
            {"index": 2, "score": 55},
            {"index": 1, "score": 80},
        ]
