"""Orchestration of the fixed-tick systems of a level.

``GameplayLoop`` owns the *order* in which a level's systems run; the systems
themselves are assembled by :class:`~src.simulation.level.level.Level` and injected
here, so each one stays independently testable.  The level is
then a strict facade: :meth:`~src.simulation.level.level.Level.update` delegates
its whole tick — debug spawner, simulation, camera, notifications and
rollback bookkeeping — to :meth:`update` below.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING, cast

import pygame
from pygame.sprite import Group

from src.shared.debug_records import TickTimes
from src.simulation.combat.combatant_protocol import Combatant
from src.simulation.entities.entity import Entity
from src.simulation.level.systems.camera_system import CameraSystem
from src.simulation.level.systems.combat_system import CombatSystem, GuardEvent
from src.simulation.level.systems.contact_damage import ContactDamageSystem
from src.simulation.level.systems.contact_system import ContactSystem, ImpactEvent
from src.simulation.level.systems.feedback_system import FeedbackSystem
from src.simulation.level.systems.hazard_damage import Hazard, HazardDamageSystem
from src.simulation.level.systems.hazard_system import HazardSystem
from src.simulation.level.systems.notification_system import NotificationSystem
from src.simulation.level.systems.physics_system import PhysicsSystem
from src.simulation.level.systems.platform_system import PlatformSystem
from src.simulation.level.systems.progression_system import ProgressionSystem
from src.simulation.level.systems.respawn_system import PlayerRespawnSystem
from src.simulation.level.systems.separation_system import SeparationSystem
from src.simulation.level.systems.spawn_system import SpawnSystem
from src.simulation.level.systems.tick_system import TickOwner, TickSystem

if TYPE_CHECKING:
    from src.simulation.level.systems.projectile_system import ProjectileSystem
from src.simulation.ai.director import CombatDirector
from src.simulation.entities.enemies.enemy import Enemy
from src.simulation.entities.player import Player
from src.simulation.entities.projectile import STONE_CONFIG
from src.simulation.perception.awareness import Phase
from src.simulation.perception.interests import InterestBoard
from src.simulation.perception.model import Noise
from src.simulation.perception.system import NullPerceptionSystem, PerceptionSystem
from src.simulation.physics.entity_grid import EntityGrid
from src.simulation.physics.spatial_hash import SpatialHash
from src.simulation.rollback import RollbackSystem
from src.simulation.settings import Corpse, Crouch, Distraction, Physics, World
from src.simulation.sprite_groups import SpriteGroups
from src.simulation.states.enemy_states import EnemyState

__all__ = [
    "CombatLoop",
    "GameplayLoop",
    "boss_arena_active",
    "concealment_of",
    "stealth_state_of",
]


def stealth_state_of(phases: Iterable[Phase], concealment: float) -> str:
    """The player's read: spotted, suspicious, hidden or exposed.

    ``hidden`` needs concealment; ``exposed`` is simply being in the open with
    nobody yet reacting. One string, no state, so the HUD can trust it.
    """
    worst = max(phases, key=list(Phase).index, default=Phase.UNAWARE)
    if worst is Phase.ALERT:
        return "spotted"
    if worst is Phase.SUSPICIOUS:
        return "suspicious"
    return "hidden" if concealment > 0.0 else "exposed"


def boss_arena_active(
    player_box: pygame.FRect,
    boss_zones: Iterable[pygame.FRect],
    fighters: Iterable[Entity],
) -> bool:
    """Whether the player is inside an arena that still holds a living boss.

    Recomputed every tick rather than latched: leaving the zone is retreating,
    and a dead boss frees the exit at once. Pure, so it is tested without a
    running level.
    """
    for zone in boss_zones:
        if not zone.colliderect(player_box):
            continue
        for fighter in fighters:
            if (
                isinstance(fighter, Enemy)
                and fighter.boss_config is not None
                and not fighter.is_dead
                and zone.colliderect(fighter.hitbox)
            ):
                return True
    return False


def concealment_of(box: pygame.FRect, zones: Iterable[pygame.FRect]) -> float:
    """How much of ``box`` the hiding ``zones`` cover, from 0 to 1.

    The share of the hitbox area inside the zones, not a boolean: half in the
    grass is half hidden. Derived every tick, so a rollback has nothing to
    restore, and pure, so it is tested without a level.
    """
    area = box.width * box.height
    if area <= 0.0:
        return 0.0
    overlaps: list[pygame.FRect] = []
    for zone in zones:
        left = max(zone.left, box.left)
        right = min(zone.right, box.right)
        top = max(zone.top, box.top)
        bottom = min(zone.bottom, box.bottom)
        if right > left and bottom > top:
            overlaps.append(pygame.FRect(left, top, right - left, bottom - top))
    if not overlaps:
        return 0.0
    return min(1.0, _union_area(overlaps) / area)


def _union_area(rects: list[pygame.FRect]) -> float:
    """Area covered by at least one rectangle.

    A sweep over the x edges: in each vertical strip the covered height is the
    union of the y spans. Two overlapping grass patches then hide as much as
    their union, not as much as the best of them.
    """
    edges = sorted({rect.left for rect in rects} | {rect.right for rect in rects})
    total = 0.0
    for x0, x1 in zip(edges, edges[1:], strict=False):
        spans = sorted(
            (rect.top, rect.bottom) for rect in rects if rect.left <= x0 and rect.right >= x1
        )
        merged: list[list[float]] = []
        for top, bottom in spans:
            if merged and top <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], bottom)
            else:
                merged.append([top, bottom])
        covered = sum(bottom - top for top, bottom in merged)
        total += covered * (x1 - x0)
    return total


class CombatLoop:
    """The combat core of a tick: hit-stop, separation, hit detection, reaping.

    Usable on its own, which is what the combat tests build. A level builds a
    :class:`GameplayLoop`, which is this core plus every world stage.
    """

    def __init__(
        self,
        contact_system: ContactSystem | None = None,
        feedback_system: FeedbackSystem | None = None,
    ) -> None:
        # Unified offensive-contact pipeline: one shared engine for
        # melee, projectiles, hazards and contact damage (injected by Level
        # in production; created here for combat-only test fixtures). Its
        # tick accumulator is what the debug metrics panel surfaces.
        self.contact_system: ContactSystem = (
            contact_system if contact_system is not None else ContactSystem()
        )
        self.combat_system: CombatSystem = CombatSystem(contact_system=self.contact_system)
        self.separation_system: SeparationSystem = SeparationSystem()
        # Per-tick hash over the live entities, rebuilt in one O(n) pass at the
        # start of ``process_combat_and_separation`` and shared with every
        # pairing system, so a pair search is a local query.
        self.entity_grid: EntityGrid = EntityGrid(cell_size=World.HASH_CELL_SIZE)
        #: Leaves a body behind for a reaped fighter; nothing without one.
        self.reaper_feedback: FeedbackSystem | None = feedback_system
        #: Where a death is announced as something worth investigating. A bare
        #: combat loop has nothing listening; a level wires the perception board.
        self.interest_sink: InterestBoard | None = None

    def begin_tick(self, delta_time: float) -> float:
        """Advance hit-stop timing and return the simulation delta."""
        simulation_suspended = self.combat_system.in_hit_stop
        self.combat_system.update_timer(delta_time)
        if not simulation_suspended:
            self.contact_system.begin_tick()
        return 0.0 if simulation_suspended else delta_time

    def _collect_guard_events(self) -> list[GuardEvent]:
        """Take this tick's guard events from the melee system."""
        events = list(self.combat_system.guard_events)
        self.combat_system.guard_events.clear()
        return events

    def _collect_impact_events(self) -> list[ImpactEvent]:
        """Take this tick's landed hits from the melee system."""
        events = list(self.combat_system.impact_events)
        self.combat_system.impact_events.clear()
        return events

    @staticmethod
    def _fighters(groups: SpriteGroups) -> tuple[Entity, ...]:
        """Dense rows first, then any sprite filed without going through add_fighter.

        A few test fixtures -- and a legacy debug path -- add a fighter straight
        to ``entity_sprites``. Those have no dense row, so the roster is their
        union: no fighter silently disappears from the tick because it skipped
        the registration seam.
        """
        table = groups.movement_table
        if table is None:
            return tuple(cast(Iterable[Entity], groups.entity_sprites))
        bound = tuple(table.iter_entities())
        bound_ids = {id(entity) for entity in bound}
        extra = tuple(
            cast(Entity, getattr(sprite, "entity", sprite))
            for sprite in groups.entity_sprites
            if id(getattr(sprite, "entity", sprite)) not in bound_ids
        )
        return bound + extra

    def process_combat_and_separation(
        self,
        effective_delta: float,
        combat_sprites: Iterable[Combatant],
        entity_sprites: Group[pygame.sprite.Sprite],
        groups: SpriteGroups | None = None,
        fighters: tuple[Entity, ...] | None = None,
    ) -> None:
        if effective_delta <= 0.0:
            return

        if fighters is None:
            fighters = (
                self._fighters(groups)
                if groups is not None
                else tuple(cast(Iterable[Entity], entity_sprites))
            )
        self.entity_grid.rebuild(fighters)
        displaced = self.separation_system.process(fighters, self.entity_grid)
        combat_table = groups.combat_table if groups is not None else None
        combatants = (
            fighters
            if combat_table is not None
            else tuple(cast(Iterable[Combatant], combat_sprites))
        )
        # Only the fighters separation actually pushed need their attack box
        # re-positioned: it is derived from the hitbox, and separation moved
        # that after ``Entity.update`` had already synced it.
        for combatant in displaced:
            combatant.combat.sync_attack_box()
        self.combat_system.process_attacks(cast(Iterable[Combatant], combatants), self.entity_grid)

    def remove_dead_entities(
        self,
        entity_sprites: Iterable[Entity],
        player: Entity | None,
        delta_time: float = 0.0,
    ) -> None:
        """Reap the dead, after their body has lingered for a while.

        A corpse is not removed the instant it dies: it stays in the world for
        ``Corpse.LINGER_S``, visible, and leaves one interest at the moment of
        death so the rest of the squad can come and look. Only then is it reaped.
        """
        for sprite in tuple(entity_sprites):
            entity = getattr(sprite, "entity", sprite)
            if not entity.is_dead or entity is player:
                continue
            if entity.corpse_timer <= 0.0:
                entity.corpse_timer = Corpse.LINGER_S
                if self.interest_sink is not None:
                    self.interest_sink.emit(
                        "corpse",
                        entity.hitbox.centerx,
                        entity.hitbox.centery,
                        priority=1,
                        lifetime=Corpse.LINGER_S,
                    )
                continue
            entity.corpse_timer = max(0.0, entity.corpse_timer - delta_time)
            if entity.corpse_timer > 0.0:
                continue
            if self.reaper_feedback is not None:
                self.reaper_feedback.before_removal(entity)
            entity.kill()


