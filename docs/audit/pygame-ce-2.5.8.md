# Vérification des API pygame-ce (30 novembre 2026)

## Version

- `pyproject.toml` : `pygame-ce>=2.5.7`.
- `uv.lock` et runtime : **pygame-ce 2.5.8** (SDL 2.32.10, CPython 3.14).
- Documentation consultée : `https://pyga.me/docs/` (v2.5.9, une mineure au-dessus).
  Chaque point sensible a aussi été confirmé par introspection sur le runtime 2.5.8.

## API vérifiées conformes

| Usage | Signature documentée | Conclusion |
|---|---|---|
| `Surface.get_bounding_rect(min_alpha=...)` (`src/simulation/hazards.py`) | `get_bounding_rect(min_alpha=1)` | correct |
| `image.tobytes(..., "RGB")` | `tobytes(surface, format, flipped=False, pitch=-1)` ; `tostring` déprécié depuis 2.3.0 | correct |
| `display.set_mode(size, flags, 0, display, vsync)` | `set_mode(size, flags, depth, display, vsync)` ; `depth=0` est la valeur attendue | correct |
| `get/set_window_position`, `get_desktop_refresh_rates`, `is_vsync` | disponibles depuis 2.2–2.5.0 | couvert par `>=2.5.7` |
| `transform.scale(..., dest)`, `grayscale`, `average_color` | signatures identiques | correct |
| `draw.rect/polygon/circle(..., width=, border_radius=)` | mots-clés acceptés depuis pygame 2 | correct |
| `scrap.put_text` | API actuelle depuis 2.2.0 | correct |

## Changements appliqués

- `src/application/error_report.py` : suppression du repli `scrap.get_init()` /
  `scrap.init()` / `scrap.put(SCRAP_TEXT, ...)` (déprécié depuis 2.2.0, code mort
  avec un plancher à 2.5.7). `put_text` reste le seul chemin ; un test couvre
  maintenant aussi le cas succès.
- `src/presentation/ui/world_overlay/velocity.py` : `pygame.gfxdraw.aapolygon`
  et `aacircle` remplacés par `pygame.draw.aalines(closed=True)` et
  `pygame.draw.aacircle(..., width=1)` (API stable depuis 2.5.0). `width=1` est
  essentiel : `width=0` remplirait le disque alors que `gfxdraw.aacircle` trace
  un contour. Le module `gfxdraw` est marqué EXPERIMENTAL dans la documentation
  et peut disparaître.
- `src/presentation/ui/world_overlay/geo.py` : import `gfxdraw` inutilisé retiré.
- `src/application/fatal_screen.py` : `Window.from_display_module()` remplacé
  par `display.set_window_position()` (disponible depuis 2.5.0).

`tests/unit/test_world_overlay_golden.py` vérifie la géométrie, pas les pixels
(`"Geometry only, never pixels"`) : le changement d'antialiasing n'affecte aucun
golden d'image. Contrôle visuel ponctuel sur un polygone et un cercle : 433 vs
447 pixels non transparents, les deux versions traçant bien un contour (l'encre
totale diffère, l'antialiasing de `pygame.draw` étant plus prononcé).

## Dette conservée volontairement

`src/presentation/display/stage.py:252` appelle encore
`pygame.Window.from_display_module()`, déprécié depuis 2.4.0 (avertissement
confirmé à l'exécution : « This method will be removed in a future version »).

Motifs du maintien :

- c'est le seul accès à `Window.minimum_size`, sans équivalent dans le module
  `display` ; la perte est déjà documentée et non bloquante sur les pilotes qui
  ne le gèrent pas ;
- le basculement plein écran et le placement ont chacun un chemin de repli par
  `display.set_mode` / `display.set_window_position`, couvert par
  `test_fullscreen_works_on_a_build_with_no_window_handle` ;
- migrer vers `pygame.Window()` impliquerait de remplacer `display.set_mode`
  par `Window.get_surface()` / `Window.flip()` et de revoir la gestion des
  événements de fermeture : changement structurel du pipeline d'affichage,
  sans gain fonctionnel tant que l'API dépréciée reste disponible.

Décision : conserver et surveiller ; retirer uniquement si une version future
supprime effectivement `from_display_module()`.

Les millisecondes et les mesures de cette vérification ne sont pas des
références de performance : seules les signatures et les avertissements
comptent ici.

## Croisement avec la liste officielle des dépréciations

Référence : issue pygame-ce #2943 (« List of all deprecated features in pygame »),
complétée par les pages `ref/*` de la documentation 2.5.9.

Vérifiés **absents** du code : `Color.set_length`, `set_gamma`/`set_gamma_ramp`,
`blend=` de `aaline(s)`, `draw_py`, `Joystick.get_id()` et la réinitialisation
d'un joystick fermé, `freetype.was_init`, `image.tostring`/`fromstring`,
`rotate_ip_rad` et `rotate_(x|y|z)_ip_rad`, le swizzling, l'ancien `scrap`,
`snd/surfarray`, `LayeredDirty.set_timing_treshold`, `RenderPlain`/`RenderClear`/
`OrderedUpdates`, `convert_alpha(surface)`, `set_masks`/`set_shifts` et le
backend de redimensionnement MMX/SSE.

Le `depth` passé à `set_mode` est `0`, valeur attendue : seul un écart avec la
profondeur choisie déclenche l'avertissement de dépréciation.

Deux points mineurs corrigés lors de cette passe :

- `tests/unit/test_xbox_pad_layout.py` utilisait l'attribut `joy=` (déprécié
  depuis pygame 2.0.0) dans une fixture d'événement ; le routeur lit
  `instance_id`, le paramètre était donc mort. Remplacé par `instance_id=0`.
- Le docstring de `src/presentation/display/sdl_probe.py` citait la version
  2.5.7 au lieu de la version installée 2.5.8.

`from pygame.joystick import JoystickType` est conservé : les stubs pygame-ce
déclarent `Joystick` comme une *fonction* retournant `JoystickType`, qui est le
type correct pour les annotations. Ce n'est pas une dépréciation.

Les 11 avertissements restants de la suite sont des `Warning: no fast renderer
available` émis par le pilote vidéo dummy, pas des `DeprecationWarning`.

