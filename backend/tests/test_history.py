from app.core.engine import ChatTurn, RunRequest, format_history


def test_history_is_short_and_trimmed():
    turns = [ChatTurn(role="user" if i % 2 == 0 else "assistant", content=f"msg{i} " + "x" * 2000) for i in range(10)]
    h = format_history(turns)
    lines = h.split("\n")
    assert len(lines) == 4                       # only the last 2 exchanges
    assert lines[0].startswith("USER: msg6")
    assert all(len(line) < 380 for line in lines)  # each turn truncated


def test_request_accepts_history_and_defaults_empty():
    assert RunRequest(query="hi").history == []
    r = RunRequest(query="and when?", history=[{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}])
    assert format_history(r.history) == "USER: q\nASSISTANT: a"
