"""Okarun-inspired MVP: authoritative melee, wall-clipped dash, shield and burst."""
import math
import struct
from battle_runtime import TankActions
from combat_math import D
from combat_protocol import props, scene
from melee_common import aimed, enemies, in_cone, prepare_displacement
from combat_geometry import actor_contact

SLOTS = {0:990100, 1:990201, 2:990301, 10:990401}

class OkarunActions(TankActions):
    def _cooldown(self, slot, changed=False):
        body = props(SLOTS[slot], slot, end=self.cooldowns[slot])
        return (1579, body) if changed and self.id == 1 else (1572, body + struct.pack('<I', self.id))

    def _speed(self, now):
        return round(super()._speed(now) * (1.5 if self.has_buff(990402, now) else 1))

    def fire_interval(self, now):
        return max(1, round(super().fire_interval(now) / (1.4 if self.has_buff(990402, now) else 1)))

    def cast(self, slot, start, dest, target_id, now):
        if slot not in SLOTS or not self.alive or self.blocked('attack', now) or self.skill_sealed(slot, now) or self.cooldowns[slot] > now:
            return []
        # All ranges originate at the server pose, never at a supplied cursor.
        start = self.position_at(now)
        if slot in (0, 1) and start == dest:
            return []
        duration = {0:self.fire_interval(now), 1:7000, 2:12000, 10:22000}[slot]
        self.cooldowns[slot] = now + self.skill_cooldown(duration, slot)
        packets = [scene(skills=(self._skill_event(SLOTS[slot], start, dest),))]
        if slot == 0:
            targets = [a for a in enemies(self) if in_cone(a.position_at(now), start, dest, 180, 100) and self.arena.geometry.wall_contact(start,a.position_at(now)) is None]
            if targets:
                target = min(targets, key=lambda a:math.dist(start, a.position_at(now)))
                packets += self.damage(self.combat_stat('iAttack', now), now, target=target, basic=True)[0]
        elif slot == 1:
            start, stopped = prepare_displacement(self, now, cancel_motion=True)
            end = self.blink_destination(start, aimed(start, dest, 340))
            self.motion = (start, end, now, now + 240)
            self.motion_kind, self.forced_until = 1, now + 240
            packets += stopped + [scene(moves=(self._move_event(end, round(math.dist(start,end)/.24), 1),))]
            self._queue(now + 240, 'okarun_dash', dict(generation=self.generation,motion=self.motion,power=self.combat_stat('iAttack', now)))
        elif slot == 2:
            packets += self.add_shield(990302, self.max_hp * D('.18'), now, duration=4000)
        else:
            packets += self._buff(990402, now, duration=6000)
            packets += self.sync_speed(now)
        return packets + [self._cooldown(slot)]

    def _event(self, now, kind, data):
        if kind != 'okarun_dash':
            return super()._event(now, kind, data)
        cast, = data
        generation, motion, power = cast['generation'], cast['motion'], cast['power']
        if not self.alive or self.generation != generation or self.motion != motion:
            return []
        start, end, _, _ = motion
        self.position, self.motion, self.forced_until = end, None, now
        packets = [scene(moves=(self._move_event(end, 0, 5),))]
        for target in enemies(self, area=True):
            if actor_contact(start, end, target, now, now, radius=52) is not None:
                packets += self.damage(power * D('1.5'), now, target=target)[0]
        return packets
