"""The boss decision layer, above the shared fighter state machine.

A boss is an enemy whose *mind* has phases and actions; its body is still the
ordinary FSM. Keeping the two apart is what lets one boss layer serve several
boss types: the mind decides, the states execute.
"""
