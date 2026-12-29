"""Who is looking at which photos in a split deck, so two people rarely see the same one.

Only a courtesy: choices.save decides what counts. It's kept in memory, because losing it does no harm.
"""
import threading
import time

# Phones ask for changes every couple of seconds, so this long without a word means someone left.
AWAY = 10
MOST = 60

hands, lock = {}, threading.Lock()


def hold(trip, person, wanted):
    """Keep these photos for this person unless someone else has them. Returns the ones others are looking at.

    Similar shots stay together: holding one holds its whole set.
    """
    wanted = wanted[:MOST]
    sets = dict(trip.media.filter(id__in=wanted).values_list("id", "group"))
    members = {}
    for i, group in trip.media.filter(group__in={g for g in sets.values() if g}).values_list("id", "group"):
        members.setdefault(group, set()).add(i)
    now = time.monotonic()
    with lock:
        table = {p: (until, ids) for p, (until, ids) in hands.get(trip.id, {}).items() if until > now and p != person.id}
        taken = set().union(*(ids for _, ids in table.values()))
        mine = set()
        for i in wanted:
            together = members.get(sets.get(i), {i})
            if i in sets and not together & taken:
                mine |= together
        if mine:
            table[person.id] = now + AWAY, mine
        hands[trip.id] = table
    return sorted(taken)
