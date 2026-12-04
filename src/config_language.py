from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from typing import Any


NUMBER_RE = re.compile(r"[+-]?\d+\.\d+")
NAME_RE = re.compile(r"[_A-Z][_a-zA-Z0-9]*")

TWO_CHARACTER_TOKENS = {
    "->": "ARROW",
    "=>": "FAT_ARROW",
}

ONE_CHARACTER_TOKENS = {
    "{": "LBRACE",
    "}": "RBRACE",
    "(": "LPAREN",
    ")": "RPAREN",
    ",": "COMMA",
    "$": "DOLLAR",
}

ESCAPES = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "\\": "\\",
    "'": "'",
}


class ConfigSyntaxError(Exception):

    def __init__(self, message: str, line: int, column: int) -> None:
        self.message = message
        self.line = line
        self.column = column
        super().__init__(f"line {line}, column {column}: {message}")


@dataclass(frozen=True)
class Token:

    kind: str
    value: Any
    line: int
    column: int


class Lexer:

    def __init__(self, source: str) -> None:
        self.source = source
        self.position = 0
        self.line = 1
        self.column = 1

    def _advance(self, count: int = 1) -> None:
        for _ in range(count):
            if self.position >= len(self.source):
                return
            if self.source[self.position] == "\n":
                self.line += 1
                self.column = 1
            else:
                self.column += 1
            self.position += 1

    def _error(
        self, message: str, line: int, column: int
    ) -> ConfigSyntaxError:
        return ConfigSyntaxError(message, line, column)

    def _read_escape(self) -> str:
        escape_line = self.line
        escape_column = self.column
        self._advance()
        if self.position >= len(self.source):
            raise self._error(
                "unfinished escape sequence",
                escape_line,
                escape_column,
            )
        escaped_char = self.source[self.position]
        if escaped_char not in ESCAPES:
            raise self._error(
                f"unsupported escape sequence \\{escaped_char}",
                escape_line,
                escape_column,
            )
        self._advance()
        return ESCAPES[escaped_char]

    def _read_string(self) -> Token:
        start_line = self.line
        start_column = self.column
        self._advance()
        characters: list[str] = []

        while self.position < len(self.source):
            char = self.source[self.position]

            if char == "'":
                self._advance()
                return Token(
                    "STRING",
                    "".join(characters),
                    start_line,
                    start_column,
                )

            if char == "\n":
                raise self._error(
                    "a string cannot contain an unescaped newline",
                    self.line,
                    self.column,
                )

            if char == "\\":
                characters.append(self._read_escape())
                continue

            characters.append(char)
            self._advance()

        raise self._error(
            "unterminated string", start_line, start_column
        )

    def _skip_whitespace(self) -> bool:
        if self.source[self.position].isspace():
            self._advance()
            return True
        return False

    def _skip_comment(self) -> bool:
        if not self.source.startswith("#{", self.position):
            return False
        comment_line = self.line
        comment_column = self.column
        self._advance(2)
        while self.position < len(self.source):
            if self.source.startswith("}#", self.position):
                self._advance(2)
                return True
            self._advance()
        raise self._error(
            "unterminated multiline comment",
            comment_line,
            comment_column,
        )

    def _read_operator(self) -> Token | None:
        operator = self.source[self.position : self.position + 2]
        kind = TWO_CHARACTER_TOKENS.get(operator)
        if kind is None:
            return None
        token = Token(kind, operator, self.line, self.column)
        self._advance(2)
        return token

    def _read_table_keyword(self) -> Token | None:
        if not self.source.startswith("table", self.position):
            return None
        end = self.position + len("table")
        if end < len(self.source):
            next_char = self.source[end]
            if next_char.isascii() and (
                next_char.isalnum() or next_char == "_"
            ):
                return None
        token = Token("TABLE", "table", self.line, self.column)
        self._advance(len("table"))
        return token

    def _read_number(self) -> Token | None:
        match = NUMBER_RE.match(self.source, self.position)
        if match is None:
            return None
        text = match.group(0)
        token = Token("NUMBER", float(text), self.line, self.column)
        self._advance(len(text))
        return token

    def _read_name(self) -> Token | None:
        match = NAME_RE.match(self.source, self.position)
        if match is None:
            return None
        text = match.group(0)
        kind = "TABLE" if text == "table" else "NAME"
        token = Token(kind, text, self.line, self.column)
        self._advance(len(text))
        return token

    def _read_punctuation(self) -> Token | None:
        char = self.source[self.position]
        kind = ONE_CHARACTER_TOKENS.get(char)
        if kind is None:
            return None
        token = Token(kind, char, self.line, self.column)
        self._advance()
        return token

    def _read_token(self) -> Token:
        if self.source[self.position] == "'":
            return self._read_string()
        for reader in (
            self._read_operator,
            self._read_table_keyword,
            self._read_number,
            self._read_name,
            self._read_punctuation,
        ):
            token = reader()
            if token is not None:
                return token
        char = self.source[self.position]
        raise self._error(
            f"unexpected character {char!r}", self.line, self.column
        )

    def tokenize(self) -> list[Token]:
        tokens: list[Token] = []
        while self.position < len(self.source):
            if self._skip_whitespace():
                continue
            if self._skip_comment():
                continue
            tokens.append(self._read_token())
        tokens.append(Token("EOF", None, self.line, self.column))
        return tokens