class GameplayLoop(CombatLoop):
    """Sequence a level's systems for one fixed simulation tick.

    Every stage is required: a loop that cannot run a tick cannot be built,
    so there is nothing for :meth:`update` to check before it starts. The
    combat core alone is :class:`CombatLoop`.
    """

    def __init__(
        self,
        *,
        platform_system: PlatformSystem,
        physics_system: PhysicsSystem,
        hazard_system: HazardSystem,
        contact_damage_system: ContactDamageSystem,
        hazard_damage_system: HazardDamageSystem,
        respawn_system: PlayerRespawnSystem,
        progression_system: ProgressionSystem,
        spawn_system: SpawnSystem,
        camera_system: CameraSystem,
        notification_system: NotificationSystem,
        tick_system: TickSystem,
        projectile_system: ProjectileSystem,
        feedback_system: FeedbackSystem,
        contact_system: ContactSystem | None = None,
        held_keys: Callable[[], Sequence[bool]] | None = None,
        perception_system: PerceptionSystem | NullPerceptionSystem | None = None,
        spatial_hash: SpatialHash | None = None,
        view_size: tuple[int, int] | None = None,
        hide_zones: tuple[pygame.FRect, ...] = (),
        boss_zones: tuple[pygame.FRect, ...] = (),
        combat_director: CombatDirector | None = None,
        on_reinforce: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(contact_system=contact_system, feedback_system=feedback_system)
        # World stages, assembled by the level and run in the order below.
        self.platform_system = platform_system
        self.physics_system = physics_system
        self.hazard_system = hazard_system
        self.contact_damage_system = contact_damage_system
        self.hazard_damage_system = hazard_damage_system
        self.respawn_system = respawn_system
        self.progression_system = progression_system
        # Cross-cutting stages: head (debug spawner) and tail (camera,
        # notifications, tick bookkeeping) of the same pipeline.
        self.spawn_system = spawn_system
        self.camera_system = camera_system
        self.notification_system = notification_system
        self.tick_system = tick_system
        self.projectile_system = projectile_system
        self.feedback_system = feedback_system
        self.perception_system = (
            perception_system if perception_system is not None else NullPerceptionSystem()
        )
        # Deaths become interests the guards can find, through the same board a
        # level snapshots.
        self.interest_sink = self.perception_system.interest_board
        self.spatial_hash = spatial_hash
        # The view the player sees, for the off-screen hearing rule. None in a
        # headless tick, where the rule simply does not apply.
        self.view_size = view_size
        #: Hiding places, read from the level's object layer. Empty is a level
        #: with no cover, where concealment is simply always zero.
        self.hide_zones = hide_zones
        #: Arenas that keep the exit closed while their boss lives.
        self.boss_zones = boss_zones
        #: Pacing of the fight; None in a combat-only fixture.
        self.combat_director = combat_director
        #: What to do when backup is called -- by radio or by the director's
        #: wave pacing. None in a fixture, so nothing is consumed there.
        self.on_reinforce = on_reinforce
        # Tick-local origin for hit noises; refreshed in ``update`` before any
        # combat runs, so no hit is announced from a stale position.
        self._last_player_center: tuple[float, float] = (0.0, 0.0)
        # The application supplies the one hardware snapshot per tick; a bare
        # headless loop has no keys, which keeps simulation display-independent.
        self.tick_times: TickTimes | None = None
        self._held_keys = held_keys if held_keys is not None else (lambda: ())

    def update(
        self,
        raw_delta: float,
        groups: SpriteGroups,
        player: Player,
        level: TickOwner,
        rollback: RollbackSystem,
    ) -> None:
        """Run every stage of one tick, in the order below.

        Stage          | Purpose                         | Order invariant
        ---------------|---------------------------------|----------------------
        spawner        | decay cooldowns, debug spawns   | raw delta, before hit-stop
        hit-stop       | decide the simulation delta     | a frozen tick skips the world
        sweep origins  | capture this tick's geometry    | before any movement or attack
        perception     | sight, hearing, awareness       | before AI and movement, world clock
        platforms      | move carried platforms          | before entity integration
        hazards        | move hazards                    | before entity integration
        physics        | integrate entities              | before separation / melee
        feedback       | movement feedback               | after physics
        launch shots   | drain phase launches            | before combat resolution
        combat+separation | melee pairs, push apart      | after physics, before projectiles
        projectiles    | advance and resolve shots       | after launch, after melee
        damage         | contact and hazard damage       | after all offensive boxes exist
        deaths         | reap the dead                   | after damage
        respawn        | place the respawned             | after reaping
        progression    | exit flag                       | after respawn
        camera         | ease toward the player          | frozen ticks still run it
        notifications  | emit level milestones           | frozen ticks still run it
        tick counter   | record the rollback snapshot    | last, after everything above

        The entity grid is rebuilt at the start of ``process_combat_and_separation``,
        *before* separation pushes entities apart; the damage systems that follow
        reuse that same grid. Reordering either step silently changes collision
        results, which is why the order is listed here in one place.
        """
        for fighter in groups.entity_sprites:
            entity = cast(Entity, fighter)
            entity.render_hints.previous_center = entity.hitbox.center
        self._last_player_center = (player.hitbox.centerx, player.hitbox.centery)
        self.contact_system.trace.level_tick = level.tick
        effective_delta = self.begin_tick(raw_delta)
        arena: pygame.FRect | None = None

        if effective_delta > 0.0:
            self.spawn_system.process(raw_delta, player, self._held_keys())
            fighters = self._fighters(groups)
            arena = self._prepare_tick(groups, fighters, player)
            world_delta = effective_delta * player.world_time_scale
            if self.tick_times:
                self.tick_times.mark("Prepare")
            self._perceive(groups, fighters, player, world_delta)
            if self.tick_times:
                self.tick_times.mark("Perception")
            self._interact(groups, fighters, player, effective_delta, world_delta)

        # The tail runs on a frozen tick too: the camera keeps easing and the
        # tick is still counted and recorded. Inside a boss arena the view is
        # kept on the room.
        self.camera_system.process(raw_delta, player, arena)
        self.notification_system.process(
            player,
            deaths=self.respawn_system.deaths,
            exit_reached=self.progression_system.exit_reached,
        )
        self.tick_system.process(level, rollback)
        if self.tick_times:
            self.tick_times.mark("Tail")

    def _prepare_tick(
        self, groups: SpriteGroups, fighters: tuple[Entity, ...], player: Player
    ) -> pygame.FRect | None:
        arena = self._active_arena(fighters, player)
        if arena is not None:
            self._introduce_boss(arena, fighters)
        # The tick frontier: one capture per tick, before any movement or
        # attack start, so a sweep covers the whole tick including the
        # platform carry. Covers sprites spawned this tick too.
        for sprite in fighters:
            if isinstance(sprite, Entity):
                sprite.capture_sweep_origin()
        for combatant in groups.combat_sprites:
            cast(Combatant, combatant).combat.capture_attack_origin()
        return arena

    def _perceive(
        self, groups: SpriteGroups, fighters: tuple[Entity, ...], player: Player, world_delta: float
    ) -> None:
        # Perception reads last tick's geometry, before any movement, and
        # advances on the enemies' clock rather than the player's: a slowed
        # world must not make guards wiser than their own states.
        concealment = self._concealment(player)
        watchers = tuple(
            fighter for fighter in fighters if isinstance(fighter, Enemy) and not fighter.is_dead
        )
        self.perception_system.process(
            world_delta,
            watchers,
            player,
            self.spatial_hash,
            groups.collision_sprites,
            self._on_screen(player),
            concealment,
        )
        # Presentation-only read-out for the HUD: one glance tells the
        # player whether they are hidden, in the open or caught.
        player.render_hints.stealth_state = stealth_state_of(
            (watcher.perception.phase for watcher in watchers),
            concealment,
        )
        player.render_hints.alert_phase = self.perception_system.alert_board.phase.value
        self._advance_director(fighters, world_delta)
        if self.on_reinforce is not None:
            radio = self.perception_system.alert_board.take_radio()
            wave = self.combat_director is not None and self.combat_director.tick_release(
                world_delta
            )
            if radio or wave:
                self.on_reinforce()

    def _interact(
        self,
        groups: SpriteGroups,
        fighters: tuple[Entity, ...],
        player: Player,
        effective_delta: float,
        world_delta: float,
    ) -> None:
        self.platform_system.process(world_delta)
        self.hazard_system.process(world_delta)
        timer = self.tick_times
        if timer:
            timer.mark("Platforms")
            for fighter in fighters:
                fighter.tick_times = timer
        try:
            self.physics_system.process(effective_delta, world_delta, player, fighters)
        finally:
            if timer:
                for fighter in fighters:
                    fighter.tick_times = None
                timer.mark("Physics")
        self._throw_stone(player, effective_delta)
        self.feedback_system.after_movement(effective_delta, fighters)
        self._launch_shots(cast(Iterable[Combatant], groups.combat_sprites))

        if timer:
            timer.mark("Launch")
        self.process_combat_and_separation(
            effective_delta,
            cast(Iterable[Combatant], groups.combat_sprites),
            groups.entity_sprites,
            groups,
            fighters,
        )
        if timer:
            timer.mark("Melee")
        self.projectile_system.process(world_delta, self.entity_grid, fighters)
        if timer:
            timer.mark("Shots")
        self.feedback_system.after_combat(
            self.combat_system.impact,
            self._collect_guard_events(),
            player,
            self.camera_system,
            self._collect_impact_events(),
        )
        self.contact_damage_system.process(cast(Iterable[Combatant], fighters), self.entity_grid)
        self.hazard_damage_system.process(
            cast(Iterable[Combatant], fighters),
            cast(Iterable[Hazard], groups.hazard_sprites),
            self.entity_grid,
        )
        if timer:
            timer.mark("Damage")
        self.remove_dead_entities(fighters, player, effective_delta)

        self.respawn_system.process(effective_delta, fighters)
        # An arena holds the exit shut until its boss is down. Derived
        # from who is alive and where, so a rollback has nothing to restore.
        if not boss_arena_active(player.hitbox, self.boss_zones, fighters):
            self.progression_system.process(player)

    def _active_arena(self, fighters: tuple[Entity, ...], player: Player) -> pygame.FRect | None:
        """The arena the player is committed to, if any."""
        for zone in self.boss_zones:
            if boss_arena_active(player.hitbox, (zone,), fighters):
                return zone
        return None

    def _introduce_boss(self, arena: pygame.FRect, fighters: tuple[Entity, ...]) -> None:
        """Play the entrance beat once: a short invulnerable pause and a flash.

        ``boss_introduced`` is snapshotted, so a rewind into the entrance does
        not replay it.
        """
        for fighter in fighters:
            if (
                isinstance(fighter, Enemy)
                and fighter.boss_config is not None
                and not fighter.is_dead
                and arena.colliderect(fighter.hitbox)
            ):
                # The mind decides the beat and is idempotent; the arena only
                # says when it is allowed to start.
                fighter.boss_introduce()

    def _throw_stone(self, player: Player, delta_time: float) -> None:
        """Turn a throw request into one stone, on cooldown.

        The request is a one-tick flag from the input handler; the cooldown is
        player state, so a rollback restores both. The stone hurts nothing --
        it makes a noise and an interest where it lands.
        """
        player.throw_cooldown = max(0.0, player.throw_cooldown - delta_time)
        if not player.throw_requested:
            return
        player.throw_requested = False
        if player.throw_cooldown > 0.0:
            return
        player.throw_cooldown = Distraction.COOLDOWN_S
        side = 1.0 if player.facing_right else -1.0
        self.projectile_system.spawn(
            STONE_CONFIG,
            pos=(
                player.hitbox.centerx + side * player.hitbox.width / 2.0,
                player.hitbox.centery - 8.0,
            ),
            velocity=(Distraction.SPEED * side, Distraction.RISE),
            faction=player.faction,
            shooter_id=player.id,
        )

    def _advance_director(self, fighters: tuple[Entity, ...], delta_time: float) -> None:
        """Feed the director this tick's heat and crowd."""
        if self.combat_director is None:
            return
        engaged = sum(
            1
            for fighter in fighters
            if isinstance(fighter, Enemy)
            and fighter.state_machine.current_state_name
            in (EnemyState.CHASE, EnemyState.ATTACK, EnemyState.CHARGE)
        )
        self.combat_director.advance(delta_time, self.perception_system.alert_board.level, engaged)

    def _concealment(self, player: Player) -> float:
        """How much of the player is hidden: a hiding zone, or a low profile.

        Crouching is not as good as grass, but it is something: the max, not the
        sum, so a duck in a bush does not become invisible twice over.
        """
        zone = concealment_of(player.hitbox, self.hide_zones)
        return max(zone, Crouch.CONCEALMENT if player.crouching else 0.0)

    def _on_screen(self, player: Player) -> Callable[[float, float], bool] | None:
        """A view test centred on the player, or None without a view size.

        The camera follows the player, so the view is approximated as the
        viewport around it. That is deliberately a rule about the camera and
        not about the guard: it only lowers what an off-screen guard hears.
        """
        if self.view_size is None:
            return None
        half_width = self.view_size[0] / 2.0
        half_height = self.view_size[1] / 2.0
        center_x, center_y = player.hitbox.centerx, player.hitbox.centery

        def visible(x: float, y: float) -> bool:
            return abs(x - center_x) <= half_width and abs(y - center_y) <= half_height

        return visible

    def _launch_shots(self, combatants: Iterable[Combatant]) -> None:
        """Put in flight every shot a phase threw this tick, from the hand forward."""
        from src.simulation.entities.shots import SHOTS, charged

        for fighter in combatants:
            for name, charge in fighter.combat.state.take_launches():
                spec = charged(SHOTS[name], charge)
                side = 1.0 if fighter.facing_right else -1.0
                width, height = spec.config.size
                x = fighter.hitbox.centerx + spec.muzzle[0] * side - width / 2.0
                y = fighter.hitbox.centery + spec.muzzle[1] - height / 2.0
                self.projectile_system.spawn(
                    spec.config,
                    pos=(x, y),
                    velocity=(spec.speed * side, spec.rise),
                    faction=fighter.faction,
                    shooter_id=fighter.id,
                )

    def flush_combat_trace(self) -> None:
        """Dump the buffered hit candidates when the debug trace is on.

        Called once per frame by the application, never from inside a tick:
        file I/O does not belong in the simulation. Off by default (``DEBUG``
        + ``DEBUG_COMBAT_DUMP``); the path lives under ``logs/``.
        """
        trace = self.contact_system.trace
        if not trace.enabled or len(trace) == 0:
            return
        from pathlib import Path  # local: keep import cost off the hot path

        trace.drain_jsonl(Path("logs") / "combat_trace.jsonl")

    def _collect_guard_events(self) -> list[GuardEvent]:
        """Take this tick's guard events from the melee and projectile systems."""
        events = super()._collect_guard_events()
        events.extend(self.projectile_system.guard_events)
        self.projectile_system.guard_events.clear()
        for event in events:
            if event.kind in ("guard", "clash") and event.point is not None:
                self.perception_system.noise_queue.emit(
                    Noise(event.point[0], event.point[1], 1.0, "guard", priority=2)
                )
        return events

    def _collect_impact_events(self) -> list[ImpactEvent]:
        """Take this tick's landed hits from the melee and projectile systems."""
        events = super()._collect_impact_events()
        events.extend(self.projectile_system.impact_events)
        self.projectile_system.impact_events.clear()
        for event in events:
            loudness = min(1.0, 0.4 + event.strength / Physics.MAX_FALL_SPEED)
            self.perception_system.noise_queue.emit(
                Noise(
                    self._last_player_center[0],
                    self._last_player_center[1],
                    loudness,
                    "hit",
                    priority=2,
                )
            )
        return events
