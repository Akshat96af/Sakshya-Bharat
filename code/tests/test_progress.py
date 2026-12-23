"""progress.py: how much of a long job is done, for the website's loading bar. Kept in memory only.

The rules (context/research/2026-12-23_loading-progress-design.md section 2): the percent never goes down, stays at
99 or below while the job runs, an item gets its units only when it ends (a long item holds the bar), an error in the
receiver never stops the reading, and with no receiver nothing happens at all.
"""

import threading

from sakshya_trail import progress


def recorder():
    seen = []
    return seen, seen.append


def test_without_a_sink_nothing_happens():
    assert not progress.active()
    progress.plan([("a.csv", 1.0)], tail=1.0)           # no receiver: every call is a no-op, no error
    progress.begin(0, "a.csv")
    progress.note("model start")
    progress.end()
    assert not progress.active()


def test_weighted_percent_and_tail():
    seen, fn = recorder()
    with progress.sink(fn) as t:
        assert progress.active()
        progress.plan([("pic.jpg", 2.5), ("a.csv", 0.05), ("b.csv", 0.05)], tail=0.3)
        assert (t.percent, t.item, t.items) == (0, 0, 3)
        progress.begin(0, "pic.jpg")
        assert t.percent == 0 and t.item == 1                 # started, not done: no units yet
        progress.begin(1, "a.csv")                            # the picture ended
        assert t.percent == int(100 * 2.5 / 2.9)
        progress.begin(2, "b.csv")
        progress.end()
        assert t.percent == int(100 * 2.6 / 2.9)
        progress.begin(progress.TAIL, "trail")
        progress.end()
        assert t.percent == 99                                # capped while running: 100 only when the job ends
    assert seen and all(0 <= s["percent"] <= 99 for s in seen)
    assert not progress.active()


def test_never_decreases_even_with_a_new_plan():
    seen, fn = recorder()
    with progress.sink(fn) as t:
        progress.plan([("a", 1.0), ("b", 1.0)])
        progress.begin(0, "a")
        progress.begin(1, "b")
        assert t.percent == 50
        progress.plan([("x", 1.0), ("y", 1.0), ("z", 1.0), ("w", 1.0)])   # a second reading in the same job
        assert t.percent == 50
        progress.begin(0, "x")
        progress.begin(1, "y")
        assert t.percent == 50                                # 25% of the new plan: held, never back
        progress.begin(2, "z")
        progress.begin(3, "w")
        progress.end()
        assert t.percent == 99
    pcts = [s["percent"] for s in seen]
    assert pcts == sorted(pcts)


def test_a_long_item_holds_the_bar_and_does_not_move_the_next():
    seen, fn = recorder()
    with progress.sink(fn) as t:
        progress.plan([("slow.jpg", 2.5), ("next.jpg", 2.5)])
        progress.begin(0, "slow.jpg")
        for _ in range(50):
            progress.note("second reader")                    # a stall: the note changes, the percent does not
        assert t.percent == 0 and t.note == "second reader"
        progress.begin(1, "next.jpg")
        assert t.percent == 50 and t.note is None             # only the slow item's own units; the note is cleared
        progress.end()
        progress.end()                                        # ending twice credits nothing more
        assert t.percent == 99


def test_crediting_is_by_item_so_a_repeat_does_not_count_twice():
    _, fn = recorder()
    with progress.sink(fn) as t:
        progress.plan([("a", 1.0), ("b", 1.0), ("c", 1.0), ("d", 1.0)])
        progress.begin(0, "a")
        progress.end()
        progress.begin(0, "a")
        progress.end()
        assert t.percent == 25


def test_an_error_in_the_sink_never_stops_the_caller():
    def broken(_state):
        raise RuntimeError("the receiver failed")

    with progress.sink(broken) as t:
        progress.plan([("a", 1.0), ("b", 1.0)])
        progress.begin(0, "a")
        progress.note("model start")
        progress.begin(1, "b")
        progress.end()
        assert t.percent == 99


def test_calls_out_of_order_are_ignored():
    _, fn = recorder()
    with progress.sink(fn) as t:
        progress.begin(0, "a")                                # no plan yet
        progress.end()
        assert t.percent == 0 and t.items == 0
        progress.plan([("a", 1.0)])
        progress.begin(5, "no such item")
        progress.end()
        assert t.percent == 0


def test_the_sink_belongs_to_its_own_thread():
    seen, fn = recorder()
    other = []

    def elsewhere():
        other.append(progress.active())
        progress.plan([("a", 1.0)])

    with progress.sink(fn):
        th = threading.Thread(target=elsewhere)
        th.start()
        th.join()
    assert other == [False] and seen == []


def test_the_state_says_where_the_open_item_takes_the_bar_and_how_long_it_takes():
    """next and expect let the page creep inside a long file (never past next) instead of standing still."""
    seen = []
    with progress.sink(seen.append):
        progress.plan([("a.png", 9.0), ("b.csv", 1.0)], tail=0.0)
        progress.begin(0, "a.png")
        assert seen[-1]["percent"] == 0 and seen[-1]["next"] == 90 and seen[-1]["expect"] == 9.0
        progress.begin(1, "b.csv")
        assert seen[-1]["percent"] == 90 and seen[-1]["next"] == progress.CAP and seen[-1]["expect"] == 1.0
        progress.end()
        assert seen[-1]["next"] == seen[-1]["percent"] == progress.CAP and seen[-1]["expect"] == 0.0
