from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from typing import Any


NUMBER_RE = re.compile(r"[+-]?\d+\.\d+")
NAME_RE = re.compile(r"[_A-Z][_a-zA-Z0-9]*")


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

    def _error(self, message: str, line: int, column: int) -> ConfigSyntaxError:
        return ConfigSyntaxError(message, line, column)

    def _read_string(self) -> Token:
        start_line = self.line
        start_column = self.column
        self._advance()
        characters: list[str] = []
        escapes = {
            "n": "\n",
            "r": "\r",
            "t": "\t",
            "\\": "\\",
            "'": "'",
        }

        while self.position < len(self.source):
            char = self.source[self.position]

            if char == "'":
                self._advance()
                return Token("STRING", "".join(characters), start_line, start_column)

            if char == "\n":
                raise self._error(
                    "a string cannot contain an unescaped newline",
                    self.line,
                    self.column,
                )

            if char == "\\":
                escape_line = self.line
                escape_column = self.column
                self._advance()
                if self.position >= len(self.source):
                    raise self._error(
                        "unfinished escape sequence", escape_line, escape_column
                    )
                escaped_char = self.source[self.position]
                if escaped_char not in escapes:
                    raise self._error(
                        f"unsupported escape sequence \\{escaped_char}",
                        escape_line,
                        escape_column,
                    )
                characters.append(escapes[escaped_char])
                self._advance()
                continue

            characters.append(char)
            self._advance()

        raise self._error("unterminated string", start_line, start_column)

    def tokenize(self) -> list[Token]:
        tokens: list[Token] = []
        two_character_tokens = {
            "->": "ARROW",
            "=>": "FAT_ARROW",
        }
        one_character_tokens = {
            "{": "LBRACE",
            "}": "RBRACE",
            "(": "LPAREN",
            ")": "RPAREN",
            ",": "COMMA",
            "$": "DOLLAR",
        }

        while self.position < len(self.source):
            char = self.source[self.position]

            if char.isspace():
                self._advance()
                continue

            if self.source.startswith("#{", self.position):
                comment_line = self.line
                comment_column = self.column
                self._advance(2)
                while self.position < len(self.source) and not self.source.startswith(
                    "}#", self.position
                ):
                    self._advance()
                if self.position >= len(self.source):
                    raise self._error(
                        "unterminated multiline comment", comment_line, comment_column
                    )
                self._advance(2)
                continue

            if char == "'":
                tokens.append(self._read_string())
                continue

            operator = self.source[self.position : self.position + 2]
            if operator in two_character_tokens:
                tokens.append(
                    Token(
                        two_character_tokens[operator],
                        operator,
                        self.line,
                        self.column,
                    )
                )
                self._advance(2)
                continue

            if self.source.startswith("table", self.position):
                end = self.position + len("table")
                if end == len(self.source) or not (
                    self.source[end].isascii()
                    and (self.source[end].isalnum() or self.source[end] == "_")
                ):
                    tokens.append(Token("TABLE", "table", self.line, self.column))
                    self._advance(len("table"))
                    continue

            number_match = NUMBER_RE.match(self.source, self.position)
            if number_match:
                text = number_match.group(0)
                tokens.append(Token("NUMBER", float(text), self.line, self.column))
                self._advance(len(text))
                continue

            name_match = NAME_RE.match(self.source, self.position)
            if name_match:
                text = name_match.group(0)
                kind = "TABLE" if text == "table" else "NAME"
                tokens.append(Token(kind, text, self.line, self.column))
                self._advance(len(text))
                continue

            if char in one_character_tokens:
                tokens.append(
                    Token(one_character_tokens[char], char, self.line, self.column)
                )
                self._advance()
                continue

            raise self._error(
                f"unexpected character {char!r}", self.line, self.column
            )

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
                f"expected {expected}, found {self._describe(self.current)}",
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
                name_token = self._expect("NAME", "constant name after '->'")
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
                        "expected a root configuration value after constant declarations",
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
            "expected a number, string, array, dictionary or constant reference",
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
        name_token = self._expect("NAME", "constant name between '$' signs")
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
        json.dump(result, sys.stdout, ensure_ascii=False, indent=2, allow_nan=False)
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
