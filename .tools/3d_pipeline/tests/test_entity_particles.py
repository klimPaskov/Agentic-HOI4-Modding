"""A model's entity fires the particles vanilla's entities of its kind fire (UNIT-PARTICLE-FOREIGN)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import static_kinds as sk


def entity(name: str, attack: str) -> str:
    return (f'entity = {{\n\tname = "{name}"\n\tpdxmesh = "m"\n'
            '\tstate = { name = "idle"\tanimation = "idle" }\n'
            '\tstate = { name = "attack"\tanimation = "attack"\n'
            f'\t\tevent = {{ time = 0 node="barrel" particle = "{attack}"  keep_particle = yes sound = {{ soundeffect = gun }} }}\n'
            '\t}\n}')


BARREL = "tank_barrel_flash"
RIFLE = "rifle_flash"
KIN = {"AAA_small_tank_entity": entity("AAA_small_tank_entity", RIFLE), "BBB_small_tank_entity": entity("BBB_small_tank_entity", BARREL),
       "CCC_small_tank_entity": entity("CCC_small_tank_entity", BARREL), "small_tank_entity": entity("small_tank_entity", BARREL),
       "AAA_big_tank_entity": entity("AAA_big_tank_entity", "big_flash")}


class EntityParticles(unittest.TestCase):
    def test_the_kind_is_the_entities_named_like_the_reference(self) -> None:
        self.assertEqual(sk.kin_entities(list(KIN), "AAA_small_tank_entity"),
                         ["AAA_small_tank_entity", "BBB_small_tank_entity", "CCC_small_tank_entity", "small_tank_entity"])

    def test_keep_particle_is_not_a_particle(self) -> None:
        self.assertEqual(sk.state_particles(KIN["AAA_small_tank_entity"]), {"idle": [], "attack": [RIFLE]})

    def test_the_odd_reference_is_conformed_to_the_majority(self) -> None:
        majority = sk.majority_particles([KIN[n] for n in sk.kin_entities(list(KIN), "AAA_small_tank_entity")])
        self.assertEqual(majority["attack"], [BARREL])
        odd = KIN["AAA_small_tank_entity"]
        self.assertEqual(sk.foreign_particles(odd, majority), [("attack", RIFLE)])
        fixed, changes = sk.conform_particles(odd, majority)
        self.assertEqual(sk.foreign_particles(fixed, majority), [])
        self.assertIn(f'node="barrel" particle = "{BARREL}"  keep_particle = yes sound = {{ soundeffect = gun }}', fixed)
        self.assertEqual(changes, [f"attack: + {BARREL}", f"attack: - {RIFLE}"])

    def test_the_units_own_particle_is_not_judged(self) -> None:
        majority = {"attack": [BARREL]}
        self.assertEqual(sk.foreign_particles(entity("veh_x_entity", "veh_x_fire"), majority, own_prefix="veh_x_"), [])

    def test_a_tank_fires_vanillas_light_tank_barrel_particles(self) -> None:
        states = sk.kind_contract("vehicle")["entity"]["particles"]["states"]
        for state in ("attack", "defend", "support_attack"):
            self.assertEqual(states[state], ["light_tank_attack_barrel_particle", "light_tank_attack_barrel_smoke_particle"])
            self.assertNotIn("rifle_muzzle_particle", states[state])


if __name__ == "__main__":
    unittest.main()
