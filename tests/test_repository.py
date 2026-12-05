from codeforge.repository import detect_signals, stable_json_sha256

def test_detects_language_and_framework_signals():
    signals = detect_signals(["pyproject.toml", "src/main.py", "web/angular.json",
                              "web/src/app.component.ts", "tests/test_app.py"])
    assert "Python" in signals["languages"]
    assert "TypeScript" in signals["languages"]
    assert "Angular" in signals["frameworks"]
    assert "tests/test_app.py" in signals["test_files"]

def test_stable_hash_ignores_key_order():
    assert stable_json_sha256({"a": 1, "b": 2}) == stable_json_sha256({"b": 2, "a": 1})
