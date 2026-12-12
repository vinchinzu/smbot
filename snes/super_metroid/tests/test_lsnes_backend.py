"""Real-core regression for the frame boundary around native checkpoints."""

from __future__ import annotations

import os
import shutil

import numpy as np
import pytest

from super_metroid.dev.common import endpoint_digest, make_dev_env
from super_metroid.paths import SHARED_ROM, TAS_REF_DIR
from super_metroid.tas.lsmv import parse_lsmv


@pytest.mark.rom
def test_native_checkpoints_preserve_the_next_movie_input() -> None:
    movie = TAS_REF_DIR / "sniq_100_4010M.lsmv"
    if not (movie.is_file() and SHARED_ROM.is_file() and shutil.which("Xvfb")
            and shutil.which(os.environ.get("RETRO_SM_LSNES", "lsnes"))):
        pytest.skip("native lsnes, Xvfb, vanilla ROM, and Sniq's LSMV required")

    actions = np.asarray(parse_lsmv(movie).frames[:120], dtype=np.int8)
    readonly = make_dev_env(backend="lsnes", movie=movie)
    live = make_dev_env(backend="lsnes")
    try:
        readonly.reset()
        live.reset()
        with pytest.raises(RuntimeError, match="advance at least one frame"):
            live.em.get_state()
        for i, action in enumerate(actions):
            if i in (23, 61, 89):
                state = live.em.get_state()
                if i == 61:
                    live.em.set_state(state)
                    assert live.em.get_state() == state
                    live.em.set_state(state)
            if i == 79:
                live.em.set_state(readonly.em.get_state())
            readonly.step(action)
            live.step(action)
            assert endpoint_digest(live) == endpoint_digest(readonly), f"frame {i + 1}"

        with pytest.raises(ValueError, match="native lsnes save state"):
            live.em.set_state(b"snes9x state")
    finally:
        live.close()
        readonly.close()
