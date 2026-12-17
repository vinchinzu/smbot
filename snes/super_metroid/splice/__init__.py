"""Row banks, route policies and the Clean power-on proof.

``bank`` holds a run as one tape per room row and chains, compares and proves
it; ``route_policy`` builds a tape from a profile's rules; ``assemble`` holds
the load/write guards and ``replay_tape_chain``, the power-on proof. CLI:
``python -m super_metroid.splice``.
"""
