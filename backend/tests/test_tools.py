import pytest

from app.tools.calculator import calculate, try_direct


@pytest.mark.parametrize("q,expected", [
    ("What is 17*23+4?", "395"),
    ("calculate 15% of 240", "36"),
    ("2^10", "1024"),
    ("what is (3+4)*12 / 7", "12"),
    ("12 x 12", "144"),
    ("1,250 * 0.18 + 45", "270"),
])
def test_direct_math(q, expected):
    res = try_direct(q)
    assert res is not None and res[1] == expected


@pytest.mark.parametrize("q", ["capital of France", "how many days in 3 weeks", "what is 42", "E22 error"])
def test_not_direct(q):
    assert try_direct(q) is None


def test_symbolic():
    assert calculate("solve(Eq(3*x-7, 20), x)") == "[9]"
    assert calculate("factorial(10)") == "3628800"
    assert calculate("sqrt(2)*10").startswith("14.142")


@pytest.mark.parametrize("bad", ['__import__("os")', "open('x')", "lambda: 1"])
def test_blocked(bad):
    with pytest.raises(Exception):
        calculate(bad)
