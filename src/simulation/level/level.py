"""
The Level facade: it builds a world and delegates its tick to the systems.
"""

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, cast

import pygame

if TYPE_CHECKING:
    from src.simulation.sprites import MovingPlatform

from src.platform.input.input_manager import InputManager
from src.shared.contracts import (
    AssetPort,
    CameraPort,
    FrameContext,
    FxPort,
    SnapshotPort,
    WorldRendererPort,
)
from src.shared.events import EventBus, LevelStarted
from src.simulation.ai.director import CombatDirector
from src.simulation.ai.roles import RoleCoordinator
from src.simulation.combat.combat_component import CombatComponent
from src.simulation.data.provider import GameplayData
from src.simulation.entities.enemies.enemy import Enemy
from src.simulation.entities.entity import Entity, EntitySnapshot
from src.simulation.entities.id_factory import IdFactory
from src.simulation.entities.player import Player
from src.simulation.entities.projectile import Projectile
from src.simulation.level.level_data import LevelConfig, LevelData
from src.simulation.level.scene_host import SceneHost
from src.simulation.level.systems.camera_system import CameraSystem
from src.simulation.level.systems.contact_damage import ContactDamageSystem
from src.simulation.level.systems.contact_system import ContactSystem
from src.simulation.level.systems.feedback_system import FeedbackSystem, default_fx
from src.simulation.level.systems.gameplay_loop import GameplayLoop
from src.simulation.level.systems.hazard_damage import HazardDamageSystem
from src.simulation.level.systems.hazard_system import HazardSystem
from src.simulation.level.systems.notification_system import NotificationSystem
from src.simulation.level.systems.physics_system import PhysicsSystem
from src.simulation.level.systems.platform_system import PlatformSystem
from src.simulation.level.systems.progression_system import ProgressionSystem
from src.simulation.level.systems.projectile_system import ProjectileSystem
from src.simulation.level.systems.respawn_system import PlayerRespawnSystem
from src.simulation.level.systems.spawn_system import SpawnSystem
from src.simulation.level.systems.tick_system import TickSystem
from src.simulation.level.world_builder import WorldBuilder
from src.simulation.perception.model import Noise
from src.simulation.perception.system import PerceptionSystem
from src.simulation.physics.platform_graph import PlatformGraph
from src.simulation.physics.spatial_hash import SpatialHash, SpatialHashMember
from src.simulation.rollback import (
    LevelSnapshot,
    PlatformSnapshot,
    ProjectileSnapshot,
    RollbackSystem,
)
from src.simulation.settings import Debug, Tuning, World
from src.simulation.sprite_groups import SpriteGroups

#: Renderer factory installed by the composition root. A headless caller may
#: inject its own port; the default is built by presentation, which simulation
#: must not import from inside a tick or a constructor.
RendererFactory = Callable[
    [pygame.Surface, LevelConfig, object | None, CameraPort | None], WorldRendererPort
]

_renderer_factory: RendererFactory | None = None


def install_default_renderer(factory: RendererFactory) -> None:
    """Install the renderer used when a caller supplies none."""
    global _renderer_factory  # noqa: PLW0603 - one composition-root hook
    _renderer_factory = factory


def _default_renderer(
    surface: pygame.Surface,
    config: LevelConfig,
    overlay: object | None,
    camera: CameraPort | None = None,
) -> WorldRendererPort:
    if _renderer_factory is None:
        raise RuntimeError("No renderer factory installed; install one at the composition root")
    return _renderer_factory(surface, config, overlay, camera)


logger = logging.getLogger(__name__)


def zones_named(level_data: LevelData, name: str) -> tuple[pygame.FRect, ...]:
    """Every object called ``name`` with a real size, as world rectangles.

    A zone is a place, not an entity: no sprite, no update, no state. It is
    therefore read straight from the object layer instead of being registered
    in ``OBJECT_FACTORIES`` and instantiated.
    """
    zones: list[pygame.FRect] = []
    for layer in level_data.object_layers.values():
        for obj in layer.objects:
            if obj.name == name and obj.width > 0 and obj.height > 0:
                zones.append(pygame.FRect(obj.x, obj.y, obj.width, obj.height))
    return tuple(zones)


