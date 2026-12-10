"""Kokoro setup. espeak-ng ignores data paths longer than about 160 characters, so its data is
copied to a short path first (otherwise it falls back to a build path that does not exist)."""
import os, shutil, tempfile
import espeakng_loader
from kokoro import KPipeline  # noqa: F401
import misaki.espeak  # noqa: F401  (sets its own data path on import; overridden below)
from phonemizer.backend.espeak.wrapper import EspeakWrapper

SHORT = os.path.join(tempfile.gettempdir(), 'esd')
if not os.path.isdir(SHORT):
    shutil.copytree(espeakng_loader.get_data_path(), SHORT)
EspeakWrapper.set_data_path(SHORT)
