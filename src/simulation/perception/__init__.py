"""What an enemy knows of the world, before anything decides what to do.

``geometry`` answers the pure questions (is this point in the cone, does this
wall block the segment). ``awareness`` turns a perceived stimulus into a
graduated certainty. ``model`` holds the perception of one fighter and steps
it forward. ``system`` runs that step for every fighter once per tick and owns
the queue of gameplay noises.

Nothing is re-exported here. Every caller imports the leaf module that defines
the name, which keeps the dependency of each consumer visible in its imports.

The perception package never imports presentation or application code: a headless
tick must stay headless, and the debug overlay reads plain values through a port.
"""
