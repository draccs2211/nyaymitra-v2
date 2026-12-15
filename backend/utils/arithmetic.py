"""
Checks the sums written in an answer.

gpt-4o-mini wrote "(26000 / 30) * 15 * 7 = 1,30,000" in a gratuity answer (2026-12-16; it is 91,000). Every
"expression = number" in the text is worked out here, so a wrong result is asked again or flagged, never shown
as if it were right. Only plain arithmetic is read; anything with words inside the expression is left alone.
"""
import ast
import re
from fractions import Fraction
from typing import List, NamedTuple, Optional

_EXPRESSION_END = re.compile(r"[\d.+\-*/() ]+$")
_EXPRESSION_START = re.compile(r"^[\d.+\-*/() ]+")
_DATE = re.compile(r"\d{1,2}\s*[-/]\s*\d{1,2}\s*[-/]\s*\d{2,4}|\d{4}\s*-\s*\d{1,2}\s*-\s*\d{1,2}")
_UNITS = {"lakh": 100_000, "lakhs": 100_000, "लाख": 100_000, "crore": 10_000_000, "crores": 10_000_000, "करोड़": 10_000_000}


class WrongSum(NamedTuple):
    expression: str
    stated: str
    correct: str

    def __str__(self) -> str:
        return f"{self.expression} = {self.stated} (it comes to {self.correct})"


def _plain(text: str) -> str:
    text = text.translate(str.maketrans("०१२३४५६७८९×÷–−", "0123456789*/--"))
    text = re.sub(r"(?<=\d)\s*[xX]\s*(?=[\d(])|(?<=\))\s*[xX]\s*(?=[\d(])", " * ", text)
    text = re.sub(r"(?i)₹|\brs\b\.?|\binr\b", " ", text)
    text = re.sub(r"(?<=\d)/-", "", text)           # "5,000/-"
    return re.sub(r"(?<=\d),(?=\d)", "", text)


def _value(expression: str) -> Optional[Fraction]:
    """The value of a plain sum, None when it is not one."""
    def walk(node) -> Fraction:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return Fraction(str(node.value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            v = walk(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            a, b = walk(node.left), walk(node.right)
            return (a + b if isinstance(node.op, ast.Add) else a - b if isinstance(node.op, ast.Sub)
                    else a * b if isinstance(node.op, ast.Mult) else a / b)
        raise ValueError("not plain arithmetic")
    try:
        return walk(ast.parse(expression.strip(), mode="eval").body)
    except (ValueError, SyntaxError, ZeroDivisionError, RecursionError, MemoryError):
        return None


def _indian(value: Fraction) -> str:
    """1,30,000 / 866.67"""
    sign, value = ("-" if value < 0 else ""), abs(value)
    whole, _, cents = f"{float(value):.2f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    head = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head)
    return sign + (f"{head},{tail}" if head else tail) + (f".{cents}" if cents != "00" else "")


def _tolerance(stated: str, scale: int) -> Fraction:
    """One unit of the last digit written: 0.33 stands for 1/3, 91,000 for 91,000.35."""
    decimals = len(stated.split(".", 1)[1]) if re.fullmatch(r"\d+\.\d+", stated) else 0
    return Fraction(scale, 10 ** decimals)


def find_wrong_sums(texts: List[str]) -> List[WrongSum]:
    wrong: List[WrongSum] = []
    for text in texts:
        for line in (text or "").split("\n"):
            parts = re.split(r"(?<![<>!=])=(?!=)", _plain(line))
            for left, right in zip(parts, parts[1:]):
                end, start = _EXPRESSION_END.search(left), _EXPRESSION_START.match(right.lstrip())
                if not end or not start:
                    continue
                expression, stated = end.group().strip(), start.group().strip().rstrip(".+-*/( ")
                if not re.search(r"[+\-*/]", expression.lstrip("+-")) or _DATE.search(expression) or _DATE.search(stated):
                    continue
                unit = re.match(r"\s*(\S+)", right.lstrip()[start.end():])
                scale = _UNITS.get((unit.group(1).lower().strip(".,;") if unit else ""), 1)
                a, b = _value(expression), _value(stated)
                if a is None or b is None:
                    continue
                # a fraction on the right ("1/5 + 1/20 = 1/4") has to be exact
                allowed = Fraction(0) if re.search(r"[+*/]", stated) else _tolerance(stated, scale)
                if allowed >= 1 and abs(a) < 20:
                    allowed = Fraction(1, 100)         # "1 + 1 + 1 + 1 = 5" is wrong, not rounded
                if abs(a - b * scale) > allowed:
                    found = WrongSum(expression, right.lstrip()[:start.end()].strip().rstrip(".+-*/( "), _indian(a))
                    if found not in wrong:
                        wrong.append(found)
    return wrong
