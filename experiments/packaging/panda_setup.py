"""Experiment: Panda3D build_apps setup for the full client.

Run from the repository root with a Panda3D+setuptools environment:

    POC_PANDA_BUILD_BASE=/tmp/panda-build python setup.py build_apps \
        --requirements-path=requirements.txt

Findings baked in (see REPORT.md):
  * Freezer must compile at optimize=0.  Panda's default (1 or 2 via
    strip_docstrings) folds __debug__ to False, which removes
    direct.showbase.PythonUtil names the game imports at module level
    (exceptionLogged, quickProfile, traceFunctionCall, ...).
  * Dynamic localizer modules are invisible to the freezer's static
    analysis and must be enumerated in include_modules.
  * 'pstats'/'profile' are imported lazily by quickProfile at
    decoration time and must also be included explicitly.
  * build_apps downloads wheels (panda3d.org optimized wheel + deps
    from requirements) into <build_base>/__whl_cache__; that cache is
    the reproducibility/offline story and must be vendored or seeded.
  * Known defect: the dependency walker does not bundle libssl/libcrypto
    for _ssl/_hashlib on this platform (HTTPS would depend on the host).
"""
import os

from setuptools import setup

import direct.dist.FreezeTool as _ft

_orig_init = _ft.Freezer.__init__


def _patched_init(self, *args, **kwargs):
    kwargs['optimize'] = 0
    return _orig_init(self, *args, **kwargs)


_ft.Freezer.__init__ = _patched_init

setup(
    name='poc-full',
    version='0.1',
    options={'build_apps': {
        'build_base': os.environ.get('POC_PANDA_BUILD_BASE', 'build-panda'),
        'gui_apps': {'PiratesOnlineClassic': 'build/client_main.py'},
        'platforms': ['manylinux2014_x86_64'],
        'include_modules': {'*': [
            'pirates.piratesbase.PGreetingStringsEnglish',
            'pirates.piratesbase.PLocalizerEnglish',
            'pirates.piratesbase.PQuestStringsEnglish',
            'otp.otpbase.OTPLocalizerEnglish',
            'pstats',
            'profile',
        ]},
        'include_patterns': ['config/**', '**/*.dc'],
    }})