def hide_zones_from(level_data: LevelData) -> tuple[pygame.FRect, ...]:
    """Places where a fighter can be out of sight: grass, alcoves, doorways."""
    return zones_named(level_data, "hide_zone")


def boss_zones_from(level_data: LevelData) -> tuple[pygame.FRect, ...]:
    """Arena bounds: while a boss lives inside one, the player is committed."""
    return zones_named(level_data, "boss_zone")


class Level:
    """
    One game level: world assembly, simulation entry point and rendering.

    The level owns the world (sprite groups, camera, spatial hash), assembles
    the systems that make up its tick, and re-exposes the state they hold
    (``respawn_timer``/``deaths``/``exit_reached``) directly from them.

    It is a *strict facade* over those systems: :meth:`update`
    is a single delegation to
    :meth:`~src.simulation.level.systems.gameplay_loop.GameplayLoop.update` — the
    debug spawner, every simulation stage, the camera follow, the event-bus
    notifications and the end-of-tick rollback snapshot all run inside the
    pipeline now.
    """

    def __init__(
        self,
        surface: pygame.Surface,
        level_data: LevelData,
        input_manager: InputManager,
        level_id: int = 0,
        events: EventBus | None = None,
        rollback_enabled: bool = False,
        gameplay_data: GameplayData | None = None,
        overlay: object | None = None,
        renderer: WorldRendererPort | None = None,
        camera: CameraPort | None = None,
        asset_port: AssetPort | None = None,
        tuning: Tuning | None = None,
        fx_port: FxPort | None = None,
        held_keys: Callable[[], Sequence[bool]] | None = None,
    ) -> None:
        """
        Initialize the level from parsed TMX data and build the world.

        Args:
            surface: The Pygame surface to draw on.
            level_data: Parsed level data containing tile layers and objects.
            input_manager: The input manager used by the player.
            level_id: Numeric id of the level (event payloads, Phase 2 #5).
            events: Optional event bus; emissions are notifications only
                (subscribers must never mutate the simulation).
            rollback_enabled: Opt-in per-tick snapshot recording for the
                local rollback core. Off by default: recording
                costs a full state capture each tick and only netcode,
                rewind-the-tape, or tests need it.
            gameplay_data: Optional gameplay-data bundle.
                When given, the player config, enemy configs and level
                paths are taken from the JSON assets instead of the
                built-in Python values.
        """
        self.surface = surface
        self.input_manager = input_manager
        self.level_data = level_data
        #: Places where a fighter is out of sight: tall grass, an alcove, a
        #: doorway. Geometric data, read once from the object layer.
        self.hide_zones = hide_zones_from(level_data)
        #: Boss arenas: rectangles that hold the player in while a boss lives.
        self.boss_zones = boss_zones_from(level_data)
        #: An explicit producer choice survives a display-format change. The
        #: module default is used until a caller opts in or out on this level.
        self._bake_override: bool | None = None

        self.groups = SpriteGroups()
        from src.simulation.ecs.combat_table import CombatTable
        from src.simulation.ecs.geometry_table import GeometryTable
        from src.simulation.ecs.movement_table import MovementTable
        from src.simulation.ecs.vitals_table import VitalsTable

        self.movement_table = MovementTable()
        self.groups.movement_table = self.movement_table
        self.vitals_table = VitalsTable()
        self.groups.vitals_table = self.vitals_table
        self.geometry_table = GeometryTable()
        self.groups.geometry_table = self.geometry_table
        self.combat_table = CombatTable()
        self.groups.combat_table = self.combat_table

        # The camera no longer knows about the window: it is given the framing,
        # a constant in world units, and reads its scale off the render target
        # it is handed. That is what stops a resolution from widening what the
        # player sees -- the viewport is the same on a 1366x768 laptop and on a
        # 4K screen.
        selected: WorldRendererPort = (
            _default_renderer(surface, level_data.config, overlay, camera)
            if renderer is None
            else renderer
        )
        self.renderer = selected
        self.camera = camera if camera is not None else selected.camera
        set_world_size = getattr(self.camera, "set_world_size", None)
        if set_world_size is not None:
            set_world_size(level_data.pixel_width, level_data.pixel_height)

        # ``exit_reached``, ``respawn_timer`` and ``deaths`` live in the
        # systems assembled below and are re-exposed as properties.
        self.level_id = level_id
        self.events = events

        # Local rollback core: monotonic fixed-tick counter and
        # the ring buffer that captures a snapshot at the end of each tick.
        # Recording is opt-in because a capture costs a full state copy.
        self.tick = 0
        self.rollback_enabled = rollback_enabled
        self.rollback = RollbackSystem()
        self.snapshot_providers: dict[str, SnapshotPort] = {}

        # Spatial hash for O(1) collision lookups. Created before
        # the world build, not before the spawner: what the build needs is the
        # grid, so that every entity it creates is wired into it from the start.
        self.spatial_hash = SpatialHash(cell_size=World.HASH_CELL_SIZE)

        self.id_factory = IdFactory()
        self.world_builder = WorldBuilder(
            level_data,
            gameplay_data,
            id_factory=self.id_factory,
            asset_port=asset_port,
            tuning=tuning,
        )
        # The grid is bound *before* the build so every entity comes out of the
        # world builder already wired. Entities created by a registry or object
        # factory behind the builder's back are still swept up by the pass
        # below, so no creation path can end up without one.
        self.world_builder.bind_spatial_hash(self.spatial_hash)
        self.player: Player = self.world_builder.build(self.groups, self.input_manager)

        self._install_static_culls()
        for entity in self.groups.fighters:
            if entity.animator is not None:
                entity.animator.preload()

        # Bucket the static collidables once; entities query the grid every
        # tick, so each one must know it (moving platforms are re-bucketed
        # each tick by PlatformSystem).
        self.spatial_hash.add_all(cast(Iterable[SpatialHashMember], self.groups.collision_sprites))
        # Static terrain as a graph of walkable surfaces: derived once, like
        # the hash, so a rollback has nothing to restore.
        self.platform_graph = PlatformGraph.build(self.groups.collision_sprites)
        for entity in self.groups.fighters:
            if entity.spatial_hash is None:
                entity.spatial_hash = self.spatial_hash
        for platform in self.groups.moving_platforms:
            # Same reason: the platform checks the terrain it would phase
            # through every tick, and that check was a full scan of every
            # collision tile in the level.
            platform.spatial_hash = self.spatial_hash

        # Systems assembled by the level: the level owns them
        # and re-exposes the state they hold, while the gameplay loop owns the
        # order in which they run.  Each one takes its
        # collaborators explicitly, so it stays independently testable.
        # P4.1: one ContactSystem instance shared by all four offensive
        # producers (melee via GameplayLoop, projectiles, hazards, contact).
        self.contact_system = ContactSystem()
        self.platform_system = PlatformSystem(self.groups, self.spatial_hash)
        self.physics_system = PhysicsSystem(self.groups)
        self.feedback_system = FeedbackSystem(
            self.groups, fx_port if fx_port is not None else default_fx()
        )
        self.hazard_system = HazardSystem(self.groups)
        self.contact_damage_system = ContactDamageSystem(contact_system=self.contact_system)
        self.hazard_damage_system = HazardDamageSystem(contact_system=self.contact_system)
        # Both producers own state that survives a tick: capture it with the
        # level snapshot so a rewind replays the same damage decisions.
        self.register_snapshot_provider("contact_cooldowns", self.contact_damage_system)
        self.register_snapshot_provider("hazard_cooldowns", self.hazard_damage_system)
        self.respawn_system = PlayerRespawnSystem(self.player, level_data)
        self.progression_system = ProgressionSystem(self.groups.exit_sprites)
        self.camera_system = CameraSystem(self.camera)
        self.notification_system = NotificationSystem(events, level_id, level_data)
        self.tick_system = TickSystem(self._purge_roles)
        self.perception_system = PerceptionSystem()
        # Pacing of the fight, read from the alert board and the crowd. Its own
        # snapshot provider keeps the intensity honest across a rewind.
        self.combat_director = CombatDirector()
        self.register_snapshot_provider("combat_director", self.combat_director)
        # Exclusive squad roles, shared by every enemy and snapshot as a level state.
        self.role_coordinator = RoleCoordinator()
        self.register_snapshot_provider("role_claims", self.role_coordinator)
        # A sound emitted this tick is heard on the next one; its queue is part
        # of the level state so a rewind replays exactly the same noises.
        # One port for the whole AI memory: pending sounds, belief, interests
        # and the alert ladder are saved and restored together.
        self.register_snapshot_provider("perception_blackboard", self.perception_system.blackboard)
        self._wire_perception()
        self.projectile_system = ProjectileSystem(
            self.groups,
            spatial_hash=self.spatial_hash,
            contact_system=self.contact_system,
            id_factory=self.id_factory,
        )
        # A stone is a distraction, not a hit: where it expires it makes a
        # sound and leaves something to investigate.
        self.projectile_system.expire_hook = self._on_projectile_expired
        # Assembled after the projectile system so it can be *given* rather
        # than assigned in afterwards. It used to be created before the world
        # build and handed its projectile system as an attribute write a few
        # lines later, which contradicted the "collaborators are injected
        # explicitly" claim the rest of this constructor is built on: an object
        # that is half-configured for the first third of its life can be used
        # in that state, and nothing said so. Nothing needs the spawner
        # during the build -- it was only ever ordered early because of the
        # spatial hash it shares, which is created above.
        self.spawn_system = SpawnSystem(
            self.groups,
            self.spatial_hash,
            projectile_system=self.projectile_system,
            enemy_configs=self.world_builder.gameplay_data.enemies,
            id_factory=self.id_factory,
            noise_sink=self.perception_system.noise_queue,
            reserve_enemies=tuple(self.world_builder.reserve_objects),
        )

        self.register_snapshot_provider("id_counters", self.id_factory)
        self.register_snapshot_provider("reserve", self.spawn_system)
        self.gameplay_loop = GameplayLoop(
            platform_system=self.platform_system,
            physics_system=self.physics_system,
            hazard_system=self.hazard_system,
            contact_damage_system=self.contact_damage_system,
            hazard_damage_system=self.hazard_damage_system,
            respawn_system=self.respawn_system,
            progression_system=self.progression_system,
            spawn_system=self.spawn_system,
            camera_system=self.camera_system,
            notification_system=self.notification_system,
            tick_system=self.tick_system,
            projectile_system=self.projectile_system,
            contact_system=self.contact_system,
            feedback_system=self.feedback_system,
            held_keys=held_keys,
            perception_system=self.perception_system,
            spatial_hash=self.spatial_hash,
            view_size=surface.get_size(),
            hide_zones=self.hide_zones,
            boss_zones=self.boss_zones,
            combat_director=self.combat_director,
            on_reinforce=self._release_reserve,
        )

        if self.events is not None:
            self.events.emit(LevelStarted(level_id=self.level_id))

    def _on_projectile_expired(self, projectile: Projectile) -> None:
        """Announce a noisy projectile where it died.

        The stone is the point: it has no damage, so the only thing it does is
        move guards. The interest outlives the projectile, so the guards that
        arrive later still find something to look at.
        """
        config = projectile.config
        if config.noise_on_expire <= 0.0:
            return
        x, y = projectile.hitbox.centerx, projectile.hitbox.centery
        self.perception_system.noise_queue.emit(
            Noise(x, y, config.noise_on_expire, config.noise_kind, priority=1)
        )
        self.perception_system.interest_board.emit(
            config.noise_kind, x, y, priority=1, strength=config.noise_on_expire
        )

    def _wire_perception(self) -> None:
        """Give the placed fighters the level's shared perception state.

        One loop instead of two: the noise queue is where a fighter's actions
        announce themselves, and the belief map is what a searching guard reads.
        Both belong to the level, so both are wired from here and restored by
        the snapshot providers registered next to this call.
        """
        for fighter in self.groups.fighters:
            self._wire_fighter(fighter)

    def _wire_fighter(self, fighter: Entity) -> None:
        """Give one fighter the level's shared perception and AI collaborators."""
        if isinstance(fighter.combat, CombatComponent):
            fighter.combat.noise_sink = self.perception_system.noise_queue
        if isinstance(fighter, Enemy):
            fighter.belief_map = self.perception_system.belief_map
            fighter.alert_board = self.perception_system.alert_board
            fighter.attack_director = self.combat_director
            fighter.role_coordinator = self.role_coordinator
            fighter.platform_graph = self.platform_graph
            fighter.hazard_sprites = self.groups.hazard_sprites
            fighter.hide_zones = self.hide_zones
            fighter.summon_reserve = self._release_reserve
            fighter.exit_points = tuple(
                (rect.centerx, rect.centery)
                for sprite in self.groups.exit_sprites
                if (rect := sprite.rect) is not None
            )

    def _release_reserve(self) -> None:
        """Bring in one reserve guard, wired like a placed one."""
        enemy = self.spawn_system.release_reserve(self.player)
        if enemy is not None:
            self._wire_fighter(enemy)

    def reconvert_tiles(self) -> None:
        """Convert the frozen planes to the display format, if there is one."""
        self.renderer.reconvert_tiles(self.groups.static_sprites, self.groups.fg_sprites)

    def _install_static_culls(self) -> None:
        """Hand the renderer a chunked cull for the frozen tile planes.

        The index is only correct if the plane it holds is genuinely frozen.
        A sprite that moves after being indexed is culled against the
        rectangle it had when the index was built, which drops it off screen
        or leaves it behind, and either way it is a wrong frame with no error
        anywhere. The world builder only ever files tile layers here, but a
        factory that registered a moving sprite would not be caught by
        reading that code, so the moving planes are checked instead: if one
        of them turns up in the frozen plane, the index is not installed and
        the level draws exactly as it did before.
        """
        statics = self.groups.static_sprites
        if not statics:
            return
        static_ids = frozenset(id(sprite) for sprite in statics)
        if any(id(sprite) in static_ids for plane in self._moving_planes() for sprite in plane):
            logger.warning(
                "A moving sprite is registered in the frozen tile plane; the "
                "chunked cull would judge it against a stale rectangle, so the "
                "linear cull is kept."
            )
            return
        self.install_static_planes()

    def install_static_planes(self, *, bake: bool | None = None) -> None:
        """Choose the producer for each frozen plane: baked or chunk-culled.

        Baking is the common case; a plane too large for the memory ceiling
        keeps ``TileChunkIndex``, which is also the path the partition tests
        exercise. The two producers are interchangeable at the renderer's
        injection point, so paint order never depends on which one won.
        """
        if bake is not None:
            self._bake_override = bake
        statics = tuple(self.groups.static_sprites)
        foreground = tuple(self.groups.fg_sprites)
        baked_static, baked_foreground = self._bake_planes(
            statics, foreground, enabled=self._bake_override
        )
        self.renderer.set_static_planes(
            None if baked_static is not None else self.renderer.chunk_index(statics),
            None if baked_foreground is not None else self.renderer.chunk_index(foreground),
        )
        self.renderer.set_baked_planes(baked_static, baked_foreground)

    def _bake_planes(
        self,
        statics: tuple[pygame.sprite.Sprite, ...],
        foreground: tuple[pygame.sprite.Sprite, ...],
        *,
        enabled: bool | None = None,
    ) -> tuple[object | None, object | None]:
        """Bake each frozen plane when its target-sized surface fits the cap."""
        data = self.level_data
        return self.renderer.bake_planes(
            statics, foreground, (data.pixel_width, data.pixel_height), enabled
        )

    def invalidate_baked_layers(self) -> None:
        """Drop pre-painted planes after the display format changed.

        A surface converted against the old format blits with a per-pixel
        conversion on every frame, which is precisely the cost E3 removes.
        The planes are rebuilt at the next target adoption; dropping them now
        also means a scene that is never drawn again retains nothing.
        """
        self.renderer.set_baked_planes(None, None)

    def rebuild_baked_layers(self) -> None:
        """Re-paint the frozen planes against the current display format."""
        self.reconvert_tiles()
        self.install_static_planes()

    def _moving_planes(self) -> tuple[Iterable[pygame.sprite.Sprite], ...]:
        """The sprite groups whose contents move during a session."""
        groups = self.groups
        return (
            groups.entity_sprites,
            groups.hazard_sprites,
            groups.moving_platforms,
            groups.projectile_sprites,
            groups.exit_sprites,
            groups.combat_sprites,
        )

    # -- the facade's read/write surface over the systems' state --------------
    #
    # Three delegating properties, and they are here on purpose. The whole
    # point of the level being a strict facade over its systems
    # is that a scene asks the level a question instead of reaching into
    # `level.respawn_system`; without these, every consumer would know how the
    # level is built, and the moment the respawn state moved into a different
    # system every one of them would change.
    #
    # The setters exist for exactly one caller: `load_state`, restoring a
    # rollback capture. They are not a general write API -- a scene that set
    # `level.deaths` would be editing the simulation's history, and the
    # property cannot tell the two apart. Making the restore path explicit
    # would need a second name for the same three fields, which is a worse
    # trade than documenting the one that exists.
    #
    # There used to be a fourth, `completed`, aliasing `exit_reached`. Two
    # names for one fact is a question every reader has to answer, and a
    # subclass overriding one of them would silently not affect the other.

    @property
    def respawn_timer(self) -> float:
        """Respawn countdown in seconds, owned by the respawn system."""
        return self.respawn_system.respawn_timer

    @respawn_timer.setter
    def respawn_timer(self, value: float) -> None:
        self.respawn_system.respawn_timer = value

    @property
    def deaths(self) -> int:
        """Number of respawns performed, owned by the respawn system.

        ``GameplayScene`` turns this into a Game Over transition after
        ``Gameplay.MAX_DEATHS``.
        """
        return self.respawn_system.deaths

    @deaths.setter
    def deaths(self, value: int) -> None:
        self.respawn_system.deaths = value

    @property
    def exit_reached(self) -> bool:
        """True once the player touched the exit, owned by progression.

        The whole "has the player finished this level" question, asked of the
        simulation rather than of the scene that started it.
        """
        return self.progression_system.exit_reached

    @exit_reached.setter
    def exit_reached(self, value: bool) -> None:
        self.progression_system.exit_reached = value

    def update(self, delta_time: float) -> None:
        """
        Advance the level simulation by one tick.

        The whole tick -- debug spawner, every simulation stage, camera,
        notifications and the rollback snapshot -- runs inside the gameplay
        loop's pipeline. The one thing done here first is reading the input,
        and only on a tick that hit-stop does not freeze.
        """
        if not self.gameplay_loop.combat_system.in_hit_stop:
            # Read on the ticks the player is simulated, and only on those. A
            # tick frozen by hit-stop does not run the player, so polling on it
            # would spend the one tick a press is "just pressed" on a tick that
            # cannot see it -- and the press made to chain off a landed hit is
            # exactly the one that falls inside the freeze. Not polling leaves
            # the press latched in the provider until the world moves again.
            self.input_manager.update()
        self.gameplay_loop.update(delta_time, self.groups, self.player, self, self.rollback)
        if Debug.is_enabled():
            self.renderer.update_metrics(self.gameplay_loop.contact_system.tick_metrics)

    def _purge_roles(self) -> None:
        # A dead holder must not keep its role: purge against the living.
        self.role_coordinator.purge(
            frozenset(fighter.id for fighter in self.groups.fighters if not fighter.is_dead)
        )

    def register_snapshot_provider(self, name: str, provider: SnapshotPort) -> None:
        """Add a subsystem to rollback without editing the snapshot dataclass."""
        self.snapshot_providers[name] = provider

    def save_state(self) -> LevelSnapshot:
        """Capture the whole level's simulation state for rollback.

        Groups the per-entity snapshots (keyed by deterministic ``entity_id``)
        with the level's own transient state and the moving-platform
        kinematics.  The entity grid and camera are *derived* state — rebuilt
        from entity positions / player position — so they are not captured.
        """
        entities: dict[str, EntitySnapshot] = {}
        for entity in self.groups.fighters:
            snapshot = entity.save_state()
            entities[snapshot.entity_id] = snapshot

        platforms = [
            PlatformSnapshot(
                platform=platform,
                pos=(platform.pos.x, platform.pos.y),
                current_target=platform.current_target,
                direction=platform.direction,
            )
            for platform in self.groups.moving_platforms
        ]

        projectiles = [
            ProjectileSnapshot(
                projectile=shot,
                id=shot.id,
                pos=(shot.hitbox.x, shot.hitbox.y),
                velocity=(shot.velocity.x, shot.velocity.y),
                life=shot.life,
                active=shot.active,
                is_dead=shot.is_dead,
                faction=shot.faction,
                facing_right=shot.facing_right,
                config=shot.config,
                contact_shape=replace(shot.contact_shape),
                targets_hit=frozenset(shot.targets_hit),
                handle=self.projectile_system.handle_for(shot),
            )
            for shot in self.groups.projectile_sprites
            if isinstance(shot, Projectile)
        ]

        input_current, input_previous = self.input_manager.snapshot()
        return LevelSnapshot(
            tick=self.tick,
            hit_stop_timer=self.gameplay_loop.combat_system.hit_stop_timer,
            respawn_timer=self.respawn_timer,
            deaths=self.deaths,
            exit_reached=self.exit_reached,
            player_dead_emitted=self.notification_system.player_dead_emitted,
            completed_emitted=self.notification_system.completed_emitted,
            input_current=input_current,
            input_previous=input_previous,
            entities=entities,
            platforms=platforms,
            projectiles=projectiles,
            parked=self.projectile_system.parked_state(),
            parts={
                name: provider.save_state() for name, provider in self.snapshot_providers.items()
            },
        )

    def _restore_snapshot_parts(self, snapshot: LevelSnapshot) -> None:
        """Restore state contributed by registered subsystems."""
        for name, provider in self.snapshot_providers.items():
            if name in snapshot.parts:
                provider.load_state(snapshot.parts[name])

    def _restore_entity(self, entity_snapshot: EntitySnapshot) -> None:
        """Re-register one fighter, then teleport its state back."""
        entity = entity_snapshot.entity
        if entity not in self.groups.fighters:
            self.groups.fighters.append(entity)
            if entity.presentation is not None:
                entity.presentation.add(*entity_snapshot.groups)
        entity.bind_movement(self.movement_table)
        entity.bind_vitals(self.vitals_table)
        entity.bind_geometry(self.geometry_table)
        entity.bind_combat(self.combat_table)
        entity.ensure_presentation(self.groups)
        entity.load_state(entity_snapshot)

    def load_state(self, snapshot: LevelSnapshot) -> None:
        """Rewind the level to a captured tick.

        Repairs the live sprite groups as it restores: entities absent from
        the snapshot (spawned later) are reaped, and entities killed since
        capture are re-added to their recorded groups before their state is
        loaded.  The entity grid is left untouched — it is rebuilt from
        entity positions at the start of the next tick.
        """
        self._restore_snapshot_parts(snapshot)
        self.tick = snapshot.tick
        self.gameplay_loop.combat_system.hit_stop_timer = snapshot.hit_stop_timer
        self.respawn_timer = snapshot.respawn_timer
        self.deaths = snapshot.deaths
        self.exit_reached = snapshot.exit_reached
        self.notification_system.player_dead_emitted = snapshot.player_dead_emitted
        self.notification_system.completed_emitted = snapshot.completed_emitted
        self.input_manager.restore_snapshot(snapshot.input_current, snapshot.input_previous)

        # Reap entities that did not exist at capture time (e.g. a debug
        # spawn after the target tick) — they must not pollute the restored
        # simulation.
        for entity in list(self.groups.fighters):
            if entity.id not in snapshot.entities:
                entity.kill()

        for entity_snapshot in snapshot.entities.values():
            self._restore_entity(entity_snapshot)

        for platform_snapshot in snapshot.platforms:
            platform = cast("MovingPlatform", platform_snapshot.platform)
            platform.pos.x, platform.pos.y = platform_snapshot.pos
            platform.current_target = platform_snapshot.current_target
            platform.direction = platform_snapshot.direction
            platform.rect.topleft = platform.pos
            platform.hitbox.topleft = platform.pos
            platform.old_rect = platform.rect.copy()
            platform.old_hitbox = platform.hitbox.copy()

        # Projectiles live in their own pooled group. A shot launched after the
        # captured tick belongs to the discarded future and is reaped; a shot
        # that was in flight at capture but has since landed is put back and
        # restored to its captured state.
        captured = {id(snapshot.projectile) for snapshot in snapshot.projectiles}
        captured_handles = {
            id(shot_snapshot.projectile): shot_snapshot.handle
            for shot_snapshot in snapshot.projectiles
        }
        pool = self.projectile_system.pool
        for shot in list(self.groups.projectile_sprites):
            if not isinstance(shot, Projectile) or id(shot) in captured:
                continue
            shot.kill()
            pool.release(shot)
        for shot_snapshot in snapshot.projectiles:
            shot = shot_snapshot.projectile
            if shot not in self.groups.projectile_sprites:
                self.groups.projectile_sprites.add(shot)
                self.groups.all_sprites.add(shot)
            shot.hitbox.x, shot.hitbox.y = shot_snapshot.pos
            shot.velocity.x, shot.velocity.y = shot_snapshot.velocity
            shot.life = shot_snapshot.life
            shot.active = shot_snapshot.active
            shot.is_dead = shot_snapshot.is_dead
            shot.faction = shot_snapshot.faction
            shot.facing_right = shot_snapshot.facing_right
            shot.config = shot_snapshot.config
            shot.contact_shape = replace(shot_snapshot.contact_shape)
            shot.targets_hit = set(shot_snapshot.targets_hit)
            shot.sync_rects()
        self.projectile_system.rebuild_table_from_groups(captured_handles)
        self.projectile_system.restore_parked(snapshot.parked)

    def draw(
        self,
        fps: float,
        scene_host: SceneHost | None = None,
        frame_time: float = 0.0,
        alpha: float = 0.0,
    ) -> None:
        """
        Render the level and all overlays into the render target.

        Args:
            fps: Current frames per second, used for debug display.
            scene_host: Whoever can say which scene is on top, for the
                debug SCENE panel. None draws the level without it.
            frame_time: Last frame duration in ms (debug PERFORMANCE panel).
            alpha: Position within the pending simulation tick, in [0, 1].
        """
        self.renderer.present(
            self.groups,
            FrameContext(
                player=self.player,
                fps=fps,
                frame_time=frame_time,
                alpha=alpha,
                scene_host=scene_host,
                spawn_cooldown=self.spawn_system.spawn_cooldown_max,
                hit_stop=self.gameplay_loop.combat_system.hit_stop_timer,
                guard_events=self.gameplay_loop.combat_system.guard_events,
                last_clash=self.gameplay_loop.combat_system.last_clash,
                debug_enabled=Debug.is_enabled(),
            ),
        )
