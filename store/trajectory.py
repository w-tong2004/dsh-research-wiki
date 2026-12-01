"""Fold selected logs into observed actions and outcomes, retaining raw source spans."""

from collections import deque
import json
import math
import re


_FAIL = re.compile(
    r"\b(?:errors?|failed|failure|exception|rollback|rolled back|not passed|not all tests? passed|no tests? passed|unsuccessful)\b|失败|报错|回滚|未通过",
    re.I,
)
_PASS = re.compile(
    r"\b(?:tests? (?:suite )?(?:passed|successful)|\d+ passed|build succeeded|verification passed|all checks passed|operation successful)\b|验证通过|测试通过|构建成功",
    re.I,
)
_EXIT = re.compile(r"\b(?:exit(?:ed with)?[ _-]?(?:code|status)?|returncode)\s*[:=]?\s*(-?\d+)\b", re.I)
_IGNORE = re.compile(
    r"^\s*(?:user|system|assistant|developer)(?:\s*[:：]|\s*>)|^\s*(?:expect(?:ed)?|if|assuming|should|目标|预期|如果)\b",
    re.I,
)
_NOISE = re.compile(r"^\s*(?:[|/\\-]|\d+%|(?:debug|trace|progress)[: ].*)\s*$", re.I)
_ZERO = re.compile(r"\b(?:0|no)\s+(?:failed|errors?|failures?)\b", re.I)
_NO_TESTS = re.compile(r"\b(?:0\s+passed|no tests (?:ran|collected))\b", re.I)
_CHECK = re.compile(r"(?:test|verify|lint|assert|check|validate|health|build|smoke|测试|验证|检查)", re.I)
_ACCEPTANCE = re.compile(
    r"^(?:task[ _-]+acceptance|whole[ _-]+task[ _-]+result|整项任务验收|整体验收)"
    r"\s*[:：=]\s*(passed|pass|success|failed|fail|failure|unknown|inconclusive|通过|成功|失败|不确定)"
    r"(?:\s*[|;；]\s*(.+))?$", re.I,
)
_WHOLE_RESULT = re.compile(
    r"(?:\b(?:the |this )?(?:whole |entire )?(?:task|issue|instance|project) (?:was |is |has been )?"
    r"(?:fully )?(?:resolved|completed successfully|accepted|passed)(?:\b|$)|"
    r"\b(?:all|every) (?:of the )?(?:task |project )?(?:acceptance criteria|acceptance tests|requirements) "
    r"(?:were |are |have been )?(?:met|passed|satisfied)\b|"
    r"(?:该|本|整项|整个|全部)?(?:任务|需求|验收项)(?:均|全部|最终|已经|已)*(?:验收通过|通过验收|全部达成|已解决)|"
    r"(?:全部|所有)(?:任务)?验收(?:条件|标准|用例|项)(?:均|全部|已经|已)*(?:满足|通过|达成))", re.I)
_UNCERTAIN = re.compile(
    r"\b(?:not|never|might|maybe|possibly|should|would|could|if|pending|unverified|partially|unlikely|unknown)\b"
    r"|未能|未通过|未解决|尚未|如果|可能|推测|待验收|待确认|部分通过", re.I)
_NEGATIVE_TERMINAL = re.compile(
    r"\b(?:task|issue|instance|acceptance|requirements?)\b.{0,45}\b(?:unresolved|failed|incomplete|pending|unknown|unverified|not (?:met|accepted|resolved|passed))\b"
    r"|(?:任务|验收|需求).{0,18}(?:未解决|未通过|待确认|待验收|不确定|失败)", re.I)


