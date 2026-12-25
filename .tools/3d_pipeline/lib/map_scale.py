"""One scale for the map review of soldiers, mounts and vehicles."""

# From config/asset_profiles.json, humanoid_unit. A standing, upright infantryman
# measures 60 px in side view. The oblique map camera foreshortens that height.
SOLDIER_RUNTIME_HEIGHT = 7.351824 * .8
PX_PER_METRE = 60 / SOLDIER_RUNTIME_HEIGHT
MAP_TILE = 112
MAP_ANGLE = (25, 55)
MAP_SPAN = MAP_TILE / PX_PER_METRE
