"""Dice rolls and the lines the bot posts for them, using the d20 library (Avrae's dice engine).

Kept apart from bot.py so it can be tested without Discord.
"""
from dataclasses import dataclass

import d20

MAX_LEN = 2000          # Discord's limit for a bot message


@dataclass
class Roll:
    expression: str     # what was typed, e.g. "2d20kh1+3"
    detail: str         # each die shown, e.g. "2d20kh1 (**20**, ~~13~~) + 3": max and min bold, dropped struck out
    total: int


class BadDice(ValueError):
    """The dice couldn't be rolled. The message says why, for the GM."""


def roll(expression: str) -> Roll:
    expression = " ".join(expression.split())
    if not expression:
        raise BadDice("Type some dice, e.g. `1d20+5`.")
    try:
        result = d20.roll(expression)
    except d20.TooManyRolls:
        raise BadDice("That's too many dice: the limit is 1000 in one roll.") from None
    except d20.RollSyntaxError:
        raise BadDice(f"I can't read `{expression}` as dice. Try something like `1d20+5`, `2d20kh1+3` "
                      f"(advantage), `2d20kl1` (disadvantage), `4d6kh3` or `8d6`.") from None
    except d20.RollError as e:
        raise BadDice(f"I can't roll `{expression}`: {e}") from None
    detail = d20.MarkdownStringifier().stringify(result.expr.roll)
    return Roll(expression, detail, result.total)


def roll_line(r: Roll, label: str = "") -> str:
    """The message posted for a roll: "🎲 **Goblin attack**: 1d20 (14) + 5 = **19**".

    Every die is shown if that fits in one message. Otherwise only the dice typed and the total."""
    label = " ".join(label.split())
    start = f"🎲 **{label}**: " if label else "🎲 "
    line = f"{start}{r.detail} = **{r.total}**"
    if len(line) <= MAX_LEN:
        return line
    return f"{start}{r.expression} = **{r.total}**"[:MAX_LEN]