def _verdict_record(record, typ, role):
    if role in ("assistant", "developer", "system"):
        return None
    ident = record.get("instance_id") or record.get("task_id") or record.get("issue_id")
    if not isinstance(ident, (str,int)) or isinstance(ident,bool) or not str(ident).strip():
        return None
    scope = str(record.get("scope","")).lower()
    if scope and scope not in ("task", "instance", "issue", "whole_task", "end_to_end"):
        return None
    if record.get("is_error") is True or record.get("isError") is True:
        return False
    if str(record.get("status","")).lower() in ("failed","unresolved","error","inconclusive","partial"):
        return False
    # Some benchmark graders (e.g. per-instance reports) expose the terminal Boolean directly.
    if type(record.get("resolved")) is bool and (
            "instance_id" in record or typ in ("task_result","benchmark_result","grading_result","grader_result")):
        return record["resolved"]
    terminal_type = typ in ("task_result","benchmark_result","grading_result","grader_result",
                            "task_acceptance","acceptance_result","human_review","human_acceptance")
    evidence = any(record.get(k) for k in ("evidence","checks","tests","criteria","report","report_path",
                                            "artifact","grader","verification","receipt"))
    if not (terminal_type or scope) or not evidence:
        return None
    outcome = record.get("outcome",record.get("status",record.get("passed",record.get("success"))))
    if type(outcome) is bool:
        return outcome
    if isinstance(outcome,str):
        return outcome.strip().lower() in ("success","passed","pass","resolved","accepted","通过","成功")
    score = record.get("score")
    cutoff = record.get("pass_threshold", record.get("max_score"))
    if all(type(x) in (int,float) and math.isfinite(x) for x in (score,cutoff)):
        if "pass_threshold" not in record:
            return score == cutoff
        return score <= cutoff if record.get("lower_is_better") is True or record.get("higher_is_better") is False else score >= cutoff
    return None


def _outcome(line):
    if _IGNORE.match(line):
        return None
    line = _ZERO.sub("", line)
    if _NEGATIVE_TERMINAL.search(line):
        return "failure"
    if _UNCERTAIN.search(line) and re.search(r"\b(?:end.to.end|task|issue|instance|acceptance)\b|任务|验收", line, re.I):
        return "failure"
    if _FAIL.search(line):
        return "failure"
    acceptance = _ACCEPTANCE.fullmatch(line.strip())
    if acceptance:
        return "success" if acceptance[1].lower() in ("pass", "passed", "success", "通过", "成功") else "failure"
    if _WHOLE_RESULT.search(line) and not _UNCERTAIN.search(line):
        return "success"
    exit_status = _EXIT.search(line)
    if exit_status:
        return "execution_success" if int(exit_status[1]) == 0 and not _FAIL.search(line) else "failure"
    if _PASS.search(line) and not _NO_TESTS.search(line):
        return "success"
    return None


def _text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(_text(part) for part in value)
    if isinstance(value, dict):
        for name in ("stdout", "stderr", "output", "content", "text", "message", "result"):
            if name in value:
                return _text(value[name])
    return ""