class Parser:

    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.position = 0
        self.constants: dict[str, Any] = {}

    @property
    def current(self) -> Token:
        return self.tokens[self.position]

    def _advance(self) -> Token:
        token = self.current
        if token.kind != "EOF":
            self.position += 1
        return token

    def _accept(self, kind: str) -> Token | None:
        if self.current.kind == kind:
            return self._advance()
        return None

    def _expect(self, kind: str, description: str | None = None) -> Token:
        token = self._accept(kind)
        if token is None:
            expected = description or kind.lower().replace("_", " ")
            raise ConfigSyntaxError(
                f"expected {expected}, "
                f"found {self._describe(self.current)}",
                self.current.line,
                self.current.column,
            )
        return token

    @staticmethod
    def _describe(token: Token) -> str:
        if token.kind == "EOF":
            return "end of input"
        if token.kind == "STRING":
            return "a string"
        if token.kind == "NUMBER":
            return "a number"
        if token.kind == "NAME":
            return f"name {token.value!r}"
        return repr(token.value)

    def parse_document(self) -> Any:
        if self.current.kind == "EOF":
            raise ConfigSyntaxError(
                "input is empty; expected a configuration value",
                self.current.line,
                self.current.column,
            )

        while True:
            value = self.parse_value()

            if self._accept("ARROW"):
                name_token = self._expect(
                    "NAME", "constant name after '->'"
                )
                name = name_token.value
                if name in self.constants:
                    raise ConfigSyntaxError(
                        f"constant {name!r} is already declared",
                        name_token.line,
                        name_token.column,
                    )
                self.constants[name] = value
                if self.current.kind == "EOF":
                    raise ConfigSyntaxError(
                        "expected a root configuration value "
                        "after constant declarations",
                        self.current.line,
                        self.current.column,
                    )
                continue

            if self.current.kind != "EOF":
                raise ConfigSyntaxError(
                    "unexpected content after the root value",
                    self.current.line,
                    self.current.column,
                )
            return value

    def parse_value(self) -> Any:
        token = self.current

        if self._accept("NUMBER"):
            return token.value
        if self._accept("STRING"):
            return token.value
        if self.current.kind == "LBRACE":
            return self.parse_array()
        if self.current.kind == "TABLE":
            return self.parse_dictionary()
        if self.current.kind == "DOLLAR":
            return self.parse_constant_reference()

        raise ConfigSyntaxError(
            "expected a number, string, array, dictionary or constant "
            "reference",
            token.line,
            token.column,
        )

    def parse_array(self) -> list[Any]:
        self._expect("LBRACE")
        values: list[Any] = []

        if self._accept("RBRACE"):
            return values

        while True:
            values.append(self.parse_value())
            if self._accept("COMMA"):
                if self._accept("RBRACE"):
                    return values
                continue
            self._expect("RBRACE", "',' or '}'")
            return values

    def parse_dictionary(self) -> dict[str, Any]:
        self._expect("TABLE", "'table'")
        self._expect("LPAREN", "'('")
        result: dict[str, Any] = {}

        if self._accept("RPAREN"):
            return result

        while True:
            key_token = self._expect("NAME", "a dictionary key")
            key = key_token.value
            if key in result:
                raise ConfigSyntaxError(
                    f"dictionary key {key!r} is repeated",
                    key_token.line,
                    key_token.column,
                )
            self._expect("FAT_ARROW", "'=>' after dictionary key")
            result[key] = self.parse_value()

            if self._accept("COMMA"):
                if self._accept("RPAREN"):
                    return result
                continue
            self._expect("RPAREN", "',' or ')'")
            return result

    def parse_constant_reference(self) -> Any:
        opening = self._expect("DOLLAR")
        name_token = self._expect(
            "NAME", "constant name between '$' signs"
        )
        self._expect("DOLLAR", "closing '$'")

        name = name_token.value
        if name not in self.constants:
            raise ConfigSyntaxError(
                f"constant {name!r} has not been declared",
                opening.line,
                opening.column,
            )
        return self.constants[name]


def parse_config(source: str) -> Any:
    tokens = Lexer(source).tokenize()
    return Parser(tokens).parse_document()


def main() -> int:
    source = sys.stdin.read()
    try:
        result = parse_config(source)
        json.dump(
            result,
            sys.stdout,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        sys.stdout.write("\n")
        return 0
    except ConfigSyntaxError as error:
        print(f"Syntax error: {error}", file=sys.stderr)
        return 1
    except (BrokenPipeError, OSError) as error:
        print(f"I/O error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
