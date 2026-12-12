"""Level definitions for supported games.

Import a module here to register its levels in the global registry.
Game-owned level packs live under ``snes/<game>/`` and are imported by
package name so RAM maps stay out of the shared harness tree.
"""

import super_metroid.platformer_levels  # noqa: F401 — game-owned SM LevelConfigs