def _events(record):
    if not isinstance(record, dict):
        return
    role = str(record.get("role", "")).lower()
    typ = (
        str(record.get("type", record.get("event", "")))
        .lower()
        .replace("-", "_")
        .replace(".", "_")
        .replace("/", "_")
    )
    verdict = _verdict_record(record, typ, role)
    if verdict is not None:
        yield "verdict", str(record.get("instance_id") or record.get("task_id") or record.get("issue_id")), "success" if verdict else "failure"
        return
    if role in ("human","reviewer","user"):
        for line in _text(record).splitlines():
            if (_WHOLE_RESULT.search(line) or _NEGATIVE_TERMINAL.search(line)) and not _IGNORE.match(line):
                yield "reviewer", line.strip(), _outcome(line.strip())
    data = record.get("data")
    if typ in ("tool_result", "tool_call") and isinstance(data, dict):
        if typ == "tool_result" and isinstance(data.get("message"), dict):
            yield from _events({**data["message"], "type": typ})
            if data.get("error") is not None:
                yield "observed", str(data["error"]), "failure"
        else:
            yield from _events({**data, "type": typ})
        return
    payload = record.get("payload")
    msg = record.get("message")
    if isinstance(payload, dict) and not role:
        yield from _events(payload)
    if isinstance(msg, dict) and not role:
        yield from _events(msg)
    if role in ("assistant", "user", "developer", "system") or typ in (
        "assistant",
        "reasoning",
        "analysis",
    ):
        # Only tool calls are observable actions inside assistant messages; prose cannot verify an outcome.
        for item in record.get("tool_calls", []) if isinstance(record.get("tool_calls"), list) else []:
            if isinstance(item, dict):
                yield from _events({**item, "type": "tool_call"})
        if isinstance(record.get("content"), list):
            for item in record["content"]:
                if isinstance(item, dict) and item.get("type") in (
                    "tool_use",
                    "tool_call",
                    "function_call",
                ):
                    yield from _events(item)
        return
    if typ in ("tool_call", "function_call", "tool_use", "command", "command_started", "tool_start"):
        fn = record.get("function", record)
        if not isinstance(fn, dict):
            return
        args = fn.get("arguments", fn.get("args", fn.get("input", {})))
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                pass
        command = args.get("command", args.get("cmd", "")) if isinstance(args, dict) else args
        label = str(command or fn.get("name", fn.get("toolName", ""))).strip()
        if label:
            yield "action", label, None
        return
    observed = role in ("tool", "toolresult", "tool_result", "function") or typ in (
        "tool_result",
        "tool_output",
        "tool_completed",
        "function_call_output",
        "command_result",
        "command_completed",
        "experiment_result",
        "test_result",
        "verification_result",
        "job_result",
        "toolresult",
    )
    if not observed:
        return
    result = record.get("result") if isinstance(record.get("result"), dict) else {}
    explicit = None
    for name in ("exit_code", "exitCode", "returncode", "exit_status"):
        code = record.get(name, result.get(name))
        if type(code) is int:
            explicit = ("execution_success" if code == 0 else "failure", f"{name}={code}")
            break
    observed_failure = False
    for line in _text(record).splitlines():
        if line.strip():
            state = _outcome(line)
            observed_failure |= state == "failure"
            yield "observed", line.strip(), state
    if explicit and explicit[0] == "execution_success" and observed_failure:
        explicit = None
    if record.get("is_error") is True or record.get("isError") is True:
        field = "isError" if record.get("isError") is True else "is_error"
        explicit = ("failure", field + "=true")
    if isinstance(record.get("content"), list) and any(
        isinstance(block, dict) and block.get("isError") is True for block in record["content"]
    ):
        explicit = ("failure", "isError=true")
    if explicit:
        yield "observed", explicit[1], explicit[0]


_DECODER = json.JSONDecoder()


def _space(text, i, end):
    while i < end and text[i].isspace():
        i += 1
    return i


def _json_events(text, obj, left, right):
    array_start = left if isinstance(obj, list) else None
    if isinstance(obj, dict) and any(isinstance(obj.get(k), list) for k in ("messages", "events", "turns")):
        pos = _space(text, left + 1, right)
        while pos < right and text[pos] != "}":
            key, pos = _DECODER.raw_decode(text, pos)
            pos = _space(text, _space(text, pos, right) + 1, right)
            if key in ("messages", "events", "turns") and text[pos] == "[":
                array_start = pos
                break
            _, pos = _DECODER.raw_decode(text, pos)
            pos = _space(text, pos, right)
            if text[pos] == ",":
                pos = _space(text, pos + 1, right)
    if array_start is not None:
        pos = _space(text, array_start + 1, right)
        while pos < right and text[pos] != "]":
            child, end = _DECODER.raw_decode(text, pos)
            yield from _json_events(text, child, pos, end)
            pos = _space(text, end, right)
            if text[pos] == ",":
                pos = _space(text, pos + 1, right)
        return
    for role, line, state in _events(obj):
        if role == "verdict":
            # Keep the actual scope, task ID, grade and supporting fields together in the receipt.
            if right - left <= 16384:
                yield role, text[left:right], state, left, right
            continue
        if right - left <= 2400:
            yield role, line, state, left, right
            continue
        # Retain a verifiable part of very long stdout or JSON messages.
        literal = json.dumps(line[:350], ensure_ascii=False)[1:-1]
        offset = text.find(literal, left, right)
        if offset < 0 and "=" in line:
            field, _, value = line.partition("=")
            match = re.search(
                r'"' + re.escape(field) + r'"\s*:\s*' + re.escape(value) + r"\b", text[left:right]
            )
            if match:
                yield role, line, state, left + match.start(), left + match.end()
        elif offset >= 0:
            yield role, line, state, offset, offset + len(literal)


