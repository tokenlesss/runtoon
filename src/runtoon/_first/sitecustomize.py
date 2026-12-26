"""Python runs this before anything else in every program that `runtoon run` starts. It has to work on old versions too."""

import importlib.machinery
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def the_usual_one():
    """Another sitecustomize.py may be installed, and this one took its place."""
    sys.path[:] = [p for p in sys.path if not p or os.path.abspath(p) != HERE]
    spec = importlib.machinery.PathFinder.find_spec("sitecustomize", sys.path)
    if spec and spec.loader:
        module = importlib.util.module_from_spec(spec)
        sys.modules["sitecustomize"] = module
        spec.loader.exec_module(module)


def record():
    if "RUNTOON_RUN" not in os.environ:
        return
    if sys.version_info < (3, 11):
        import json

        open(os.path.join(json.loads(os.environ["RUNTOON_RUN"])["notes"], "old"), "w").close()
        return
    package = os.path.dirname(HERE)
    if "runtoon" not in sys.modules:  # by its place, because the program's own environment may not have it
        spec = importlib.util.spec_from_file_location("runtoon", os.path.join(package, "__init__.py"), submodule_search_locations=[package])
        sys.modules["runtoon"] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules["runtoon"])
    from runtoon import _launch

    _launch.begin()


try:
    the_usual_one()
finally:
    try:
        record()
    except Exception as e:  # the program matters more than its cartoon
        sys.stderr.write(f"runtoon: can't record this program ({type(e).__name__}: {e})\n")
