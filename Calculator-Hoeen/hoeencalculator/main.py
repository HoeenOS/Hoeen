"""Calculator Hoeen: macOS's Calculator in the MacTahoe look. Round keys (dark digits, grey functions, orange
operators), the expression above and the result below; Basic and Scientific (more keys on the left, Ctrl+2 / Ctrl+1).
Typed keys work as well (digits, + - * / ^ ( ) . % , Enter or =, Backspace, Escape clears, Ctrl+C copies the
result). Calculations follow the usual order (powers, then × ÷, then + −)."""

import locale
import math
import os
import random
import sys

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

locale.setlocale(locale.LC_NUMERIC, '')
# the decimal sign and the thousands' of the language set ("," and "." in German)
DECIMAL = locale.localeconv()['decimal_point'] or '.'
GROUP = locale.localeconv()['thousands_sep'] or ('.' if DECIMAL == ',' else ',')

APP_ID = 'io.github.rettungsreifen.Calculator'
HERE = os.path.dirname(os.path.abspath(__file__))

BASIC = [
    [('clear', 'AC', 'function'), ('sign', '⁺∕₋', 'function'), ('%', '%', 'function'), ('÷', '÷', 'operator')],
    [('7', '7', 'digit'), ('8', '8', 'digit'), ('9', '9', 'digit'), ('×', '×', 'operator')],
    [('4', '4', 'digit'), ('5', '5', 'digit'), ('6', '6', 'digit'), ('−', '−', 'operator')],
    [('1', '1', 'digit'), ('2', '2', 'digit'), ('3', '3', 'digit'), ('+', '+', 'operator')],
    [('back', '⌫', 'digit'), ('0', '0', 'digit'), ('.', None, 'digit'), ('=', '=', 'operator')],
]
SCIENTIFIC = [
    [('(', '(', 'science'), (')', ')', 'science'), ('mc', 'mc', 'science'), ('m+', 'm+', 'science'),
     ('m-', 'm−', 'science'), ('mr', 'mr', 'science')],
    [('square', 'x²', 'science'), ('cube', 'x³', 'science'), ('^', 'xʸ', 'science'), ('exp', 'eˣ', 'science'),
     ('pow10', '10ˣ', 'science'), ('inverse', '¹∕ₓ', 'science')],
    [('sqrt', '²√x', 'science'), ('cbrt', '³√x', 'science'), ('ln', 'ln', 'science'), ('log', 'log₁₀', 'science'),
     ('fact', 'x!', 'science'), ('rand', 'Rand', 'science')],
    [('sin', 'sin', 'science'), ('cos', 'cos', 'science'), ('tan', 'tan', 'science'), ('e', 'e', 'science'),
     ('pi', 'π', 'science'), ('rad', 'Rad', 'science')],
    [('sinh', 'sinh', 'science'), ('cosh', 'cosh', 'science'), ('tanh', 'tanh', 'science'),
     ('asin', 'sin⁻¹', 'science'), ('acos', 'cos⁻¹', 'science'), ('atan', 'tan⁻¹', 'science')],
]
SHOWN = {'*': '×', '/': '÷', '-': '−'}


class Parser:
    """+ − × ÷ ^ and parentheses with the usual precedence, unary minus, percent of a number"""

    def __init__(self, tokens):
        self.tokens, self.i = tokens, 0

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self):
        token = self.peek()
        self.i += 1
        return token

    def expression(self):
        value = self.term()
        while self.peek() in ('+', '−'):
            value = value + self.term() if self.take() == '+' else value - self.term()
        return value

    def term(self):
        value = self.power()
        while self.peek() in ('×', '÷'):
            if self.take() == '×':
                value *= self.power()
            else:
                divisor = self.power()
                if divisor == 0:
                    raise ZeroDivisionError
                value /= divisor
        return value

    def power(self):
        base = self.unary()
        if self.peek() == '^':
            self.take()
            return base ** self.power()
        return base

    def unary(self):
        if self.peek() == '−':
            self.take()
            return -self.unary()
        if self.peek() == '+':
            self.take()
            return self.unary()
        return self.atom()

    def atom(self):
        token = self.take()
        if token == '(':
            value = self.expression()
            if self.peek() == ')':
                self.take()
            return self.percent(value)
        if isinstance(token, float):
            return self.percent(token)
        raise ValueError(token)

    def percent(self, value):
        while self.peek() == '%':
            self.take()
            value /= 100
        return value


