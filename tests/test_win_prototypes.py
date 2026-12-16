"""The Win32 prototypes, checked on a machine that is not Windows.

The Windows modules cannot be imported off Windows, so these tests read their
source instead: every user32, gdi32 and kernel32 function a module calls must
have a restype and argtypes declared once, the declarations must actually run
against a stand-in DLL, and no pointer-sized type may be taken from wintypes,
which has no UINT_PTR before Python 3.12.
"""
import ast
import ctypes
import os
import types
import typing
import unittest
from ctypes import wintypes

from handglide.frame import Frame

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULES = [
    "handglide/overlay_win.py",
    "handglide/platform_win.py",
    "handglide/capture/gdi.py",
]
DLLS = ("user32", "gdi32", "kernel32")


def source(relative):
    with open(os.path.join(ROOT, relative), encoding="utf-8") as fh:
        return fh.read()


def tree(relative):
    return ast.parse(source(relative))


def _dll_and_function(node):
    """(dll, function) for user32.DefWindowProcW or pw.gdi32.BitBlt."""
    if not isinstance(node, ast.Attribute):
        return None
    owner = node.value
    if isinstance(owner, ast.Attribute) and owner.attr in DLLS:
        return owner.attr, node.attr
    if isinstance(owner, ast.Name) and owner.id in DLLS:
        return owner.id, node.attr
    return None


def called(relative):
    found = set()
    for node in ast.walk(tree(relative)):
        if isinstance(node, ast.Call):
            hit = _dll_and_function(node.func)
            if hit:
                found.add(hit)
    return found


def declared(relative):
    found = {}
    for node in ast.walk(tree(relative)):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        for target in targets:
            if not isinstance(target, ast.Attribute) or target.attr not in ("restype", "argtypes"):
                continue
            hit = _dll_and_function(target.value)
            if hit:
                found.setdefault(hit, set()).add(target.attr)
    return found


class _Function:
    def __init__(self):
        object.__setattr__(self, "assigned", set())
        object.__setattr__(self, "restype", None)
        object.__setattr__(self, "argtypes", None)

    def __setattr__(self, name, value):
        self.assigned.add(name)
        object.__setattr__(self, name, value)


class _Dll:
    def __init__(self):
        self.functions = {}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self.functions.setdefault(name, _Function())


class _Ctypes:
    """The real ctypes, with the two Windows-only names stood in for."""

    def __init__(self):
        self.dlls = {}

    def __getattr__(self, name):
        if name == "WinDLL":
            return self.windll
        if name == "WINFUNCTYPE":
            return ctypes.CFUNCTYPE
        if name == "WinError":
            return OSError
        return getattr(ctypes, name)

    def windll(self, name, *args, **kwargs):
        return self.dlls.setdefault(name, _Dll())


def _namespace():
    ns = {"__name__": "win32_prototypes_under_test", "ctypes": _Ctypes(), "w": wintypes,
          "wintypes": wintypes, "Frame": Frame}
    for name in ("Any", "Callable", "Dict", "Iterable", "List", "Optional", "Sequence",
                 "Tuple", "Union"):
        ns[name] = getattr(typing, name)
    return ns


def run_module(relative, namespace=None):
    """Execute a Windows module's own statements with stand-in DLLs."""
    ns = namespace if namespace is not None else _namespace()
    text = source(relative)
    for node in tree(relative).body:
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.If, ast.Try)):
            continue
        module = ast.Module(body=[node], type_ignores=[])
        exec(compile(module, relative, "exec"), ns)
    return ns


def dll_object(namespace, name):
    if name in namespace:
        return namespace[name]
    pw = namespace.get("pw")
    return getattr(pw, name) if pw is not None else None


def platform_win_namespace():
    return run_module("handglide/platform_win.py")


def gdi_namespace():
    pw_ns = platform_win_namespace()
    pw = types.SimpleNamespace(**{k: v for k, v in pw_ns.items() if not k.startswith("_")})
    return run_module("handglide/capture/gdi.py", _namespace() | {"pw": pw})


class PrototypeCoverageTests(unittest.TestCase):
    def test_every_win32_function_called_has_a_restype_and_argtypes(self):
        for relative in MODULES:
            used = called(relative)
            have = declared(relative)
            with self.subTest(module=relative):
                self.assertTrue(used, f"{relative} calls no Win32 function")
                missing = sorted(
                    f"{dll}.{func}"
                    for dll, func in used
                    if have.get((dll, func), set()) != {"restype", "argtypes"}
                )
                self.assertEqual(missing, [], f"{relative} calls these without a full prototype")

    def test_no_pointer_sized_type_is_taken_from_wintypes(self):
        forbidden = [f"{prefix}.{name}" for prefix in ("w", "wintypes")
                     for name in ("UINT_PTR", "LONG_PTR", "LRESULT", "ULONG_PTR")]
        for relative in MODULES:
            text = source(relative)
            with self.subTest(module=relative):
                for name in forbidden:
                    self.assertNotIn(name, text)


class PrototypeExecutionTests(unittest.TestCase):
    def test_the_declarations_run_against_a_stand_in_dll(self):
        for relative in MODULES:
            namespace = gdi_namespace() if relative.endswith("gdi.py") else run_module(relative)
            with self.subTest(module=relative):
                for dll, func in sorted(declared(relative)):
                    target = dll_object(namespace, dll)
                    self.assertIsNotNone(target, f"{dll} was never opened")
                    function = getattr(target, func)
                    self.assertEqual(function.assigned, {"restype", "argtypes"},
                                     f"{dll}.{func} was not fully declared")
                    self.assertIsInstance(function.argtypes, list)

    def test_the_window_procedure_returns_a_pointer_sized_value(self):
        namespace = run_module("handglide/overlay_win.py")
        restype = namespace["user32"].DefWindowProcW.restype
        self.assertEqual(ctypes.sizeof(restype), ctypes.sizeof(ctypes.c_void_p))
        self.assertLess(restype(-1).value, 0)

    def test_handles_are_pointer_sized_and_not_c_int(self):
        namespace = run_module("handglide/overlay_win.py")
        user32 = namespace["user32"]
        for name in ("CreateWindowExW", "GetDC", "CreateDIBSection"):
            restype = getattr(user32 if name != "CreateDIBSection" else namespace["gdi32"], name).restype
            with self.subTest(function=name):
                self.assertEqual(ctypes.sizeof(restype), ctypes.sizeof(ctypes.c_void_p))


if __name__ == "__main__":
    unittest.main()