def _records(text, start, end):
    pos = start
    while pos < end:
        pos = _space(text, pos, end)
        if pos >= end:
            break
        if text[pos] in "{[":
            try:
                obj, right = _DECODER.raw_decode(text, pos)
            except ValueError:
                obj = None
            else:
                if right > end:
                    break
                yield from _json_events(text, obj, pos, right)
                pos = right
                continue
        newline = text.find("\n", pos, end)
        next_pos = end if newline < 0 else newline + 1
        raw = text[pos:next_pos]
        line = raw.strip()
        left, right = pos, pos + len(raw.rstrip("\r\n"))
        pos = next_pos
        if not line or _NOISE.fullmatch(line):
            continue
        if not _IGNORE.match(line) and not line.startswith(("{", '[{"', '"')):
            yield "log", line, _outcome(line), left, right


def fold(text, start, end):
    recent = deque(maxlen=6)
    last_state = None
    turning = None
    final = None
    steps = []
    previous = None
    command = ""
    failure = None
    # Parse the enclosing record before applying offsets. A selected substring
    # may drop a negation or be part of a conversational JSON message.
    for role, line, state, left, right in _records(text, 0, len(text)):
        if left < start or right > end:
            continue
        if _NOISE.match(line) or (role, line, state) == previous:
            continue
        previous = role, line, state
        event = (line[:350], left, right)
        if role == "action" or (role == "log" and not state):
            command = line
        if state == "execution_success":
            state = "success" if _CHECK.search(command) else None
        if state:
            if state != last_state:
                turning = (failure if last_state == "failure" else None) or final
            if state == "failure" and (
                last_state != "failure" or _FAIL.search(line) and not line.startswith("isError=")
            ):
                failure = event
            final = event
            last_state = state
            steps = list(recent)
        if role == "action" or role == "log" or state:
            recent.append(event)
    if not final:
        raise ValueError("Select an observed tool or test result with an explicit success or failure")
    trigger = turning or (steps[0] if steps else final)
    selected = [trigger, *steps, final]
    return {
        "outcome": last_state,
        "outcome_range": (final[1], final[2]),
        "trigger": trigger[0],
        "steps": list(dict.fromkeys(v[0] for v in steps)),
        "result": final[0],
        "ranges": list(dict.fromkeys((v[1], v[2]) for v in selected)),
    }


def accepted(text, start=0, end=None):
    """Validate an observed terminal whole-task acceptance and the selected evidence window."""
    end = len(text) if end is None else end
    final = None
    checked = False
    command = ""
    grader_task = None
    for role, line, state, left, right in _records(text, 0, len(text)):
        match = _ACCEPTANCE.fullmatch(line.strip()) if role in ("log", "observed") else None
        natural = role in ("log","observed","reviewer") and _WHOLE_RESULT.search(line) and not _UNCERTAIN.search(line)
        if role == "verdict":
            obj = json.loads(line)
            ident = next(i for r,i,_ in _events(obj) if r=="verdict")
            if grader_task is not None and grader_task!=ident:
                raise ValueError("Select one independently graded whole-task execution per source")
            grader_task = ident
            final = (left,right) if state=="success" else None
            checked = state=="success"
        elif match or natural:
            final = (left, right) if state == "success" and checked else None
        elif state == "failure" or role == "action":
            final = None
            if state == "failure":
                checked = False
            if role == "action":
                command = line
                checked = False
        elif state == "success" or state == "execution_success" and _CHECK.search(command):
            checked = True
    if final is None or final[0] < start or final[1] > end:
        raise ValueError("失败执行轨迹或缺少整项验收。Select an observed whole-task acceptance result; partial checks are insufficient.")
    trace = fold(text, start, end)
    if trace["outcome"] != "success":
        raise ValueError("The complete selected execution did not pass acceptance")
    return trace


def structured_log(text):
    """Identify serialized tool logs or plaintext terminal grading records carried as notes."""
    if not text.lstrip().startswith(("{", "[")):
        return any(_ACCEPTANCE.fullmatch(line.strip()) for line in text.splitlines())
    return any(role in ("observed", "action", "verdict") for role, *_ in _records(text, 0, len(text)))