def tokenize(text):
    tokens, number = [], ''
    for char in text:
        if char.isdigit() or char == '.':
            number += char
            continue
        if number:
            tokens.append(float(number))
            number = ''
        if char in '+−×÷^()%':
            tokens.append(char)
    if number:
        tokens.append(float(number))
    return tokens


def evaluate(text):
    parser = Parser(tokenize(text))
    value = parser.expression()
    if parser.peek() is not None:
        raise ValueError('left over')
    return value


def shown(value):
    """a result as macOS shows it: no trailing zeros, a decimal comma, exponents for the very large and small"""
    if isinstance(value, float) and (math.isinf(value) or math.isnan(value)):
        return 'Error'
    if value != 0 and (abs(value) >= 1e16 or abs(value) < 1e-9):
        text = f'{value:.9e}'.replace('e+', 'e').replace('e0', 'e').replace('e-0', 'e-')
        mantissa, exponent = text.split('e')
        return mantissa.rstrip('0').rstrip('.').replace('.', DECIMAL) + 'e' + exponent
    text = f'{value:.10f}'.rstrip('0').rstrip('.')
    if text in ('-0', ''):
        text = '0'
    whole, _dot, fraction = text.partition('.')
    sign = '-' if whole.startswith('-') else ''
    whole = whole.lstrip('-')
    grouped = f'{int(whole):,}'.replace(',', GROUP)
    return sign + grouped + (DECIMAL + fraction if fraction else '')


class CalculatorWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Calculator', resizable=False)
        self.expression = ''          # what is typed, in the shown signs
        self.result = None            # the last result, after =
        self.memory = 0.0
        self.radians = False
        self.buttons = {}

        self.history = Gtk.Label(xalign=1, css_classes=['calc-expression'], ellipsize=Pango.EllipsizeMode.START)
        self.display = Gtk.Label(label='0', xalign=1, css_classes=['calc-display'], selectable=False)
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=['calc-top'])
        top.append(self.history)
        top.append(self.display)

        self.science = self._grid(SCIENTIFIC, 'calc-science-keys')
        self.science.set_visible(False)
        keys = Gtk.Box(spacing=10)
        keys.append(self.science)
        keys.append(self._grid(BASIC, 'calc-basic-keys'))

        header = Adw.HeaderBar(css_classes=['flat'], show_title=False)
        self.mode = Gtk.ToggleButton(icon_name='view-grid-symbolic', tooltip_text='Scientific (Ctrl+2)')
        self.mode.connect('toggled', lambda b: self._scientific(b.get_active()))
        header.pack_end(self.mode)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_start=14, margin_end=14,
                       margin_bottom=14)
        body.append(top)
        body.append(keys)
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(body)
        self.set_content(view)

        typing = Gtk.EventControllerKey()
        typing.connect('key-pressed', self._key)
        self.add_controller(typing)
        self._show()

    def _grid(self, rows, style):
        grid = Gtk.Grid(row_spacing=10, column_spacing=10, css_classes=[style])
        for y, row in enumerate(rows):
            for x, (key, label, kind) in enumerate(row):
                button = Gtk.Button(label=label or DECIMAL, css_classes=['calc-key', f'calc-{kind}'], focusable=False)
                button.connect('clicked', lambda _b, k=key: self.press(k))
                grid.attach(button, x, y, 1, 1)
                self.buttons[key] = button
        return grid

    def _scientific(self, on):
        self.science.set_visible(on)
        self.mode.set_active(on)

    # ---------- keys ----------

    def press(self, key):
        try:
            self._press(key)
        except (ValueError, OverflowError, ZeroDivisionError, IndexError):
            self.expression, self.result = '', None
            self.display.set_label('Error')
            self.history.set_label('')
            return
        self._show()

    def _current_number(self):
        """the number at the end of the expression: (start index, text)"""
        i = len(self.expression)
        while i > 0 and (self.expression[i - 1].isdigit() or self.expression[i - 1] == '.'):
            i -= 1
        return i, self.expression[i:]

    def _value_now(self):
        """what a function key works on: the number typed last, or the result, or the whole expression"""
        start, number = self._current_number()
        if number:
            return start, float(number)
        if self.result is not None and not self.expression:
            return 0, self.result
        return 0, evaluate(self.expression) if self.expression else 0.0

    def _replace_value(self, start, value):
        self.expression = self.expression[:start] + repr_number(value)
        self.result = None

    def _press(self, key):
        if key.isdigit() or key == '.':
            if self.result is not None and not self.expression:
                self.result = None
            start, number = self._current_number()
            if key == '.' and '.' in number:
                return
            if key == '.' and not number:
                key = '0.'
            if number == '0' and key != '.':
                self.expression = self.expression[:start]
            self.expression += key
        elif key in ('+', '−', '×', '÷', '^'):
            if not self.expression and self.result is not None:
                self.expression = repr_number(self.result)
            if self.expression and self.expression[-1] in '+−×÷^':
                self.expression = self.expression[:-1]
            if self.expression or key == '−':
                self.expression += key
        elif key in ('(', ')', '%'):
            if key == '%' and not self.expression and self.result is not None:
                self.expression = repr_number(self.result)
            self.expression += key
        elif key == '=':
            if self.expression:
                text = self.expression
                self.result = evaluate(text)
                self.history.set_label(pretty(text) + ' =')
                self.expression = ''
                return
        elif key == 'clear':
            if self.expression:
                self.expression = ''
            else:
                self.result = None
                self.history.set_label('')
        elif key == 'back':
            self.expression = self.expression[:-1]
        elif key == 'sign':
            start, value = self._value_now()
            if start and self.expression[start - 1] == '−' and (start == 1 or self.expression[start - 2] in '+−×÷^('):
                self.expression = self.expression[:start - 1] + self.expression[start:]
            elif self.expression:
                self.expression = self.expression[:start] + '−' + self.expression[start:]
            elif self.result is not None:
                self.result = -self.result
        elif key in ('mc', 'm+', 'm-', 'mr'):
            if key == 'mc':
                self.memory = 0.0
            elif key == 'mr':
                start, _number = self._current_number()
                self._replace_value(start, self.memory)
            else:
                _start, value = self._value_now()
                self.memory += value if key == 'm+' else -value
        elif key == 'rad':
            self.radians = not self.radians
            self.buttons['rad'].set_label('Deg' if self.radians else 'Rad')
        elif key in ('pi', 'e', 'rand'):
            value = {'pi': math.pi, 'e': math.e, 'rand': random.random()}[key]
            start, _number = self._current_number()
            if self.result is not None and not self.expression:
                self.result = None
            self._replace_value(start, value)
        else:
            start, value = self._value_now()
            self._replace_value(start, self._function(key, value))

    def _function(self, key, x):
        angle = x if self.radians else math.radians(x)
        back = (lambda v: v) if self.radians else math.degrees
        functions = {
            'square': lambda: x ** 2, 'cube': lambda: x ** 3, 'exp': lambda: math.exp(x),
            'pow10': lambda: 10 ** x, 'inverse': lambda: 1 / x, 'sqrt': lambda: math.sqrt(x),
            'cbrt': lambda: math.copysign(abs(x) ** (1 / 3), x), 'ln': lambda: math.log(x),
            'log': lambda: math.log10(x), 'fact': lambda: float(math.factorial(int(x))) if x == int(x) and x >= 0
            else math.gamma(x + 1),
            'sin': lambda: math.sin(angle), 'cos': lambda: math.cos(angle), 'tan': lambda: math.tan(angle),
            'sinh': lambda: math.sinh(x), 'cosh': lambda: math.cosh(x), 'tanh': lambda: math.tanh(x),
            'asin': lambda: back(math.asin(x)), 'acos': lambda: back(math.acos(x)), 'atan': lambda: back(math.atan(x)),
        }
        value = functions[key]()
        # sin 180° is 0, not 1.2e-16
        return round(value, 12) if abs(value) < 1e15 else value

    def _key(self, _controller, keyval, _code, state):
        char = chr(Gdk.keyval_to_unicode(keyval)) if Gdk.keyval_to_unicode(keyval) else ''
        control = state & Gdk.ModifierType.CONTROL_MASK
        if control and char in ('c', 'C'):
            Gdk.Display.get_default().get_clipboard().set(self.display.get_label())
            return True
        if control and char in ('v', 'V'):
            self._paste()
            return True
        if control and char == '1':
            self._scientific(False)
            return True
        if control and char == '2':
            self._scientific(True)
            return True
        name = Gdk.keyval_name(keyval)
        key = {'Return': '=', 'KP_Enter': '=', 'BackSpace': 'back', 'Escape': 'clear', 'Delete': 'clear'}.get(name)
        if key is None and char:
            key = {'*': '×', '/': '÷', '-': '−', ',': '.', '=': '=', 'x': '×'}.get(char, char)
        if key and (key.isdigit() or key in ('.', '+', '−', '×', '÷', '^', '(', ')', '%', '=', 'back', 'clear')):
            self.press(key)
            button = self.buttons.get(key)
            if button:
                button.add_css_class('calc-pressed')
                GLib.timeout_add(120, lambda: button.remove_css_class('calc-pressed') or GLib.SOURCE_REMOVE)
            return True
        return False

    def _paste(self):
        def pasted(clipboard, result):
            try:
                text = clipboard.read_text_finish(result) or ''
            except GLib.Error:
                return
            for char in text.replace(',', '.').replace(' ', ''):
                key = SHOWN.get(char, char)
                if key.isdigit() or key in '.+−×÷^()%':
                    self.press(key)
        Gdk.Display.get_default().get_clipboard().read_text_async(None, pasted)

    # ---------- the display ----------

    def _show(self):
        if self.expression:
            # the number being typed big, the rest above it
            start, number = self._current_number()
            self.display.set_label(shown(float(number)) + (DECIMAL if number.endswith('.') else '')
                                   if number else pretty(self.expression))
            self.history.set_label(pretty(self.expression[:start]) if number else '')
        else:
            self.display.set_label(shown(self.result) if self.result is not None else '0')
        text = self.display.get_label()
        size = 'calc-display-small' if len(text) > 16 else 'calc-display-medium' if len(text) > 10 else None
        for style in ('calc-display-small', 'calc-display-medium'):
            self.display.remove_css_class(style)
        if size:
            self.display.add_css_class(size)
        self.buttons['clear'].set_label('C' if self.expression else 'AC')


def repr_number(value):
    """a value as typed text (no exponent, a dot)"""
    text = f'{value:.12f}'.rstrip('0').rstrip('.') if abs(value) < 1e15 else f'{value:.0f}'
    return text.replace('-', '−') if text.startswith('-') else text


def pretty(expression):
    out, number = [], ''
    for char in expression + ' ':
        if char.isdigit() or char == '.':
            number += char
            continue
        if number:
            out.append(shown(float(number)) + (DECIMAL if number.endswith('.') else ''))
            number = ''
        if char != ' ':
            out.append(f' {char} ' if char in '+−×÷' else char)
    return ''.join(out).strip()


class CalculatorApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_activate(self):
        window = self.get_active_window() or CalculatorWindow(self)
        window.present()


def main(argv=None):
    return CalculatorApp().run(argv or sys.argv)
