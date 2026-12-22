"""Offline tests for routes/skills/race.py (best_line) and routes/economy.py."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from super_metroid.routes import economy
from super_metroid.routes.skills import race


def _fake_state(health: int = 99, missiles: int = 5, super_missiles: int = 3, power_bombs: int = 2, frame: int = 0):
    return SimpleNamespace(
        room_id=0xCC6F,
        health=health,
        missiles=missiles,
        super_missiles=super_missiles,
        power_bombs=power_bombs,
        frame=frame,
    )


def test_best_line_scores_rollouts_and_replays_winner_without_restoring_live(monkeypatch):
    class FakeEnv:
        def __init__(self, name: str) -> None:
            self.name = name
            self.state_blob = b"live0"
            self.steps: list[np.ndarray] = []
            self.restores = 0
            self.closed = False
            self.hp = 99
            self.em = SimpleNamespace(get_state=self._get, set_state=self._set)
            self.data = SimpleNamespace(update_ram=lambda: None)

        def _get(self) -> bytes:
            return self.state_blob

        def _set(self, blob: bytes) -> bool:
            self.restores += 1
            self.state_blob = blob
            self.steps.clear()
            self.hp = 99
            return True

        def step(self, action: np.ndarray) -> None:
            self.steps.append(np.asarray(action, dtype=np.int8))
            if action[0]:
                self.hp -= 40  # fast line takes damage

        def close(self) -> None:
            self.closed = True

    live_env = FakeEnv("live")
    trial_env = FakeEnv("trial")
    live_session = SimpleNamespace(env=live_env, stepped=[])
    live_session.step = lambda act, reason="": live_session.stepped.append((act.copy(), reason))

    monkeypatch.setattr(
        race,
        "parse_env_state",
        lambda env, frame=0, mode="nav": _fake_state(health=env.hp, frame=frame),
    )

    def fast_risky(s: race.RecordingRolloutSession) -> None:
        a = np.zeros(12, dtype=np.int8)
        a[0] = 1
        s.step(a, "hit")
        s.step(np.zeros(12, dtype=np.int8), "end")

    def clean_safe(s: race.RecordingRolloutSession) -> None:
        a = np.zeros(12, dtype=np.int8)
        a[7] = 1
        for _ in range(4):
            s.step(a, "run")

    def broken(_s: race.RecordingRolloutSession) -> None:
        raise TimeoutError("missed")

    res = race.best_line(
        live_session,
        {"fast_risky": fast_risky, "broken": broken, "clean_safe": clean_safe},
        cost=lambda frames, st, _name: frames + (200.0 if st.health < 80 else 0.0),
        label="test_choice",
        env_factory=lambda: trial_env,
    )
    assert res.name == "clean_safe"
    assert res.frames == 4
    assert res.actions.shape == (4, 12)
    assert live_env.restores == 0
    assert trial_env.closed
    assert len(live_session.stepped) == 4
    assert all(reason == "test_choice:clean_safe" for _, reason in live_session.stepped)


def test_best_line_raises_when_all_candidates_fail(monkeypatch):
    trial_env = SimpleNamespace(
        em=SimpleNamespace(get_state=lambda: b"x", set_state=lambda _b: True),
        data=SimpleNamespace(update_ram=lambda: None),
        close=lambda: None,
    )
    live_session = SimpleNamespace(env=trial_env)
    monkeypatch.setattr(race, "parse_env_state", lambda env, frame=0, mode="nav": _fake_state(frame=frame))
    with pytest.raises(TimeoutError, match="all 2 candidates failed"):
        race.best_line(
            live_session,
            {"a": lambda _s: (_ for _ in ()).throw(TimeoutError("nope")),
             "b": lambda _s: (_ for _ in ()).throw(RuntimeError("boom"))},
            env_factory=lambda: trial_env,
        )


def test_rollout_env_restores_when_aliasing_singleton_env():
    restored: list[bytes] = []
    closed = [False]
    shared_env = SimpleNamespace(
        em=SimpleNamespace(get_state=lambda: b"snap0", set_state=lambda b: (restored.append(b) or True)),
        data=SimpleNamespace(update_ram=lambda: None),
        close=lambda: closed.__setitem__(0, True),
    )
    session = SimpleNamespace(env=shared_env)
    with race.rollout_env(session, env_factory=lambda: shared_env) as (te, snap):
        assert te is shared_env
        assert snap == b"snap0"
    assert restored == [b"snap0"]
    assert not closed[0]


def test_economy_gates_and_cost():
    assert economy.missed_gates(117, 110, 4, 6, 1) == []
    assert [g.name for g in economy.missed_gates(117, 85, 4, 6, 1)] == ["wasteland_kzan_boost"]
    assert economy.gate_cost(177, (60, 4, 2, 2)) == 1012.0
    assert economy.gate_cost(177, (65, 0, 2, 0)) == 0.0
    assert any("R178" in w for w in economy.gate_warnings(177, 64, 4, 2, 2))


def test_load_zeni_ledger_covers_full_route():
    ledger = economy.load_zeni_ledger()
    assert len(ledger) >= 200
    r92 = ledger[92]
    assert r92.room == "Cathedral Entrance"
    assert r92.runs >= 25
    assert r92.farm_hits[3] == r92.runs  # PB collected in every matched run
    assert r92.variability == "deterministic"
    assert r92.rta_p10_s is not None and r92.rta_p90_s is not None
    assert r92.rta_p10_s <= r92.rta_median_s <= r92.rta_p90_s
    fastest = r92.fastest_vod()
    slowest = r92.slowest_vod()
    assert fastest is not None and slowest is not None and 0 < fastest[2] <= slowest[2]
    r53 = ledger[53]
    assert r53.variability == "variable"
    assert r53.wr_luck_s is not None and r53.wr_luck_s < -5.0  # 40:22 WR Phantoon was much faster than median


@pytest.mark.parametrize("row,good,bad", [
    (100, (297, 3, 9, 4), (297, 2, 9, 4)),
    (100, (297, 3, 9, 4), (297, 3, 8, 4)),
    (142, (165, 7, 4, 3), (165, 7, 3, 3)),
])
def test_pass6_stock_checkpoints_only_warn(row, good, bad):
    assert not economy.gate_warnings(row, *good)
    assert "monitor only" in economy.gate_warnings(row, *bad)[0]
    assert economy.gate_cost(row, bad) == 0


def test_baby_kraid_reserves_both_supers_spent_before_botwoon():
    assert economy.missed_gates(146, 106, 2, 7, 4)[0].name == "baby_kraid_supers"
    assert not economy.missed_gates(146, 161, 4, 8, 3)
