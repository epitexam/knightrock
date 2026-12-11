"""Decision-making above the state machine.

The state machine executes; this package decides *what* to execute. Keeping it
separate from ``states`` is deliberate: the FSM is about what a fighter is doing
this tick, the thinker is about what it wants to do next.
"""
