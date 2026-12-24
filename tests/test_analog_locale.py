# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the Spanish catalog shipped for the analog controls."""
import ast
from pathlib import Path
import subprocess
from string import Formatter

from polychromatic.locales import Locales

ROOT = Path(__file__).resolve().parents[1]
LOCALE = ROOT / 'locale'


def _messages():
    yield 'Actuation and analog modes'
    for path in (ROOT / 'polychromatic').rglob('analog*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            if (getattr(node.func, 'id', None) == '_' or getattr(node.func, 'attr', None) == '_'):
                if isinstance(node.args[0], ast.Constant):
                    yield node.args[0].value


def _fields(message):
    return sorted(field for _, field, _, _ in Formatter().parse(message) if field is not None)


def test_spanish_analog_catalog(tmp_path, monkeypatch):
    assert 'es' in (LOCALE / 'LINGUAS').read_text().split()
    output = tmp_path / 'es' / 'LC_MESSAGES' / 'polychromatic.mo'
    output.parent.mkdir(parents=True)
    subprocess.run(['msgfmt', '--check', LOCALE / 'es.po', '-o', output], check=True)

    monkeypatch.setattr(Locales, '_get_relative_path', lambda self: None)
    monkeypatch.setattr(Locales, 'locale_dirs', [str(tmp_path)])
    locale = Locales('es_ES')
    translate = locale.init()
    assert locale.get_current_locale() == 'es'
    assert 'es' in locale.get_installed_languages()
    assert Locales('es_MX').init()('Typing') == 'Escritura'
    assert Locales('en_GB').init()('Typing') == 'Typing'

    messages = set(_messages())
    untranslated = {text for text in messages if translate(text) == text}
    assert not untranslated - {'Huntsman V2 Analog', 'Joystick'}
    for text in messages:
        assert _fields(translate(text)) == _fields(text), text


def test_analog_messages_are_in_translation_template():
    """A subsequent msgmerge must keep messages supplied by the daemon at runtime."""
    result = subprocess.run(['msgcmp', '--use-untranslated', '--no-fuzzy-matching',
                             LOCALE / 'polychromatic.pot', LOCALE / 'es.po'],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[:1000]
