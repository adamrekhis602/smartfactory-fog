"""Lanceur minimal (si pytest n'est pas installé). En vrai projet : `pytest -q tests`."""
import glob
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(__file__))
FOG_NODE = os.path.join(ROOT, "fog-node")
TESTS = os.path.join(ROOT, "tests")

sys.path.insert(0, FOG_NODE)
sys.path.insert(0, TESTS)

modules = []
for path in sorted(glob.glob(os.path.join(TESTS, "test_*.py"))):
    name = os.path.basename(path)[:-3]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    modules.append(module)

failed = 0
tests = []
for module in modules:
    for name in sorted(dir(module)):
        if name.startswith("test_") and callable(getattr(module, name)):
            tests.append((module, name))

for module, name in tests:
    try:
        getattr(module, name)()
        print("PASS", f"{module.__name__}.{name}")
    except AssertionError as e:
        failed += 1
        print("FAIL", f"{module.__name__}.{name}", repr(e))

print(f"\n{len(tests) - failed}/{len(tests)} tests OK")
sys.exit(1 if failed else 0)
