"""Panda3D Android rendering-regression packaging (Phase 4).

Copied to ``setup.py`` in the staging tree created by
``build-render-test.sh``.  Entry point is ``render_test.py``; the
screenshot lands in the app files dir (POC_ANDROID_FILES_DIR).
Environment inputs (set by build-render-test.sh):
``POC_ANDROID_REQUIREMENTS_PATH`` and ``POC_ANDROID_ABIS``.
"""

import os
from pathlib import Path

from setuptools import setup

ROOT = Path(__file__).resolve().parent
ABIS = [abi for abi in os.environ.get(
    'POC_ANDROID_ABIS', 'x86_64').split(',') if abi]

setup(
    name='poc-render-test',
    version='0.1.0',
    options={
        'build_apps': {
            'application_id': 'online.piratesclassic.androiddev',
            'android_version_code': 1,
            'android_min_sdk_version': 26,
            'android_target_sdk_version': 36,
            'android_abis': ABIS,
            'android_manifest_file': str(ROOT / 'AndroidManifest.xml'),
            'gui_apps': {'poc_render_test': str(ROOT / 'render_test.py')},
            'platforms': ['android'],
            'requirements_path': os.environ['POC_ANDROID_REQUIREMENTS_PATH'],
            'plugins': ['pandagles2', 'p3openal_audio'],
            'include_patterns': [str(ROOT / 'render_test.py')],
            'icons': {'*': str(ROOT / 'AppIcon.png')},
            'extra_prc_data': '''
load-display pandagles2
aux-display pandagles
audio-library-name p3openal_audio
''',
        },
    },
    classifiers=['Topic :: Games/Development'],
)
